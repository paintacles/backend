from tests.support import ADMIN_ACTOR

"""Registration, phone, onboarding, address rules, meta routes and admin customer reads."""

import uuid

import pytest
from sqlalchemy import func, select

from domains.customers.models import Address, CustomerAccessLog

C = "/api/v1/customers"
ADDR = {
    "first_name": "Ada",
    "last_name": "Obi",
    "line1": "1 Marina Rd",
    "city": "Lagos",
    "country": "NG",
    "postal_code": "100001",
}


def _body(**over):
    base = {
        "email": f"u-{uuid.uuid4().hex[:8]}@example.com",
        "password": "correct-horse-12",
        "phone": "+2348031234567",
        "first_name": "Ada",
        "last_name": "Lovelace",
    }
    return {**base, **over}


async def _register(client, **over):
    r = await client.post(f"{C}/register", json=_body(**over))
    assert r.status_code == 201, r.text[:300]
    return r.json(), {"Authorization": f"Bearer {r.json()['token']}"}


def _types(r) -> list[tuple[str, str]]:
    return [
        (e["field"].removeprefix("body."), e["type"]) for e in r.json()["error"]["meta"]["errors"]
    ]


# -- email ---------------------------------------------------------------------------------


async def test_email_is_case_insensitive(client):
    await _register(client, email="Jane@Example.com")
    again = await client.post(f"{C}/register", json=_body(email="jane@example.com"))
    assert again.status_code == 409 and again.json()["error"]["code"] == "email_taken"
    login = await client.post(
        f"{C}/login", json={"email": "JANE@EXAMPLE.COM", "password": "correct-horse-12"}
    )
    assert login.status_code == 200 and login.json()["customer"]["email"] == "jane@example.com"


async def test_email_is_not_changed_through_the_profile_route(client):
    _, h = await _register(client)
    r = await client.patch(f"{C}/me", json={"email": "other@example.com"}, headers=h)
    assert r.status_code == 422  # it has its own confirmed flow (test_account_controls)


# -- phone ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "phone",
    [
        None,
        "",
        "+1234567",
        "+1234567890123456",
        "0123456789",
        "+abc",
        "415-555-0100",
        "+12345678",
        "+1 123 456 7890",
    ],
)
async def test_registration_rejects_bad_phone(client, phone):
    body = _body()
    if phone is None:
        del body["phone"]
    else:
        body["phone"] = phone
    r = await client.post(f"{C}/register", json=body)
    assert r.status_code == 422
    assert r.json()["error"]["field"].endswith("phone")


async def test_phone_is_stored_canonical_and_returned_to_its_owner(client):
    data, h = await _register(client, phone="+234 803 123 4567")
    assert data["customer"]["phone"] == "+2348031234567"
    me = (await client.get(f"{C}/me", headers=h)).json()
    assert me["phone"] == "+2348031234567"


async def test_phone_cannot_be_cleared_or_set_to_nonsense(client):
    _, h = await _register(client)
    for bad in (None, "", "12"):
        r = await client.patch(f"{C}/me", json={"phone": bad}, headers=h)
        assert r.status_code == 422 and ("phone", "invalid_phone") in _types(r)
    ok = await client.patch(f"{C}/me", json={"phone": "+44 7911 123456"}, headers=h)
    assert ok.status_code == 200 and ok.json()["phone"] == "+447911123456"


# -- names ---------------------------------------------------------------------------------


@pytest.mark.parametrize("field", ["first_name", "last_name"])
@pytest.mark.parametrize("value", [None, "", "   "])
async def test_registration_requires_both_names(client, field, value):
    body = _body()
    if value is None:
        del body[field]
    else:
        body[field] = value
    r = await client.post(f"{C}/register", json=body)
    assert r.status_code == 422
    assert r.json()["error"]["field"].endswith(field)


async def test_registration_trims_and_caps_names(client):
    data, _ = await _register(client, first_name="  Ada ", last_name=" Lovelace  ")
    assert (data["customer"]["first_name"], data["customer"]["last_name"]) == ("Ada", "Lovelace")
    r = await client.post(f"{C}/register", json=_body(last_name="x" * 121))
    assert r.status_code == 422 and r.json()["error"]["field"].endswith("last_name")


