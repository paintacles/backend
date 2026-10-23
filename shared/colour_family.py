"""Group the supplier's garment colours into the few families a shopper filters by.

A catalog with several blank suppliers carries dozens of colour names ("Heather Navy",
"Midnight", "Dark Heather"). Each value already comes with a hex code, so the family is read
from the colour itself rather than from a name list that every new supplier would outgrow.
"""

from __future__ import annotations

import colorsys
import re

FAMILIES = (
    "black",
    "white",
    "grey",
    "navy",
    "blue",
    "purple",
    "pink",
    "red",
    "orange",
    "yellow",
    "green",
    "brown",
    "natural",
)

_HEX = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")


def colour_family(hex_code: str | None) -> str | None:
    """The family of a `#rrggbb` (or `#rgb`) colour; None when there is no usable code."""
    match = _HEX.match((hex_code or "").strip())
    if not match:
        return None
    digits = match.group(1)
    if len(digits) == 3:
        digits = "".join(c * 2 for c in digits)
    r, g, b = (int(digits[i : i + 2], 16) / 255 for i in (0, 2, 4))
    hue, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    degrees = hue * 360

    # Lightness first: near-black and near-white read as black or white whatever their tint.
    if lightness < 0.13:
        return "black"
    if lightness > 0.93 and saturation < 0.5:
        return "white"
    # Charcoal and slate carry a faint blue that is still grey to a shopper.
    if saturation < 0.2:
        return "grey" if lightness < 0.85 else "white"
    # Warm and pale: the sand, cream and natural tones blanks come in.
    if 20 <= degrees < 60 and lightness > 0.72 and saturation < 0.8:
        return "natural"
    # Warm and dark or dusty: chocolate, tan, camel.
    if 15 <= degrees < 45 and (lightness < 0.42 or saturation < 0.5):
        return "brown"
    if degrees < 12 or degrees >= 345:
        return "pink" if lightness > 0.72 else "red"
    if degrees < 40:
        return "orange"
    if degrees < 68:
        return "yellow"
    if degrees < 170:
        return "green"
    if degrees < 255:
        return "navy" if lightness < 0.3 else "blue"
    if degrees < 290:
        return "purple"
    return "pink" if lightness > 0.45 else "purple"
