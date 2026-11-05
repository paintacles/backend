"""FlutterwaveProvider: request shapes, next_action mapping, failures, refunds."""

import json
from decimal import Decimal

import pytest

from domains.payments.flutterwave.client import FlutterwaveRequestError
from domains.payments.providers import (
    Authorization,
    CardDetails,
    ChargeCustomer,
    ChargeRequest,
)
from shared.providers import ProviderError
from tests.flutterwave_fake import FakeFlutterwave, err, ok, raw_json

PAN = "4242424242424242"
CUSTOMER = ChargeCustomer(
    ref="9f1c0c7e", email="buyer@example.com", first_name="Ada", last_name="Obi"
)


def card(last4_override: str | None = None) -> CardDetails:
    return CardDetails(
        number=(PAN if last4_override is None else "4000000000000002"),  # type: ignore[arg-type]
        expiry_month="09",  # type: ignore[arg-type]
        expiry_year="2099",  # type: ignore[arg-type]
        cvv="123",  # type: ignore[arg-type]
    )


def request(**kw) -> ChargeRequest:
    base = {
        "amount_minor": 4900,
        "currency": "USD",
        "reference": "11111111-2222-3333-4444-555555555555-1",
        "customer": CUSTOMER,
        "card": card(),
    }
    return ChargeRequest(**{**base, **kw})


def wire(fake: FakeFlutterwave) -> None:
    fake.on("POST", "/customers", ok({"id": "cus_1"}, 201))
    fake.on("POST", "/payment-methods", ok({"id": "pmd_1", "card": {"network": "VISA"}}, 201))


def charge_data(**kw) -> dict:
    base = {
        "id": "chg_1",
        "amount": Decimal("49.00"),
        "currency": "USD",
        "reference": "r",
        "status": "succeeded",
        "fees": [
            {"type": "merchant", "amount": Decimal("1.25")},
            {"type": "vat", "amount": Decimal("0.10")},
        ],
    }
    return {**base, **kw}


def sent_text(fake: FakeFlutterwave) -> str:
    return " ".join(json.dumps(b) for b in fake.bodies if b is not None)


async def test_new_card_no_auth_succeeds_and_sends_no_plaintext():
    fake = FakeFlutterwave()
    wire(fake)
    fake.on(
        "POST",
        "/charges",
        lambda r, b: raw_json(
            201,
            json.dumps(
                {
                    "status": "success",
                    "data": {
                        "id": "chg_1",
                        "amount": 49.00,
                        "currency": "USD",
                        "reference": "r",
                        "status": "succeeded",
                        "fees": [
                            {"type": "merchant", "amount": 1.25},
                            {"type": "vat", "amount": 0.1},
                        ],
                    },
                }
            ),
        ),
    )
    result = await fake.provider().charge(request=request())
    assert result.status == "succeeded" and result.ok
    assert result.provider_ref == "chg_1" and result.provider_customer_id == "cus_1"
    assert result.fee_minor == 135  # 1.25 + 0.10, exact
    assert result.payment_method.id == "pmd_1" and result.payment_method.last4 == "4242"
    assert result.payment_method.expiry_year == 2099 and result.payment_method.network == "VISA"
    text = sent_text(fake)
    assert PAN not in text and '"123"' not in text  # only ciphertext went out
    charge_body = fake.bodies[-1]
    assert charge_body["amount"] == 49.0 and charge_body["currency"] == "USD"
    assert charge_body["customer_id"] == "cus_1" and charge_body["payment_method_id"] == "pmd_1"
    assert charge_body["redirect_url"] == "https://shop.example.com/return"
    keys = [r.headers.get("X-Idempotency-Key") for r in fake.requests]
    assert keys == ["cust:9f1c0c7e", "pm:" + request().reference, "charge:" + request().reference]
    assert fake.bodies[0]["name"] == {"first": "Ada", "last": "Obi"}
    assert fake.bodies[1]["customer_id"] == "cus_1"


async def test_saved_card_skips_customer_and_payment_method_creation():
    fake = FakeFlutterwave()
    fake.on("POST", "/charges", ok(charge_data(), 201))
    cust = CUSTOMER.model_copy(update={"provider_customer_id": "cus_known"})
    result = await fake.provider().charge(
        request=request(card=None, payment_method_id="pmd_saved", customer=cust)
    )
    assert result.ok and [r.url.path for r in fake.requests] == ["/charges"]
    assert fake.bodies[0]["payment_method_id"] == "pmd_saved"
    assert fake.bodies[0]["customer_id"] == "cus_known"


