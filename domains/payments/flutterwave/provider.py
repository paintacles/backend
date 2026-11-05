"""Flutterwave v4 implementation of the PaymentProvider port (card only; USD, EUR, GBP, NGN).

Flow per charge: ensure provider customer -> create payment method (new card:
AES-encrypted fields; saved card: reuse the token) -> create charge. The
charge response's `next_action` is mapped into our small vocabulary and an
unknown action raises instead of guessing. Amounts cross this boundary only as
Decimal major units. Idempotency keys are deterministic from our own ids so a
retry after a timeout reuses them.

Provider free-text (error messages) never reaches customers: failures are
reduced to short machine codes.
"""

import re
import uuid
from decimal import ROUND_HALF_EVEN, Decimal
from urllib.parse import quote

from core.config import FlutterwaveSettings
from core.logging import get_logger
from domains.payments.flutterwave.client import FlutterwaveClient, FlutterwaveRequestError, redact
from domains.payments.flutterwave.crypto import AESEncryptor
from domains.payments.providers import (
    Authorization,
    ChargeCustomer,
    ChargeRequest,
    ChargeResult,
    ChargeSnapshot,
    PaymentMethodInfo,
    RefundResult,
    RefundSnapshot,
)
from shared.money import to_major_decimal, to_minor_from_decimal
from shared.providers import ProviderError, ProviderNotFound

log = get_logger("paintacles.payments.flutterwave")

# Flutterwave error codes that mean "this card/charge was declined or invalid",
# a normal customer-facing failure rather than an integration fault.
_DECLINE_CODES = {
    "1140400": "declined",  # CHARGE_NOT_SUCCESSFUL
    "1134422": "card_expired",  # CARD_EXPIRED
    "1135422": "card_invalid",  # CARD_EXPIRY_YEAR_OUT_OF_RANGE
    "1136422": "card_invalid",  # CARD_EXPIRY_MONTH_OUT_OF_RANGE
}
_SUPPORTED_ACTIONS = {
    "redirect_url",
    "requires_additional_fields",
    "requires_pin",
    "requires_otp",
    "requires_requery",
}
_SAFE_CODE = re.compile(r"[^a-z0-9_]")
_NAME_OK = re.compile(r"^(?![ ,.'-]*$)[A-Za-z ,.'-]{2,50}$")
_CENT = Decimal("0.01")


def _safe_code(value: object, default: str = "declined") -> str:
    text = _SAFE_CODE.sub("_", str(value or "").lower())[:40].strip("_")
    return text or default


def _fee_minor(fees: object, currency: str) -> int | None:
    if not isinstance(fees, list) or not fees:
        return None
    total = Decimal(0)
    for fee in fees:
        amount = fee.get("amount") if isinstance(fee, dict) else None
        if isinstance(amount, Decimal | int | str):
            total += Decimal(str(amount))
    return to_minor_from_decimal(total.quantize(_CENT, rounding=ROUND_HALF_EVEN), currency)


def _next_action(action: object) -> dict | None:
    """Reduce the provider's next_action to what a client needs (no tokens beyond the URL)."""
    if not action:
        return None
    if not isinstance(action, dict):
        raise ProviderError("flutterwave next_action malformed")
    kind = action.get("type")
    if kind not in _SUPPORTED_ACTIONS:
        raise ProviderError(f"flutterwave next_action unsupported: {_safe_code(kind, 'unknown')}")
    if kind == "redirect_url":
        url = (action.get("redirect_url") or {}).get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ProviderError("flutterwave redirect_url missing or not https")
        return {"type": "redirect_url", "url": url}
    if kind == "requires_additional_fields":
        fields = (action.get("requires_additional_fields") or {}).get("fields") or []
        return {"type": kind, "fields": [str(f) for f in fields][:50]}
    return {"type": kind}


