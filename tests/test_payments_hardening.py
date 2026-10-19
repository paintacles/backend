"""Payment hardening: bounded authorization input, single-shot authorization PUT, an encoded
charge lookup, a customer response without the provider's id, and a daily cap on refund asks."""

import pytest
from pydantic import ValidationError

from domains.payments import service as payments_service
from domains.payments.providers import Authorization
from shared.providers import ProviderError
from tests.flutterwave_fake import FakeFlutterwave, err, ok
from tests.support import register
from tests.test_flutterwave_provider import charge_data
from tests.test_payments_async import _paid

ADDRESS = {
    "line1": "1 Main",
    "city": "NYC",
    "state": "NY",
    "country": "US",
    "postal_code": "10001",
}
ASK = "/api/v1/payments/{}/refund-requests"
ADMIN = "/api/v1/payments/admin"
DECISION = {"reason": "Reviewed and agreed to this", "confirmed": True}


# -- AVS address ---------------------------------------------------------------------------


def test_a_valid_avs_address_is_accepted():
    assert Authorization(type="avs", address=ADDRESS).address == ADDRESS


@pytest.mark.parametrize(
    "address",
    [
        {**ADDRESS, "extra": "x"},  # a key we never ask for
        {**ADDRESS, "line1": "x" * 101},  # over the length cap
        {**ADDRESS, "city": "   "},  # empty
        {k: v for k, v in ADDRESS.items() if k != "state"},  # missing
        {**ADDRESS, "country": "USA"},  # not alpha-2
        {f"k{i}": "v" for i in range(5000)},  # a pile of keys
    ],
)
def test_an_avs_address_outside_the_five_bounded_fields_is_rejected(address):
    with pytest.raises(ValidationError):
        Authorization(type="avs", address=address)


def test_an_avs_value_at_the_limit_passes():
    assert Authorization(type="avs", address={**ADDRESS, "line1": "x" * 100})


# -- the authorization PUT is never retried ---------------------------------------------------


@pytest.mark.parametrize("failure", [err(502, "1"), err(500, "1")])
async def test_authorization_is_sent_once_even_when_the_provider_errors(failure):
    fake = FakeFlutterwave()
    fake.on("PUT", "/charges/chg_1", failure)
    with pytest.raises(ProviderError):
        await fake.provider().continue_charge(
            charge_id="chg_1",
            reference="r",
            step="otp",
            currency="USD",
            authorization=Authorization(type="otp", otp="123456"),  # type: ignore[arg-type]
        )
    assert [r.method for r in fake.requests] == ["PUT"]  # one attempt, no replayed OTP


async def test_reads_are_still_retried():
    fake = FakeFlutterwave()
    attempts = []

    def flaky(request, body):
        attempts.append(1)
        return err(502, "1") if len(attempts) < 3 else ok(charge_data())

    fake.on("GET", "/charges/chg_1", flaky)
    snap = await fake.provider().fetch_charge(charge_id="chg_1")
    assert snap.provider_ref == "chg_1" and len(attempts) == 3


# -- the charge lookup encodes its reference ----------------------------------------------------


async def test_the_reference_is_percent_encoded_in_the_lookup():
    fake = FakeFlutterwave()
    fake.on("GET", "/charges", ok([]))
    assert await fake.provider().find_charge_by_reference(reference="a&b#c d") is None
    assert fake.requests[-1].url.query == b"reference=a%26b%23c%20d"


# -- the customer never sees the provider's charge id -------------------------------------------


async def test_the_customer_payment_response_has_no_provider_ref(client, db, admin_headers):
    h = await register(client)
    order, pay = await _paid(client, db, h, admin_headers)
    assert pay["status"] == "confirmed" and "provider_ref" not in pay
    fetched = (await client.get(f"/api/v1/payments/orders/{order['id']}", headers=h)).json()
    assert fetched["status"] == "confirmed" and "provider_ref" not in fetched


# -- refund asks are capped per day -----------------------------------------------------------


async def _ask(client, h, pay_id, amount=100):
    return await client.post(
        ASK.format(pay_id), json={"amount_minor": amount, "reason": "defect"}, headers=h
    )


async def test_asking_and_withdrawing_in_a_loop_hits_a_daily_cap(client, db, admin_headers):
    h = await register(client)
    _order, pay = await _paid(client, db, h, admin_headers, qty=2)
    for _ in range(payments_service.MAX_REFUND_REQUESTS_PER_DAY):
        made = await _ask(client, h, pay["id"])
        assert made.status_code == 201
        cancelled = await client.post(
            f"{ASK.format(pay['id'])}/{made.json()['id']}/cancel", headers=h
        )
        assert cancelled.status_code == 200  # nothing stays open, so only the daily cap can fire
    blocked = await _ask(client, h, pay["id"])
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "too_many_refund_requests"
    assert "24 hours" in blocked.json()["error"]["message"]


async def test_the_daily_cap_does_not_stop_an_admin_refund(client, db, admin_headers, scripted):
    h = await register(client)
    _order, pay = await _paid(client, db, h, admin_headers, qty=2)
    for _ in range(payments_service.MAX_REFUND_REQUESTS_PER_DAY):
        made = await _ask(client, h, pay["id"])
        await client.post(f"{ASK.format(pay['id'])}/{made.json()['id']}/cancel", headers=h)
    direct = await client.post(
        f"{ADMIN}/{pay['id']}/refunds",
        json={"amount_minor": 100, "refund_reason": "lost", **DECISION},
        headers=admin_headers,
    )
    assert direct.status_code == 201