async def test_redirect_3ds_maps_to_requires_action():
    fake = FakeFlutterwave()
    wire(fake)
    action = {"type": "redirect_url", "redirect_url": {"url": "https://bank.example/3ds?token=abc"}}
    fake.on("POST", "/charges", ok(charge_data(status="pending", next_action=action, fees=[]), 201))
    result = await fake.provider().charge(request=request())
    assert result.status == "requires_action" and not result.ok
    assert result.next_action == {
        "type": "redirect_url",
        "url": "https://bank.example/3ds?token=abc",
    }


async def test_charge_omits_redirect_url_when_not_configured():
    fake = FakeFlutterwave()
    wire(fake)
    fake.on("POST", "/charges", ok(charge_data(status="succeeded"), 201))
    await fake.provider(redirect_url=None).charge(request=request())
    assert "redirect_url" not in fake.bodies[-1]


async def test_non_https_redirect_rejected():
    fake = FakeFlutterwave()
    wire(fake)
    action = {"type": "redirect_url", "redirect_url": {"url": "http://evil.example/x"}}
    fake.on("POST", "/charges", ok(charge_data(status="pending", next_action=action), 201))
    with pytest.raises(ProviderError):
        await fake.provider().charge(request=request())


@pytest.mark.parametrize("kind", ["requires_pin", "requires_otp"])
async def test_pin_and_otp_actions(kind):
    fake = FakeFlutterwave()
    wire(fake)
    fake.on(
        "POST",
        "/charges",
        ok(charge_data(status="pending", next_action={"type": kind, kind: {}}), 201),
    )
    result = await fake.provider().charge(request=request())
    assert result.status == "requires_action" and result.next_action == {"type": kind}


async def test_avs_action_lists_fields():
    fake = FakeFlutterwave()
    wire(fake)
    action = {
        "type": "requires_additional_fields",
        "requires_additional_fields": {"fields": ["city", "line1"]},
    }
    fake.on("POST", "/charges", ok(charge_data(status="pending", next_action=action), 201))
    result = await fake.provider().charge(request=request())
    assert result.next_action == {"type": "requires_additional_fields", "fields": ["city", "line1"]}


async def test_requery_and_bare_pending_stay_pending():
    fake = FakeFlutterwave()
    wire(fake)
    fake.on(
        "POST",
        "/charges",
        ok(
            charge_data(
                status="pending", next_action={"type": "requires_requery", "requires_requery": {}}
            ),
            201,
        ),
    )
    assert (await fake.provider().charge(request=request())).status == "pending"
    fake2 = FakeFlutterwave()
    wire(fake2)
    fake2.on("POST", "/charges", ok(charge_data(status="pending"), 201))
    assert (await fake2.provider().charge(request=request())).status == "pending"


async def test_unknown_next_action_raises_instead_of_guessing():
    fake = FakeFlutterwave()
    wire(fake)
    fake.on(
        "POST", "/charges", ok(charge_data(status="pending", next_action={"type": "qr_code"}), 201)
    )
    with pytest.raises(ProviderError):
        await fake.provider().charge(request=request())


async def test_failed_status_reduces_processor_response_to_safe_code():
    fake = FakeFlutterwave()
    wire(fake)
    fake.on(
        "POST",
        "/charges",
        ok(
            charge_data(
                status="failed", processor_response={"type": "Insufficient Funds!", "code": "51"}
            ),
            201,
        ),
    )
    result = await fake.provider().charge(request=request())
    assert result.status == "failed" and result.failure == "insufficient_funds"


async def test_decline_error_code_becomes_failed_result_not_exception():
    fake = FakeFlutterwave()
    wire(fake)
    fake.on(
        "POST",
        "/charges",
        err(400, "1140400", "CHARGE_NOT_SUCCESSFUL", "The charge is not successful."),
    )
    result = await fake.provider().charge(request=request())
    assert result.status == "failed" and result.failure == "declined"
    assert result.provider_customer_id == "cus_1" and result.payment_method.id == "pmd_1"


