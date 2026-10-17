"""A short, human label for a browser or app ("Chrome on Windows") from its User-Agent.

Only the label is stored, never the raw header: it is enough for a customer to recognise their
own devices in a sign-in list, and far less identifying than the full string.
"""

_BROWSERS = (
    ("Edg/", "Edge"),
    ("EdgA/", "Edge"),
    ("OPR/", "Opera"),
    ("SamsungBrowser/", "Samsung Internet"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("CriOS/", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)
_SYSTEMS = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("Windows", "Windows"),
    ("CrOS", "ChromeOS"),
    ("Macintosh", "macOS"),
    ("Mac OS X", "macOS"),
    ("Linux", "Linux"),
)


def device_label(user_agent: str | None) -> str:
    agent = (user_agent or "")[:512]
    browser = next((name for needle, name in _BROWSERS if needle in agent), None)
    system = next((name for needle, name in _SYSTEMS if needle in agent), None)
    if browser and system:
        return f"{browser} on {system}"
    return browser or system or "Unknown device"
