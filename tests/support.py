"""Shared test helpers: order building and a scriptable PSP."""

import uuid
from datetime import UTC, datetime, timedelta

from domains.payments.providers import (
    Authorization,
    ChargeRequest,
    ChargeResult,
    ChargeSnapshot,
    PaymentMethodInfo,
    RefundResult,
    RefundSnapshot,
)
from shared.providers import ProviderNotFound

GOOD_CARD = {
    "number": "4242424242424242",
    "expiry_month": "09",
    "expiry_year": "2099",
    "cvv": "123",
}
DECLINE_CARD = {**GOOD_CARD, "number": "4000000000000002"}


def pay_body(card: dict | None = None, **extra) -> dict:
    return {"card": card or GOOD_CARD, **extra}


async def register(client, prefix: str = "u") -> dict:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    r = await client.post(
        "/api/v1/customers/register",
        json={
            "email": email,
            "password": "correct-horse-12",
            "first_name": "Ada",
            "last_name": "Lovelace",
            "phone": "+14155550100",
        },
    )
    assert r.status_code == 201, r.text[:200]
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def map_variant(
    client,
    admin: dict,
    variant_id: str,
    provider: str = "test",
    provider_refs: dict | None = None,
    print_files: dict | None = None,
) -> None:
    """Give a variant a provider mapping, the precondition for publishing it. `provider_refs`
    carries the provider's own ids (Printify: `print_provider_id`) and `print_files` the design."""
    body: dict = {"variant_id": variant_id, "provider": provider, "provider_variant_id": "pv-1"}
    if provider_refs is not None:
        body["provider_refs"] = provider_refs
    if print_files is not None:
        body["print_files"] = print_files
    r = await client.put("/api/v1/fulfillment/variant-map", json=body, headers=admin)
    assert r.status_code == 200, r.text[:200]


async def expected_total(client, headers: dict, body: dict) -> int:
    """The total a customer would confirm for this checkout body: the quote for its cart and
    destination. 0 when it cannot be quoted, so a test that expects a refusal still gets it."""
    quote: dict = {"cart_id": body["cart_id"]}
    if body.get("address_id"):
        quote["address_id"] = body["address_id"]
    elif body.get("shipping_address"):
        inline = body["shipping_address"]
        quote["destination"] = {
            "country": inline.get("country", "GH"),
            "province": inline.get("province"),
            "postal_code": inline.get("postal_code", ""),
        }
    else:
        return 0
    if body.get("currency"):
        quote["currency"] = body["currency"]
    r = await client.post("/api/v1/orders/quote", json=quote, headers=headers)
    return r.json()["total_minor"] if r.status_code == 200 else 0


async def make_order(
    client,
    headers: dict,
    admin: dict,
    qty: int = 1,
    price_minor: int = 2500,
    gift: dict | None = None,
) -> dict:
    """Active product -> cart -> checkout; returns the order JSON (pending_payment). `gift` is
    a body for the cart's gift route, applied before checkout."""
    key = uuid.uuid4().hex[:10]
    rp = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"tee-{key}",
            "title": "Tee",
            "variants": [
                {"sku": f"T-{key}", "title": "M", "price_minor": price_minor, "position": 0}
            ],
        },
        headers=admin,
    )
    assert rp.status_code == 201, rp.text[:200]
    pid, vid = rp.json()["id"], rp.json()["variants"][0]["id"]
    await map_variant(client, admin, vid)
    assert (
        await client.post(f"/api/v1/catalog/products/{pid}/publish", headers=admin)
    ).status_code == 200
    ra = await client.post(
        "/api/v1/customers/me/addresses",
        json={
            "first_name": "A",
            "last_name": "B",
            "line1": "1 Rd",
            "city": "Accra",
            "postal_code": "1",
            "country": "GH",
        },
        headers=headers,
    )
    rc = await client.post("/api/v1/orders/carts", headers=headers)
    cart = rc.json()["id"]
    await client.post(
        f"/api/v1/orders/carts/{cart}/items",
        json={"variant_id": vid, "quantity": qty},
        headers=headers,
    )
    if gift is not None:
        rg = await client.put(f"/api/v1/orders/carts/{cart}/gift", json=gift, headers=headers)
        assert rg.status_code == 200, rg.text[:300]
    body = {"cart_id": cart, "address_id": ra.json()["id"]}
    body["expected_total_minor"] = await expected_total(client, headers, body)
    r = await client.post(
        "/api/v1/orders/checkout",
        json=body,
        headers={**headers, "Idempotency-Key": key},
    )
    assert r.status_code == 201, r.text[:300]
    return r.json()