async def test_expired_card_error_on_payment_method_is_failed_result():
    fake = FakeFlutterwave()
    fake.on("POST", "/customers", ok({"id": "cus_1"}, 201))
    fake.on("POST", "/payment-methods", err(422, "1134422", "CARD_EXPIRED"))
    result = await fake.provider().charge(request=request())
    assert result.status == "failed" and result.failure == "card_expired"


async def test_encryption_error_is_an_integration_fault_not_a_decline():
    fake = FakeFlutterwave()
    fake.on("POST", "/customers", ok({"id": "cus_1"}, 201))
    fake.on("POST", "/payment-methods", err(400, "1137400", "CLIENT_ENCRYPTION_ERROR"))
    with pytest.raises(FlutterwaveRequestError):
        await fake.provider().charge(request=request())


async def test_voided_charge_is_failed():
    fake = FakeFlutterwave()
    wire(fake)
    fake.on("POST", "/charges", ok(charge_data(status="voided"), 201))
    result = await fake.provider().charge(request=request())
    assert result.status == "failed" and result.failure == "voided"


async def test_continue_charge_pin_otp_avs_bodies():
    fake = FakeFlutterwave()
    fake.on(
        "PUT",
        "/charges/chg_1",
        ok(charge_data(status="pending", next_action={"type": "requires_otp", "requires_otp": {}})),
    )
    p = fake.provider()
    r = await p.continue_charge(
        charge_id="chg_1", reference="r", step="pin", currency="USD",
        authorization=Authorization(type="pin", pin="1234"),  # type: ignore[arg-type]
    )  # fmt: skip
    assert r.status == "requires_action" and r.next_action == {"type": "requires_otp"}
    body = fake.bodies[-1]["authorization"]
    assert body["type"] == "pin" and "1234" not in json.dumps(body)
    assert body["pin"]["nonce"] and body["pin"]["encrypted_pin"]
    assert "X-Idempotency-Key" not in fake.requests[-1].headers  # PUT takes none

    fake.on("PUT", "/charges/chg_1", ok(charge_data()))
    r = await p.continue_charge(
        charge_id="chg_1", reference="r", step="otp", currency="USD",
        authorization=Authorization(type="otp", otp="123456"),  # type: ignore[arg-type]
    )  # fmt: skip
    assert r.ok and fake.bodies[-1]["authorization"] == {"type": "otp", "otp": {"code": "123456"}}

    addr = {
        "line1": "1 Main",
        "city": "NYC",
        "state": "NY",
        "country": "US",
        "postal_code": "10001",
    }
    await p.continue_charge(
        charge_id="chg_1", reference="r", step="avs", currency="USD",
        authorization=Authorization(type="avs", address=addr),
    )  # fmt: skip
    assert fake.bodies[-1]["authorization"] == {"type": "avs", "avs": {"address": addr}}


async def test_fetch_charge_returns_exact_minor_units():
    fake = FakeFlutterwave()
    fake.on(
        "GET",
        "/charges/chg_1",
        raw_json(
            200,
            json.dumps(
                {
                    "status": "success",
                    "data": {
                        "id": "chg_1",
                        "amount": 49.9,
                        "currency": "USD",
                        "reference": "ref-1",
                        "status": "succeeded",
                        "fees": [],
                    },
                }
            ),
        ),
    )
    snap = await fake.provider().fetch_charge(charge_id="chg_1")
    assert (snap.amount_minor, snap.currency, snap.reference, snap.status) == (
        4990,
        "USD",
        "ref-1",
        "succeeded",
    )


async def test_fetch_charge_rejects_unknown_status_and_bad_amount():
    fake = FakeFlutterwave()
    fake.on("GET", "/charges/chg_1", ok(charge_data(status="mystery")))
    with pytest.raises(ProviderError):
        await fake.provider().fetch_charge(charge_id="chg_1")
    fake.on(
        "GET",
        "/charges/chg_1",
        raw_json(
            200,
            '{"data":{"id":"chg_1","amount":1.005,"currency":"USD","reference":"r","status":"succeeded"}}',
        ),
    )
    with pytest.raises(ProviderError):
        await fake.provider().fetch_charge(charge_id="chg_1")


