"""Build shared/data/countries.json (run by hand; the output is committed and reviewed).

Needs the dev-only `pycountry` package for ISO 3166-1 codes and names. Everything else is
hand-written below: postal patterns for the priority markets, countries with no postal
code, province lists where Printify rejects an address without one, and the countries
Printify and/or Printful do not ship to.

    .venv/bin/python scripts/build_country_table.py
"""

import json
from pathlib import Path

import pycountry

OUT = Path(__file__).resolve().parent.parent / "shared" / "data" / "countries.json"

# Countries one or both providers do not serve (provider help centers, checked per release by
# scripts/verify_country_coverage.py against the stored shipping profiles). XK (Kosovo) is not
# an ISO 3166-1 code and so is absent from the table, which makes it unsupported too.
BLOCKED = {"CU", "IR", "KP", "SY", "RU", "BY", "UA", "PS", "EC"}

POSTAL = {
    "US": (r"^\d{5}(-\d{4})?$", "90210"),
    "CA": (r"^[A-Za-z]\d[A-Za-z][ -]?\d[A-Za-z]\d$", "K1A 0B1"),
    "GB": (r"^[A-Za-z]{1,2}\d[A-Za-z\d]? ?\d[A-Za-z]{2}$", "SW1A 1AA"),
    "AU": (r"^\d{4}$", "2000"),
    "NG": (r"^\d{6}$", "100001"),
    "ZA": (r"^\d{4}$", "0001"),
    "KE": (r"^\d{5}$", "00100"),
    "IE": (r"^[A-Za-z]\d{2} ?[A-Za-z\d]{4}$", "D02 X285"),
    "DE": (r"^\d{5}$", "10115"),
    "FR": (r"^\d{5}$", "75001"),
    "ES": (r"^\d{5}$", "28001"),
    "IT": (r"^\d{5}$", "00100"),
    "NL": (r"^\d{4} ?[A-Za-z]{2}$", "1012 AB"),
    "IN": (r"^\d{6}$", "110001"),
    "BR": (r"^\d{5}-?\d{3}$", "01310-100"),
    "MX": (r"^\d{5}$", "06000"),
    "JP": (r"^\d{3}-?\d{4}$", "100-0001"),
}
GENERIC = (r"^[A-Za-z0-9][A-Za-z0-9 \-]{1,9}$", "12345")
NO_POSTAL = {
    "AE",
    "AG",
    "AO",
    "AW",
    "BF",
    "BI",
    "BJ",
    "BO",
    "BS",
    "BW",
    "BZ",
    "CD",
    "CF",
    "CG",
    "CI",
    "CK",
    "CM",
    "DJ",
    "DM",
    "ER",
    "FJ",
    "GD",
    "GH",
    "GM",
    "GQ",
    "GY",
    "HK",
    "KI",
    "KM",
    "KN",
    "LC",
    "ML",
    "MO",
    "MR",
    "MW",
    "NR",
    "NU",
    "QA",
    "RW",
    "SB",
    "SC",
    "SL",
    "SR",
    "ST",
    "TD",
    "TG",
    "TK",
    "TL",
    "TO",
    "TV",
    "UG",
    "VU",
    "YE",
    "ZW",
}

PROVINCES = {
    "US": [
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "DC",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "AA",
        "AE",
        "AP",
    ],
    "CA": ["AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"],
    "AU": ["ACT", "NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA"],
}


def main() -> None:
    rows = []
    for country in sorted(pycountry.countries, key=lambda c: c.alpha_2):
        code = country.alpha_2
        if code in NO_POSTAL:
            pattern, example, required = None, None, False
        else:
            pattern, example = POSTAL.get(code, GENERIC)
            required = True
        rows.append(
            {
                "code": code,
                "name": getattr(country, "common_name", None) or country.name,
                "shippable": code not in BLOCKED,
                "postal_required": required,
                "postal_pattern": pattern,
                "postal_example": example,
                "province_required": code in PROVINCES,
                "provinces": PROVINCES.get(code, []),
            }
        )
    OUT.write_text(json.dumps(rows, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
    print(f"{len(rows)} countries, {sum(r['shippable'] for r in rows)} shippable -> {OUT}")


if __name__ == "__main__":
    main()