class ScriptedProvider:
    """A PSP whose outcomes the test controls, with an in-memory charge/refund book."""

    name = "scripted"

    def __init__(self) -> None:
        self.next_charge: list[ChargeResult | Exception] = []
        self.next_refund: list[RefundResult | Exception] = []
        self.next_continue: list[ChargeResult | Exception] = []
        self.charge_calls: list[ChargeRequest] = []
        self.refund_calls: list[dict] = []
        self.continue_calls: list[Authorization] = []
        self.charges: dict[str, ChargeSnapshot] = {}
        self.refunds: dict[str, RefundSnapshot] = {}
        self.fetch_fails = False
        self._n = 0

    def _id(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}_{self._n}"

    async def charge(self, *, request: ChargeRequest) -> ChargeResult:
        self.charge_calls.append(request)
        item = self.next_charge.pop(0) if self.next_charge else ChargeResult(status="succeeded")
        if isinstance(item, Exception):
            raise item
        charge_id = item.provider_ref or self._id("chg")
        status = {"succeeded": "succeeded", "failed": "failed"}.get(item.status, "pending")
        self.charges[charge_id] = ChargeSnapshot(
            provider_ref=charge_id,
            status=status,  # type: ignore[arg-type]
            amount_minor=request.amount_minor,
            currency=request.currency,
            reference=request.reference,
            fee_minor=item.fee_minor,
        )
        method = item.payment_method
        if method is None and request.card is not None:
            method = PaymentMethodInfo(
                id=self._id("pmd"),
                last4=request.card.last4,
                expiry_month=int(request.card.expiry_month.get_secret_value()),
                expiry_year=int(request.card.expiry_year.get_secret_value()),
            )
        return item.model_copy(
            update={
                "provider_ref": charge_id,
                "provider_customer_id": item.provider_customer_id
                or request.customer.provider_customer_id
                or f"cus_{request.customer.ref[:8]}",
                "payment_method": method,
            }
        )

    async def continue_charge(self, *, charge_id, reference, step, currency, authorization):
        self.continue_calls.append(authorization)
        item = self.next_continue.pop(0) if self.next_continue else ChargeResult(status="succeeded")
        if isinstance(item, Exception):
            raise item
        snap = self.charges[charge_id]
        if item.status == "succeeded":
            self.charges[charge_id] = snap.model_copy(update={"status": "succeeded"})
        return item.model_copy(update={"provider_ref": charge_id})

    def settle(self, charge_id: str, status: str = "succeeded", **changes) -> None:
        self.charges[charge_id] = self.charges[charge_id].model_copy(
            update={"status": status, **changes}
        )

    async def fetch_charge(self, *, charge_id, single_attempt=False):
        if self.fetch_fails:
            from shared.providers import ProviderError

            raise ProviderError("scripted outage")
        try:
            return self.charges[charge_id]
        except KeyError:
            raise ProviderNotFound(charge_id) from None

    async def find_charge_by_reference(self, *, reference, single_attempt=False):
        return next((s for s in self.charges.values() if s.reference == reference), None)

    async def refund(self, *, charge_id, amount_minor, currency, reason, idempotency_ref):
        self.refund_calls.append(
            {"charge_id": charge_id, "amount_minor": amount_minor, "ref": idempotency_ref}
        )
        item = self.next_refund.pop(0) if self.next_refund else RefundResult(status="pending")
        if isinstance(item, Exception):
            raise item
        refund_id = item.provider_ref or self._id("rfd")
        self.refunds[refund_id] = RefundSnapshot(
            provider_ref=refund_id,
            status=item.status,
            amount_minor=amount_minor,
            charge_id=charge_id,
        )
        return item.model_copy(update={"provider_ref": refund_id})

    def settle_refund(self, refund_id: str, status: str = "succeeded", **changes) -> None:
        self.refunds[refund_id] = self.refunds[refund_id].model_copy(
            update={"status": status, **changes}
        )

    async def fetch_refund(self, *, refund_id, currency, single_attempt=False):
        return self.refunds[refund_id]


# The admin the `admin_headers` fixture signs in as: a real account with a live session, so the
# routes' session check runs for real. Tests that assert an actor compare with this id.
ADMIN_ID = uuid.UUID("00000000-0000-0000-0000-00000000ad01")
ADMIN_ACTOR = f"admin:{ADMIN_ID}"
ADMIN_PASSWORD = "an-admin-password-14"


async def add_admin(
    db, *, role: str = "owner", email: str | None = None, admin_id: uuid.UUID | None = None
):
    """An active admin with a live session; returns (admin, Authorization headers)."""
    from core.security import Role, issue_token
    from core.totp import new_secret
    from domains.admin.models import ACTIVE, Admin, AdminSession

    admin = Admin(
        id=admin_id or uuid.uuid4(),
        email=email or f"admin-{uuid.uuid4().hex[:8]}@example.com",
        name="Test Admin",
        password_hash="unused",
        role=role,
        status=ACTIVE,
        totp_secret=new_secret(),
    )
    db.add(admin)
    await db.flush()
    now = datetime.now(UTC)
    session = AdminSession(
        admin_id=admin.id,
        refresh_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        expires_at=now + timedelta(hours=12),
        created_at=now,
        updated_at=now,
    )
    db.add(session)
    await db.flush()
    token = issue_token(admin.id, Role.ADMIN, session_id=session.id)
    return admin, {"Authorization": f"Bearer {token}"}