class FlutterwaveProvider:
    name = "flutterwave"

    def __init__(
        self, settings: FlutterwaveSettings, client: FlutterwaveClient, encryptor: AESEncryptor
    ) -> None:
        self._settings = settings
        self._client = client
        self._enc = encryptor

    # -- charge ---------------------------------------------------------------

    async def charge(self, *, request: ChargeRequest) -> ChargeResult:
        ctx = f"reference={request.reference}"
        customer_id = request.customer.provider_customer_id or await self._create_customer(
            request.customer
        )
        method: PaymentMethodInfo | None = None
        if request.card is not None:
            try:
                method = await self._create_payment_method(request, customer_id, ctx)
            except FlutterwaveRequestError as exc:
                if exc.code in _DECLINE_CODES:
                    return ChargeResult(
                        status="failed",
                        failure=_DECLINE_CODES[exc.code],
                        provider_customer_id=customer_id,
                    )
                raise
            payment_method_id = method.id
        else:
            payment_method_id = request.payment_method_id or ""

        body = {
            "reference": request.reference,
            "currency": request.currency,
            "amount": to_major_decimal(request.amount_minor, request.currency),
            "customer_id": customer_id,
            "payment_method_id": payment_method_id,
        }
        if self._settings.redirect_url:  # optional; never from the client
            body["redirect_url"] = self._settings.redirect_url
        try:
            envelope = await self._client.request(
                "POST",
                "/charges",
                json_body=body,
                idempotency_key=f"charge:{request.reference}",
                context=ctx,
            )
        except FlutterwaveRequestError as exc:
            if exc.code in _DECLINE_CODES:
                return ChargeResult(
                    status="failed",
                    failure=_DECLINE_CODES[exc.code],
                    provider_customer_id=customer_id,
                    payment_method=method,
                )
            raise
        return self._charge_result(envelope, customer_id, method, request.currency)

    async def continue_charge(
        self,
        *,
        charge_id: str,
        reference: str,
        step: str,
        currency: str,
        authorization: Authorization,
    ) -> ChargeResult:
        # PUT /charges/{id} takes no idempotency key; replays are blocked by the
        # payment row lock and REQUIRES_ACTION state check in the service.
        if authorization.type == "pin":
            pin = authorization.pin.get_secret_value()  # type: ignore[union-attr]
            payload: dict = {"type": "pin", "pin": self._enc.encrypt_pin(pin)}
        elif authorization.type == "otp":
            code = authorization.otp.get_secret_value()  # type: ignore[union-attr]
            payload = {"type": "otp", "otp": {"code": code}}
        else:
            payload = {"type": "avs", "avs": {"address": authorization.address}}
        try:
            # One attempt, never retried: the PUT has no idempotency key, so a retry after a
            # timeout could submit a PIN or OTP twice and burn the customer's attempts. An
            # unknown outcome surfaces as a 503 and the reconcile sweep reads the charge.
            envelope = await self._client.request(
                "PUT",
                f"/charges/{charge_id}",
                json_body={"authorization": payload},
                max_attempts=1,
                context=f"reference={reference} step={step}",
            )
        except FlutterwaveRequestError as exc:
            if exc.code in _DECLINE_CODES:
                return ChargeResult(
                    status="failed", failure=_DECLINE_CODES[exc.code], provider_ref=charge_id
                )
            raise
        return self._charge_result(envelope, None, None, currency)

    async def fetch_charge(self, *, charge_id: str, single_attempt: bool = False) -> ChargeSnapshot:
        envelope = await self._client.request(
            "GET",
            f"/charges/{charge_id}",
            max_attempts=1 if single_attempt else 3,
            context=f"charge={charge_id}",
        )
        return self._snapshot(envelope.get("data"))

    async def find_charge_by_reference(
        self, *, reference: str, single_attempt: bool = False
    ) -> ChargeSnapshot | None:
        try:
            envelope = await self._client.request(
                "GET",
                f"/charges?reference={quote(reference, safe='')}",
                max_attempts=1 if single_attempt else 3,
                context=f"reference={reference}",
            )
        except ProviderNotFound:
            return None
        rows = envelope.get("data")
        if not isinstance(rows, list):
            raise ProviderError("flutterwave charge list malformed")
        matches = [r for r in rows if isinstance(r, dict) and r.get("reference") == reference]
        if not matches:
            return None
        if len(matches) > 1:
            raise ProviderError("flutterwave returned multiple charges for one reference")
        return self._snapshot(matches[0])

    # -- refunds --------------------------------------------------------------

    async def refund(
        self,
        *,
        charge_id: str,
        amount_minor: int,
        currency: str,
        reason: str,
        idempotency_ref: str,
    ) -> RefundResult:
        body = {
            "charge_id": charge_id,
            "amount": to_major_decimal(amount_minor, currency),
            # Flutterwave's reason enum is fixed; our own reason rides in meta.
            "reason": "requested_by_customer",
            "meta": {"paintacles_reason": reason},
        }
        try:
            envelope = await self._client.request(
                "POST",
                "/refunds",
                json_body=body,
                idempotency_key=f"refund:{idempotency_ref}",
                context=f"refund={idempotency_ref}",
            )
        except FlutterwaveRequestError as exc:
            # Business rejections (amount too large, already refunded, charge not
            # settled) are a failed refund, not an integration fault.
            if exc.code in {"1402400", "1403400", "1404400"}:
                return RefundResult(status="failed", failure=_safe_code(exc.error_type, "rejected"))
            raise
        data = envelope.get("data") or {}
        return RefundResult(
            status=self._refund_state(data.get("status")),
            provider_ref=str(data["id"]) if data.get("id") else None,
            raw=redact(envelope),
        )

    async def fetch_refund(
        self, *, refund_id: str, currency: str, single_attempt: bool = False
    ) -> RefundSnapshot:
        envelope = await self._client.request(
            "GET",
            f"/refunds/{refund_id}",
            max_attempts=1 if single_attempt else 3,
            context=f"refund={refund_id}",
        )
        data = envelope.get("data")
        if not isinstance(data, dict) or not data.get("id"):
            raise ProviderNotFound(f"flutterwave refund not found: {refund_id}")
        try:
            amount_minor = to_minor_from_decimal(data["amount_refunded"], currency)
        except KeyError, TypeError, ValueError, ArithmeticError:
            raise ProviderError("flutterwave refund amount malformed") from None
        return RefundSnapshot(
            provider_ref=str(data["id"]),
            status=self._refund_state(data.get("status")),
            amount_minor=amount_minor,
            charge_id=str(data.get("charge_id", "")),
            raw=redact(envelope),
        )

    # -- helpers --------------------------------------------------------------

    @staticmethod
    def _refund_state(raw: object) -> str:
        value = str(raw or "")
        if value in {"succeeded", "completed"}:
            return "succeeded"
        if value in {"failed", "cancelled"}:
            return "failed"
        return "pending"  # new, pending, requires_action, unknown: wait, never guess success

    async def _create_customer(self, customer: ChargeCustomer) -> str:
        body: dict = {"email": customer.email}
        first, last = customer.first_name or "", customer.last_name or ""
        if _NAME_OK.match(first) and _NAME_OK.match(last):
            body["name"] = {"first": first, "last": last}
        try:
            envelope = await self._client.request(
                "POST",
                "/customers",
                json_body=body,
                idempotency_key=f"cust:{customer.ref}",
                context=f"customer={customer.ref}",
            )
        except FlutterwaveRequestError as exc:
            if exc.status_code != 409:
                raise
            # The email already exists at Flutterwave (our mapping row was lost or the
            # idempotency key expired): adopt that customer instead of being stuck.
            return await self._find_customer_by_email(customer)
        cid = (envelope.get("data") or {}).get("id")
        if not cid:
            raise ProviderError("flutterwave customer response missing id")
        return str(cid)

    async def _find_customer_by_email(self, customer: ChargeCustomer) -> str:
        envelope = await self._client.request(
            "POST",
            "/customers/search",
            json_body={"email": customer.email},
            idempotency_key=f"search:{uuid.uuid4()}",  # a read: never reuse a cached answer
            context=f"customer={customer.ref}",
        )
        rows = envelope.get("data")
        matches = [
            r
            for r in (rows if isinstance(rows, list) else [])
            if isinstance(r, dict)
            and str(r.get("email", "")).lower() == customer.email.lower()
            and r.get("id")
        ]
        if len(matches) != 1:
            raise ProviderError("flutterwave customer conflict could not be resolved")
        return str(matches[0]["id"])

    async def _create_payment_method(
        self, request: ChargeRequest, customer_id: str, ctx: str
    ) -> PaymentMethodInfo:
        card = request.card
        assert card is not None  # caller checked
        encrypted = self._enc.encrypt_card(
            card.number.get_secret_value(),
            card.expiry_month.get_secret_value(),
            card.expiry_year.get_secret_value()[-2:],
            card.cvv.get_secret_value(),
        )
        envelope = await self._client.request(
            "POST",
            "/payment-methods",
            json_body={"type": "card", "customer_id": customer_id, "card": encrypted},
            idempotency_key=f"pm:{request.reference}",
            context=ctx,
        )
        data = envelope.get("data") or {}
        if not data.get("id"):
            raise ProviderError("flutterwave payment method response missing id")
        details = data.get("card") or {}
        return PaymentMethodInfo(
            id=str(data["id"]),
            last4=card.last4,  # our own derivation; provider echo is not trusted for display
            expiry_month=int(card.expiry_month.get_secret_value()),
            expiry_year=int(card.expiry_year.get_secret_value()),
            network=str(details["network"]) if details.get("network") else None,
        )

    def _charge_result(
        self,
        envelope: dict,
        customer_id: str | None,
        method: PaymentMethodInfo | None,
        currency: str,
    ) -> ChargeResult:
        data = envelope.get("data")
        if not isinstance(data, dict) or not data.get("id"):
            raise ProviderError("flutterwave charge response malformed")
        status = str(data.get("status", ""))
        action = _next_action(data.get("next_action"))
        raw = redact(envelope)
        common = {
            "provider_ref": str(data["id"]),
            "provider_customer_id": customer_id,
            "payment_method": method,
            "raw": raw,
        }
        if status == "failed" or status == "voided":
            processor = data.get("processor_response") or {}
            return ChargeResult(
                status="failed", failure=_safe_code(processor.get("type"), status), **common
            )
        if status == "succeeded":
            return ChargeResult(
                status="succeeded", fee_minor=_fee_minor(data.get("fees"), currency), **common
            )
        if action is not None and action["type"] != "requires_requery":
            return ChargeResult(status="requires_action", next_action=action, **common)
        return ChargeResult(status="pending", next_action=action, **common)

    @staticmethod
    def _snapshot(data: object) -> ChargeSnapshot:
        if not isinstance(data, dict) or not data.get("id"):
            raise ProviderError("flutterwave charge malformed")
        status = str(data.get("status", ""))
        if status not in {"succeeded", "pending", "failed", "voided"}:
            raise ProviderError(f"flutterwave charge status unknown: {_safe_code(status)}")
        currency = str(data.get("currency", ""))
        try:
            amount_minor = to_minor_from_decimal(data["amount"], currency)
            fee_minor = _fee_minor(data.get("fees"), currency)
        except KeyError, TypeError, ValueError, ArithmeticError:
            raise ProviderError("flutterwave charge amount malformed") from None
        return ChargeSnapshot(
            provider_ref=str(data["id"]),
            status=status,  # type: ignore[arg-type]
            amount_minor=amount_minor,
            currency=currency,
            reference=str(data.get("reference", "")),
            fee_minor=fee_minor,
            raw=redact(data),
        )
