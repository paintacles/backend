"""Read-only live Printify check. Never creates, cancels, or modifies anything.

Loads PRINTIFY_API_TOKEN / PRINTIFY_SHOP_ID from .env without printing
them (presence + lengths only). Probes: shops, product page, empty orders,
webhooks, catalog v2 rate limit, 404 mapping on well-formed unknown order
ids, and the adapter's pure status/webhook mapping on doc shapes.
Run with venv python.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

failures = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


def _load_env() -> dict:
    env: dict[str, str] = {}
    try:
        with open(".env") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                env[key.strip()] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return env


async def main() -> None:
    env = _load_env()
    token = env.get("PRINTIFY_API_TOKEN", "") or os.getenv("PRINTIFY_API_TOKEN", "")
    shop_id = env.get("PRINTIFY_SHOP_ID", "") or os.getenv("PRINTIFY_SHOP_ID", "")
    check("token present", bool(token), f"len={len(token)}")
    check("shop_id present", bool(shop_id))
    if not token or not shop_id:
        raise SystemExit(1)

    import httpx2

    from domains.fulfillment.adapters.printify import PrintifyAdapter
    from shared.providers import ProviderNotFound

    client = httpx2.AsyncClient(
        base_url="https://api.printify.com",
        headers={"Authorization": "Bearer REDACTED", "User-Agent": "paintacles-live-check"},
    )
    # Swap in the real token without ever printing it.
    client.headers["Authorization"] = f"Bearer {token}"

    async def get(path: str):
        response = await client.get(path, timeout=httpx2.Timeout(15.0, connect=5.0))
        return response

    r = await get("/v1/shops.json")
    check("shops 200", r.status_code == 200, r.status_code)
    shops = r.json()
    check("shop matches", any(str(s.get("id")) == shop_id for s in shops), len(shops))

    r = await get(f"/v1/shops/{shop_id}/products.json?limit=1")
    body = r.json()
    check("products 200", r.status_code == 200, r.status_code)
    check("products envelope", isinstance(body, dict) and "data" in body, sorted(body)[:5])

    r = await get(f"/v1/shops/{shop_id}/orders.json?limit=1")
    check("orders 200", r.status_code == 200, r.status_code)

    r = await get(f"/v1/shops/{shop_id}/webhooks.json")
    topics = {w.get("topic") for w in r.json()} if r.status_code == 200 else set()
    check("webhooks 200", r.status_code == 200, r.status_code)
    check("no phantom order:cancelled", "order:cancelled" not in topics, sorted(topics)[:8])

    v2 = await client.get(
        "/v2/catalog/blueprints/706/print_providers/99/shipping.json",
        timeout=httpx2.Timeout(15.0, connect=5.0),
    )
    check("v2 shipping 200", v2.status_code == 200, v2.status_code)
    check(
        "v2 rate limit is 60",
        v2.headers.get("x-ratelimit-limit") == "60",
        v2.headers.get("x-ratelimit-limit"),
    )

    adapter = PrintifyAdapter(token, shop_id)
    try:
        await adapter.get_order(provider_order_id="5a96f649b2439217d070f507")
        check("unknown hex order 404", False, "unexpected 200")
    except ProviderNotFound:
        check("unknown hex order 404", True)
    for raw, want in [
        ("pending", "created"),
        ("in-production", "routed"),
        ("canceled", "cancelled"),
        ("fulfilled", "fulfilled"),
        ("has-issues", None),
    ]:
        check(f"map {raw}", adapter.map_status(raw, False) == want, adapter.map_status(raw, False))
    event = adapter.parse_webhook(
        {
            "id": "e",
            "type": "order:updated",
            "resource": {"id": "x", "type": "order", "data": {"status": "in-production"}},
        }
    )
    check("webhook updated parses", event is not None and event.status_raw == "in-production")
    assert event is not None
    event = adapter.parse_webhook({"id": "e", "type": "order:cancelled", "resource": {}})
    check("phantom topic dropped", event is None)
    await client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL LIVE READ-ONLY CHECKS PASSED")