async def test_find_charge_by_reference_zero_one_many():
    fake = FakeFlutterwave()
    p = fake.provider()
    fake.on("GET", "/charges", ok([]))
    assert await p.find_charge_by_reference(reference="ref-1") is None
    fake.on("GET", "/charges", {"status": "failed", "error": {"code": "10404"}}, status=404)
    assert await p.find_charge_by_reference(reference="ref-1") is None
    fake.on("GET", "/charges", ok([charge_data(reference="ref-1")]))
    snap = await p.find_charge_by_reference(reference="ref-1")
    assert snap is not None and snap.provider_ref == "chg_1"
    fake.on(
        "GET",
        "/charges",
        ok([charge_data(reference="ref-1"), charge_data(id="chg_2", reference="ref-1")]),
    )
    with pytest.raises(ProviderError):
        await p.find_charge_by_reference(reference="ref-1")
    fake.on("GET", "/charges", ok([charge_data(reference="other")]))
    assert await p.find_charge_by_reference(reference="ref-1") is None


async def test_refund_pending_and_idempotency_and_reason_mapping():
    fake = FakeFlutterwave()
    fake.on(
        "POST",
        "/refunds",
        ok({"id": "rfd_1", "status": "new", "amount_refunded": Decimal("10.00")}, 201),
    )
    r = await fake.provider().refund(
        charge_id="chg_1",
        amount_minor=1000,
        currency="USD",
        reason="defect",
        idempotency_ref="tx-0123456789",
    )
    assert r.status == "pending" and r.provider_ref == "rfd_1" and not r.ok
    body = fake.bodies[0]
    assert body == {
        "charge_id": "chg_1",
        "amount": 10.0,
        "reason": "requested_by_customer",
        "meta": {"paintacles_reason": "defect"},
    }
    assert fake.requests[0].headers["X-Idempotency-Key"] == "refund:tx-0123456789"


async def test_refund_business_rejection_is_failed_not_exception():
    fake = FakeFlutterwave()
    fake.on("POST", "/refunds", err(400, "1402400", "REFUND_AMOUNT_INVALID"))
    r = await fake.provider().refund(
        charge_id="chg_1",
        amount_minor=99999,
        currency="USD",
        reason="lost",
        idempotency_ref="tx-0123456789",
    )
    assert r.status == "failed" and r.failure == "refund_amount_invalid"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("new", "pending"), ("pending", "pending"), ("requires_action", "pending"), ("succeeded", "succeeded"),
     ("completed", "succeeded"), ("failed", "failed"), ("cancelled", "failed"), ("???", "pending")],
)  # fmt: skip
async def test_fetch_refund_status_mapping_never_guesses_success(raw, expected):
    fake = FakeFlutterwave()
    fake.on(
        "GET",
        "/refunds/rfd_1",
        ok(
            {
                "id": "rfd_1",
                "status": raw,
                "amount_refunded": Decimal("10.00"),
                "charge_id": "chg_1",
            }
        ),
    )
    snap = await fake.provider().fetch_refund(refund_id="rfd_1", currency="USD")
    assert snap.status == expected and snap.amount_minor == 1000 and snap.charge_id == "chg_1"


async def test_customer_conflict_adopts_the_existing_provider_customer():
    fake = FakeFlutterwave()
    fake.on("POST", "/customers/search", ok([{"id": "cus_existing", "email": "BUYER@example.com"}]))
    fake.on("POST", "/customers", err(409, "10409", "RESOURCE_CONFLICT"))
    fake.on("POST", "/payment-methods", ok({"id": "pmd_1"}, 201))
    fake.on("POST", "/charges", ok(charge_data(), 201))
    result = await fake.provider().charge(request=request())
    assert result.ok and result.provider_customer_id == "cus_existing"
    assert fake.bodies[1] == {"email": "buyer@example.com"}
    assert fake.bodies[2]["customer_id"] == "cus_existing"
    search_keys = {
        r.headers["X-Idempotency-Key"] for r in fake.requests if r.url.path.endswith("search")
    }
    assert all(k.startswith("search:") for k in search_keys)


async def test_unresolvable_customer_conflict_raises():
    fake = FakeFlutterwave()
    fake.on("POST", "/customers/search", ok([]))
    fake.on("POST", "/customers", err(409, "10409", "RESOURCE_CONFLICT"))
    with pytest.raises(ProviderError):
        await fake.provider().charge(request=request())
