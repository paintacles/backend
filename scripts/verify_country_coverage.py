"""Compare the country registry with the shipping rates saved for active products.

Reads `provider_shipping_profiles` (no network). A product's real coverage is whatever its
profiles say, with REST_OF_THE_WORLD standing for every shippable country not listed. Reports:

  - shippable registry countries that NO active product's profiles serve (exit code 1);
  - profile countries missing from the registry (informational).

Run before each release and monthly:  .venv/bin/python scripts/verify_country_coverage.py
"""

import asyncio
import sys

from sqlalchemy import select

from core.db import async_session_factory
from domains.fulfillment.models import ProviderShippingProfile
from shared import geo

REST = "REST_OF_THE_WORLD"


def coverage(profile_countries: list[list[str]]) -> tuple[set[str], set[str]]:
    """(countries served by at least one profile, profile countries unknown to the registry)."""
    shippable = {c.code for c in geo.shippable_countries()}
    served: set[str] = set()
    unknown: set[str] = set()
    for countries in profile_countries:
        named = {c for c in countries if c != REST}
        served |= named & shippable
        unknown |= named - set(geo.COUNTRIES)
        if REST in countries:
            served |= shippable - named
    return served, unknown


async def main() -> int:
    async with async_session_factory() as session:
        rows = (await session.execute(select(ProviderShippingProfile.countries))).scalars().all()
    if not rows:
        print("no saved shipping rates: run the shipping sync first")
        return 1
    served, unknown = coverage([list(r) for r in rows])
    shippable = {c.code for c in geo.shippable_countries()}
    unserved = sorted(shippable - served)
    if unknown:
        print("profile countries not in the registry:", ", ".join(sorted(unknown)))
    if unserved:
        print(f"{len(unserved)} shippable countries no saved profile serves:", ", ".join(unserved))
        return 1
    print(f"ok: all {len(shippable)} shippable countries are served by a saved profile")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