# -- preference ----------------------------------------------------------------------------


async def test_preferred_currency(client):
    data, h = await _register(client)
    assert data["customer"]["preferred_currency"] == "USD"
    ok = await client.patch(f"{C}/me/preferences", json={"preferred_currency": "ngn"}, headers=h)
    assert ok.status_code == 200 and ok.json()["preferred_currency"] == "NGN"
    for bad in ("JPY", None):
        r = await client.patch(f"{C}/me/preferences", json={"preferred_currency": bad}, headers=h)
        assert r.status_code == 422 and ("preferred_currency", "unsupported_currency") in _types(r)
    reg = await client.post(f"{C}/register", json=_body(preferred_currency="EUR"))
    assert reg.json()["customer"]["preferred_currency"] == "EUR"


# -- onboarding ----------------------------------------------------------------------------


async def test_onboarding_status_and_idempotent_setup(client, db):
    data, h = await _register(client)
    assert data["customer"]["onboarding"] == {
        "has_address": False,
        "email_verified": False,
        "complete": False,
    }
    body = {"address": ADDR}
    first = await client.post(f"{C}/me/onboarding", json=body, headers=h)
    assert first.status_code == 200
    # Address saved; the account is complete once the email is confirmed too.
    assert first.json()["onboarding"] == {
        "has_address": True,
        "email_verified": False,
        "complete": False,
    }
    again = await client.post(
        f"{C}/me/onboarding", json={**body, "address": {**ADDR, "city": "Abuja"}}, headers=h
    )
    assert again.status_code == 200
    addresses = (await db.execute(select(Address))).scalars().all()
    assert len(addresses) == 1 and addresses[0].city == "Abuja" and addresses[0].is_default
    assert addresses[0].phone == "+2348031234567"  # the account phone, saved once


# -- addresses -----------------------------------------------------------------------------


async def test_country_must_be_real_and_shippable_and_the_ui_is_told_which_field(client):
    _, h = await _register(client)
    for bad in ("ZZ", "USA", "RU", "", "U1"):
        r = await client.post(f"{C}/me/addresses", json={**ADDR, "country": bad}, headers=h)
        assert r.status_code == 422, bad
        assert ("country", "unsupported_country") in _types(r) or r.json()["error"][
            "field"
        ] == "country"
    ok = await client.post(f"{C}/me/addresses", json={**ADDR, "country": "ng"}, headers=h)
    assert ok.status_code == 201 and ok.json()["country"] == "NG"


@pytest.mark.parametrize(
    ("country", "postal", "province", "field", "code"),
    [
        ("US", "9021", "CA", "postal_code", "invalid_postal_code"),
        ("US", "90210", "", "province", "province_required"),
        ("US", "90210", "ZZ", "province", "invalid_province"),
        ("NG", "1000", None, "postal_code", "invalid_postal_code"),
        ("DE", "", None, "postal_code", "invalid_postal_code"),
    ],
)
async def test_postal_and_province_rules(client, country, postal, province, field, code):
    _, h = await _register(client)
    body = {**ADDR, "country": country, "postal_code": postal, "province": province}
    r = await client.post(f"{C}/me/addresses", json=body, headers=h)
    assert r.status_code == 422
    assert (field, code) in _types(r)
    assert "Value error" not in r.text


async def test_valid_us_address_and_postal_free_country(client):
    _, h = await _register(client)
    us = {**ADDR, "country": "US", "postal_code": "90210-1234", "province": "ca"}
    r = await client.post(f"{C}/me/addresses", json=us, headers=h)
    assert r.status_code == 201 and r.json()["province"] == "CA"
    gh = {**ADDR, "country": "GH", "postal_code": ""}
    assert (await client.post(f"{C}/me/addresses", json=gh, headers=h)).status_code == 201


