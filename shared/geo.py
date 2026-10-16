"""Countries, postal codes and provinces: one registry shared by the API and the UI.

The table (shared/data/countries.json) is built by scripts/build_country_table.py and
loaded once at import. Validators raise ValueError carrying a stable code so the API can
tell the UI exactly which field failed and why:
unsupported_country, invalid_postal_code, province_required, invalid_province.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

_DATA = Path(__file__).resolve().parent / "data" / "countries.json"


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    shippable: bool
    postal_required: bool
    postal_pattern: str | None
    postal_example: str | None
    province_required: bool
    provinces: tuple[str, ...]

    def public(self) -> dict:
        return {
            "code": self.code,
            "name": self.name,
            "postal_required": self.postal_required,
            "postal_pattern": self.postal_pattern,
            "postal_example": self.postal_example,
            "province_required": self.province_required,
            "provinces": list(self.provinces),
        }


def _load() -> dict[str, Country]:
    rows = json.loads(_DATA.read_text(encoding="utf-8"))
    return {
        r["code"]: Country(
            code=r["code"],
            name=r["name"],
            shippable=r["shippable"],
            postal_required=r["postal_required"],
            postal_pattern=r["postal_pattern"],
            postal_example=r["postal_example"],
            province_required=r["province_required"],
            provinces=tuple(r["provinces"]),
        )
        for r in rows
    }


COUNTRIES: dict[str, Country] = _load()
_POSTAL_RES = {c.code: re.compile(c.postal_pattern) for c in COUNTRIES.values() if c.postal_pattern}


def shippable_countries() -> list[Country]:
    return [c for c in COUNTRIES.values() if c.shippable]


def normalize_country(raw: str) -> str:
    """ "us" -> "US". Raises ValueError("unsupported_country") for anything we cannot ship to."""
    code = (raw or "").strip().upper()
    country = COUNTRIES.get(code)
    if country is None or not country.shippable:
        raise ValueError("unsupported_country")
    return code


def validate_postal(country: str, postal_code: str) -> str:
    """Return the cleaned postal code or raise ValueError("invalid_postal_code")."""
    info = COUNTRIES[country]
    cleaned = (postal_code or "").strip()
    if not cleaned:
        if info.postal_required:
            raise ValueError("invalid_postal_code")
        return ""
    pattern = _POSTAL_RES.get(country)
    if pattern is not None and not pattern.match(cleaned):
        raise ValueError("invalid_postal_code")
    return cleaned


def validate_province(country: str, province: str | None) -> str | None:
    """Return the canonical province or raise province_required / invalid_province."""
    info = COUNTRIES[country]
    cleaned = (province or "").strip()
    if not info.province_required:
        return cleaned or None
    if not cleaned:
        raise ValueError("province_required")
    canonical = cleaned.upper()
    if canonical not in info.provinces:
        raise ValueError("invalid_province")
    return canonical
