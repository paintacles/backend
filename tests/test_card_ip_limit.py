"""Card routes are limited per customer AND per caller address.

The per-customer limit alone lets a card tester rotate through fresh accounts, each with its
own allowance. The per-address limit closes that, but only once the address is the caller's:
behind an unconfigured proxy every customer shares one address and the cap would be an outage.
"""

import pytest

from core import rate_limit
from tests.support import make_order, pay_body, register

PROXY = "X-Forwarded-For"


def pay_url(order) -> str:
    return f"/api/v1/payments/orders/{order['id']}/pay"


async def customers(client, admin_headers, count: int):
    out = []
    for _ in range(count):
        h = await register(client)
        out.append((h, await make_order(client, h, admin_headers)))
    return out


def test_the_limit_is_out_of_reach_until_the_proxy_header_is_configured(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HEADER", raising=False)
    assert rate_limit._card_ip_limit() == rate_limit._NEVER_REACHED
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", "   ")
    assert rate_limit._card_ip_limit() == rate_limit._NEVER_REACHED
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", PROXY)
    assert rate_limit._card_ip_limit() == rate_limit.LIMITS["card_ip"] == "30/minute"


def test_the_per_address_limit_is_shared_across_instances():
    assert "card_ip" in rate_limit.SHARED_SURFACES


async def test_rotating_accounts_from_one_address_hits_the_address_limit(
    client, admin_headers, rate_limits_on, monkeypatch
):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", PROXY)
    four = await customers(client, admin_headers, 4)
    codes = []
    for h, order in four:  # 4 customers x 8 attempts: each under their own 10/min
        for _ in range(8):
            r = await client.post(
                pay_url(order), json=pay_body(), headers={**h, PROXY: "203.0.113.9"}
            )
            codes.append(r.status_code)
    assert 429 not in codes[:30]  # the first thirty from this address are served
    assert codes[30:] == [429, 429]
    blocked = await client.post(
        pay_url(four[3][1]), json=pay_body(), headers={**four[3][0], PROXY: "203.0.113.9"}
    )
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert int(blocked.headers["Retry-After"]) > 0


async def test_another_address_is_unaffected(client, admin_headers, rate_limits_on, monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", PROXY)
    four = await customers(client, admin_headers, 4)
    for h, order in four:
        for _ in range(8):
            await client.post(pay_url(order), json=pay_body(), headers={**h, PROXY: "203.0.113.9"})
    h, order = four[0]
    elsewhere = await client.post(
        pay_url(order), json=pay_body(), headers={**h, PROXY: "198.51.100.77"}
    )
    assert elsewhere.status_code in (200, 201, 409)  # a different caller, not a 429


async def test_authorize_is_covered_by_the_same_address_limit(
    client, admin_headers, rate_limits_on, monkeypatch
):
    monkeypatch.setenv("TRUSTED_PROXY_HEADER", PROXY)
    h, _order = (await customers(client, admin_headers, 1))[0]
    url = "/api/v1/payments/00000000-0000-0000-0000-000000000001/authorize"
    body = {"type": "otp", "otp": "123456"}
    codes = []
    for _ in range(9):
        r = await client.post(url, json=body, headers={**h, PROXY: "203.0.113.50"})
        codes.append(r.status_code)
    assert 429 not in codes  # nine is under the per-customer ten
    # Fill the address allowance with other customers' attempts, then see this one blocked.
    others = await customers(client, admin_headers, 3)
    for oh, _order in others:
        for _ in range(8):
            await client.post(url, json=body, headers={**oh, PROXY: "203.0.113.50"})
    final = await client.post(url, json=body, headers={**h, PROXY: "203.0.113.50"})
    assert final.status_code == 429


@pytest.mark.parametrize("header", [None, ""])
async def test_without_the_proxy_header_customers_are_not_throttled_together(
    client, admin_headers, rate_limits_on, monkeypatch, header
):
    if header is None:
        monkeypatch.delenv("TRUSTED_PROXY_HEADER", raising=False)
    else:
        monkeypatch.setenv("TRUSTED_PROXY_HEADER", header)
    four = await customers(client, admin_headers, 4)
    codes = []
    for h, order in four:  # all four share the socket address; 32 requests in a minute
        for _ in range(8):
            codes.append(
                (await client.post(pay_url(order), json=pay_body(), headers=h)).status_code
            )
    assert 429 not in codes


async def test_one_customer_cannot_multiply_the_card_allowance_with_more_orders(
    client, admin_headers, rate_limits_on
):
    """The card counters are not scoped by URL: every order's pay route shares one allowance."""
    h = await register(client)
    orders = [await make_order(client, h, admin_headers) for _ in range(3)]
    codes = []
    for i in range(12):
        order = orders[i % 3]
        codes.append((await client.post(pay_url(order), json=pay_body(), headers=h)).status_code)
    assert 429 not in codes[:10]
    assert codes[10:] == [429, 429]


async def test_pay_and_authorize_draw_on_the_same_customer_allowance(
    client, admin_headers, rate_limits_on
):
    h = await register(client)
    order = await make_order(client, h, admin_headers)
    for _ in range(5):
        await client.post(pay_url(order), json=pay_body(), headers=h)
    url = "/api/v1/payments/00000000-0000-0000-0000-000000000001/authorize"
    codes = [
        (await client.post(url, json={"type": "otp", "otp": "123456"}, headers=h)).status_code
        for _ in range(6)
    ]
    assert codes[:5] != [429] * 5 and codes[5] == 429  # five pays + five authorizes = ten