async def test_patching_the_country_revalidates_the_whole_address(client):
    _, h = await _register(client)
    made = (await client.post(f"{C}/me/addresses", json=ADDR, headers=h)).json()
    r = await client.patch(f"{C}/me/addresses/{made['id']}", json={"country": "US"}, headers=h)
    assert r.status_code == 422 and r.json()["error"]["field"] in ("postal_code", "province")
    ok = await client.patch(
        f"{C}/me/addresses/{made['id']}",
        json={"country": "US", "postal_code": "90210", "province": "CA"},
        headers=h,
    )
    assert ok.status_code == 200 and ok.json()["country"] == "US"


async def test_address_phone_defaults_to_the_account_phone(client):
    _, h = await _register(client)
    a = (await client.post(f"{C}/me/addresses", json=ADDR, headers=h)).json()
    assert a["phone"] == "+2348031234567"
    b = (
        await client.post(f"{C}/me/addresses", json={**ADDR, "phone": "+44 7911 123456"}, headers=h)
    ).json()
    assert b["phone"] == "+447911123456"


# -- meta ----------------------------------------------------------------------------------


async def test_meta_countries_is_the_registry_the_server_validates_against(client):
    r = await client.get("/api/v1/meta/countries")
    assert r.status_code == 200 and "max-age=3600" in r.headers["cache-control"]
    rows = {c["code"]: c for c in r.json()}
    assert "NG" in rows and "RU" not in rows and "ZZ" not in rows
    assert rows["US"]["province_required"] and "CA" in rows["US"]["provinces"]
    assert rows["US"]["postal_example"] == "90210"
    _, h = await _register(client)
    for code in list(rows)[:25]:  # every offered country passes the server's own check
        body = {**ADDR, "country": code, "postal_code": rows[code]["postal_example"] or ""}
        if rows[code]["province_required"]:
            body["province"] = rows[code]["provinces"][0]
        assert (await client.post(f"{C}/me/addresses", json=body, headers=h)).status_code == 201


async def test_meta_currencies_follow_the_rates(client, admin_headers):
    r = await client.get("/api/v1/meta/currencies")
    by = {c["code"]: c for c in r.json()}
    assert by["USD"]["available"] and not by["EUR"]["available"] and by["NGN"]["symbol"] == "₦"
    assert "max-age=60" in r.headers["cache-control"]
    set_ = await client.put(
        "/api/v1/admin/currency-rates/EUR",
        json={
            "per_usd": "0.92",
            "round_step_minor": 50,
            "reason": "initial rate for launch",
            "confirmed": True,
        },
        headers=admin_headers,
    )
    assert set_.status_code == 200
    after = {c["code"]: c for c in (await client.get("/api/v1/meta/currencies")).json()}
    assert after["EUR"]["available"] and not after["GBP"]["available"]


# -- admin ---------------------------------------------------------------------------------


async def test_admin_reads_customers_and_every_phone_disclosure_is_logged(
    client, db, admin_headers
):
    data, h = await _register(client, email="finder@example.com")
    cid = data["customer"]["id"]
    listing = await client.get("/api/v1/admin/customers?email=find", headers=admin_headers)
    assert listing.status_code == 200
    (row,) = listing.json()["items"]
    assert row["email"] == "finder@example.com" and "+" not in row["phone_masked"][1:]
    assert row["phone_masked"].endswith("4567") and "803" not in row["phone_masked"]
    assert "phone" not in row

    assert (await db.scalar(select(func.count()).select_from(CustomerAccessLog))) == 0
    detail = await client.get(f"/api/v1/admin/customers/{cid}", headers=admin_headers)
    assert detail.status_code == 200 and detail.json()["phone"] == "+2348031234567"
    await client.get(f"/api/v1/admin/customers/{cid}", headers=admin_headers)
    logs = (await db.execute(select(CustomerAccessLog))).scalars().all()
    assert len(logs) == 2 and logs[0].admin_actor == ADMIN_ACTOR and logs[0].field == "phone"

    assert (await client.get(f"/api/v1/admin/customers/{cid}", headers=h)).status_code == 403
    assert (await client.get("/api/v1/admin/customers", headers=h)).status_code == 403
    missing = await client.get(f"/api/v1/admin/customers/{uuid.uuid4()}", headers=admin_headers)
    assert missing.status_code == 404
    assert (await db.scalar(select(func.count()).select_from(CustomerAccessLog))) == 2
