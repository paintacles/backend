"""Turns a request into the closed labels a visit is counted under. The server decides every
label: nothing the visitor sends in a body can become one, and the raw browser description is
read here and dropped."""

import os
import re
from collections.abc import Mapping
from enum import StrEnum

from core.config import visitor_country_header

UNKNOWN_COUNTRY = "unknown"
# Cloudflare writes these for "no country" and Tor; they are not places.
_NOT_A_COUNTRY = frozenset({"XX", "T1", "ZZ"})
_MAX_AGENT = 512
_COUNTRY = re.compile(r"^[A-Za-z]{2}$")
# Best effort: a crawler that hides itself is counted, so tallies are approximate.
_BOT = re.compile(
    r"bot\b|bot/|crawl|spider|slurp|facebookexternalhit|bingpreview|headless|lighthouse|"
    r"pingdom|uptime|monitor|curl/|wget/|python-requests|httpclient|go-http-client",
    re.IGNORECASE,
)


class VisitDevice(StrEnum):
    MOBILE = "mobile"
    TABLET = "tablet"
    DESKTOP = "desktop"
    OTHER = "other"


class VisitSystem(StrEnum):
    ANDROID = "android"
    IOS = "ios"
    WINDOWS = "windows"
    MACOS = "macos"
    LINUX = "linux"
    OTHER = "other"


def classify_agent(user_agent: str | None) -> tuple[VisitDevice, VisitSystem] | None:
    """(device class, system family) for a browser description, or None for a recognized crawler.

    An iPad that asks for the desktop site sends a Mac description and so reads as a macOS
    desktop; the parser cannot tell, and the tallies are approximate by design."""
    agent = (user_agent or "")[:_MAX_AGENT].lower()
    if _BOT.search(agent):
        return None
    # iOS first: its description also says "like Mac OS X", and Android's says "Linux".
    if "iphone" in agent or "ipod" in agent:
        return VisitDevice.MOBILE, VisitSystem.IOS
    if "ipad" in agent:
        return VisitDevice.TABLET, VisitSystem.IOS
    if "android" in agent:
        # Android phones say "Mobile"; tablets leave it out.
        device = VisitDevice.MOBILE if "mobile" in agent else VisitDevice.TABLET
        return device, VisitSystem.ANDROID
    if "windows" in agent:
        return VisitDevice.DESKTOP, VisitSystem.WINDOWS
    if "macintosh" in agent or "mac os x" in agent:
        return VisitDevice.DESKTOP, VisitSystem.MACOS
    if "linux" in agent or "x11" in agent:
        return VisitDevice.DESKTOP, VisitSystem.LINUX
    return VisitDevice.OTHER, VisitSystem.OTHER


def visitor_country(headers: Mapping[str, str]) -> str:
    """The edge's country code, or `unknown`.

    Read only when TRUSTED_PROXY_HEADER says an edge sits in front of the app; otherwise any
    caller could write the header and pick the country they are counted under."""
    if not os.getenv("TRUSTED_PROXY_HEADER", "").strip():
        return UNKNOWN_COUNTRY
    value = headers.get(visitor_country_header(), "").strip()
    if not _COUNTRY.match(value) or value.upper() in _NOT_A_COUNTRY:
        return UNKNOWN_COUNTRY
    return value.upper()
