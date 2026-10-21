"""Public reference data the storefront builds its forms from: the countries we ship to
(with postal and province rules, the same registry the server validates against) and the
currencies currently on offer (a currency whose admin-set rate is missing or stale is
listed as unavailable rather than hidden)."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import SUPPORTED_CURRENCIES, fx_max_age_hours
from core.db import get_db
from core.rate_limit import limit
from domains.catalog import repository as catalog_repo
from domains.meta.schemas import CountryResponse, CurrencyResponse
from shared import geo
from shared.money import _SYMBOL, CURRENCY_EXPONENT

router = APIRouter(prefix="/meta", tags=["meta"])

_ORDER = ("USD", "EUR", "GBP", "NGN")


@router.get("/countries", response_model=list[CountryResponse])
@limit("default")
async def countries(request: Request, response: Response) -> list[dict]:
    _ = request
    response.headers["Cache-Control"] = "public, max-age=3600"
    return [c.public() for c in geo.shippable_countries()]


@router.get("/currencies", response_model=list[CurrencyResponse])
@limit("default")
async def currencies(
    request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> list[dict]:
    _ = request
    response.headers["Cache-Control"] = "public, max-age=60"
    now = datetime.now(UTC)
    rates = await catalog_repo.list_rates(db)
    max_age = fx_max_age_hours()
    out = []
    for code in sorted(SUPPORTED_CURRENCIES, key=lambda c: _ORDER.index(c) if c in _ORDER else 99):
        rate = rates.get(code)
        available = code == "USD" or (rate is not None and rate.is_fresh(now, max_age))
        out.append(
            {
                "code": code,
                "symbol": _SYMBOL.get(code, code),
                "exponent": CURRENCY_EXPONENT[code],
                "available": available,
            }
        )
    return out
