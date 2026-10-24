"""Phone numbers: one canonical E.164 form everywhere."""

import re

import phonenumbers

# Digits with the usual separators, and a leading "+": no letters ("1-800-FLOWERS"), no
# extensions, no national numbers that would need a guessed region.
_SHAPE = re.compile(r"^\+[\d\s\-\.\(\)]+$")


def normalize_phone(raw: str) -> str:
    """ "+1 (415) 555-0100" -> "+14155550100". Raises ValueError("invalid_phone").

    Valid means libphonenumber knows the number: a real country code and a length and
    leading digits that country's plan allows. Shape alone (8 to 15 digits) let
    "+1 123 456 7890" and "+999 1234 5678" through to the carrier.
    """
    text = (raw or "").strip()
    if not _SHAPE.match(text):
        raise ValueError("invalid_phone")
    try:
        number = phonenumbers.parse(text, None)
    except phonenumbers.NumberParseException:
        raise ValueError("invalid_phone") from None
    if not phonenumbers.is_valid_number(number):
        raise ValueError("invalid_phone")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
