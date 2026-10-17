from tests.support import ADMIN_ACTOR

"""Admin FX rates: the guards that keep a typo from repricing the catalog."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from domains.catalog.models import CurrencyRate, CurrencyRateChange

URL = "/api/v1/admin/currency-rates"
OK = {
    "per_usd": "0.92",
    "round_step_minor": 50,
    "reason": "launch rate for the shop",
    "confirmed": True,
}


async def test_setting_a_rate_needs_reason_confirmation_and_the_admin_role(
    client, admin_headers, customer_headers
):
    assert (await client.put(f"{URL}/EUR", json=OK, headers=customer_headers)).status_code == 403
    assert (await client.put(f"{URL}/EUR", json=OK)).status_code == 401
    no_reason = await client.put(
        f"{URL}/EUR", json={**OK, "reason": "short"}, headers=admin_headers
    )
    assert no_reason.status_code == 422
    unconfirmed = await client.put(
        f"{URL}/EUR", json={**OK, "confirmed": False}, headers=admin_headers
    )
    assert unconfirmed.status_code == 422 and unconfirmed.json()["error"]["code"] == "unconfirmed"
    for bad in ({"per_usd": "0"}, {"per_usd": "-1"}, {"round_step_minor": 0}):
        r = await client.put(f"{URL}/EUR", json={**OK, **bad}, headers=admin_headers)
        assert r.status_code == 422, bad


async def test_only_supported_non_usd_currencies_have_rates(client, admin_headers):
    for code in ("USD", "JPY", "xyz"):
        r = await client.put(f"{URL}/{code}", json=OK, headers=admin_headers)
        assert r.status_code == 422 and r.json()["error"]["code"] == "unsupported_currency", code
    lower = await client.put(f"{URL}/eur", json=OK, headers=admin_headers)
    assert lower.status_code == 200 and lower.json()["currency"] == "EUR"


async def test_a_large_move_needs_a_second_flag_and_every_change_is_recorded(
    client, db, admin_headers
):
    first = await client.put(
        f"{URL}/NGN",
        json={**OK, "per_usd": "1500", "round_step_minor": 10000},
        headers=admin_headers,
    )
    assert first.status_code == 200 and first.json()["fresh"] is True
    typo = await client.put(
        f"{URL}/NGN",
        json={**OK, "per_usd": "150", "round_step_minor": 10000},
        headers=admin_headers,
    )
    assert typo.status_code == 409 and typo.json()["error"]["code"] == "rate_change_too_large"
    small = await client.put(
        f"{URL}/NGN",
        json={**OK, "per_usd": "1600", "round_step_minor": 10000},
        headers=admin_headers,
    )
    assert small.status_code == 200
    forced = await client.put(
        f"{URL}/NGN",
        json={**OK, "per_usd": "150", "round_step_minor": 10000, "allow_large_change": True},
        headers=admin_headers,
    )
    assert forced.status_code == 200
    changes = (
        (await db.execute(select(CurrencyRateChange).order_by(CurrencyRateChange.created_at)))
        .scalars()
        .all()
    )
    assert [
        (str(c.old_per_usd) if c.old_per_usd else None, str(c.new_per_usd)) for c in changes
    ] == [
        (None, "1500.00000000"),
        ("1500.00000000", "1600.00000000"),
        ("1600.00000000", "150.00000000"),
    ]
    assert all(c.actor == ADMIN_ACTOR and c.reason for c in changes)


async def test_listing_shows_age_freshness_and_what_is_missing(client, db, admin_headers):
    await client.put(f"{URL}/EUR", json=OK, headers=admin_headers)
    await db.execute(
        update(CurrencyRate).values(updated_at=datetime.now(UTC) - timedelta(hours=80))
    )
    body = (await client.get(URL, headers=admin_headers)).json()
    (eur,) = body["rates"]
    assert eur["currency"] == "EUR" and eur["fresh"] is False and eur["age_hours"] > 79
    assert body["missing"] == ["GBP", "NGN"]
    assert body["recent_changes"][0]["currency"] == "EUR"
