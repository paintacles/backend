"""IndexNow protocol integration (instant URL submission for search engines).

IndexNow (supported by Bing, Yandex, Naver, Seznam) allows site owners to notify search engines
instantly when product URLs are published, updated, or removed. A single submission to any IndexNow
endpoint propagates across all participating search engines.
"""

import logging
from collections import defaultdict
from urllib.parse import urlsplit

import httpx2

from core.config import indexnow_key

log = logging.getLogger("paintacles.indexnow")

INDEXNOW_ENDPOINT = "https://api.indexnow.org/indexnow"
MAX_URLS_PER_REQUEST = 10000
_TIMEOUT = httpx2.Timeout(15.0, connect=5.0)


class IndexNowError(Exception):
    """Raised when IndexNow API rejects or fails a URL submission."""


async def submit_urls(
    urls: list[str],
    *,
    key: str | None = None,
    key_location: str | None = None,
    client: httpx2.AsyncClient | None = None,
) -> int:
    """Submit URLs to IndexNow for search engine discovery and index updates.

    :param urls: List of absolute URLs to submit.
    :param key: Optional override for the IndexNow API key; defaults to core.config.indexnow_key().
    :param key_location: Optional explicit location of the key file (e.g. https://domain/key.txt).
    :param client: Optional httpx2.AsyncClient to reuse or mock (for testing).
    :return: Count of URLs successfully submitted (0 if empty or unconfigured).
    """
    if not urls:
        return 0

    api_key = (key if key is not None else indexnow_key()).strip()
    if not api_key:
        log.info("IndexNow key not configured; skipping URL submission")
        return 0

    # Clean, validate, and deduplicate URLs
    clean_urls: set[str] = set()
    by_host: dict[str, list[str]] = defaultdict(list)
    for raw in urls:
        if not raw or not isinstance(raw, str):
            continue
        url = raw.strip()
        if not url.startswith(("http://", "https://")):
            continue
        if url in clean_urls:
            continue
        clean_urls.add(url)
        parsed = urlsplit(url)
        host = (parsed.netloc or "").split(":")[0]  # strip port if any
        if host:
            by_host[host].append(url)

    if not clean_urls:
        return 0

    total_submitted = 0

    async def _send_batch(http: httpx2.AsyncClient, host: str, chunk: list[str]) -> None:
        location = key_location or f"https://{host}/{api_key}.txt"
        payload = {
            "host": host,
            "key": api_key,
            "keyLocation": location,
            "urlList": chunk,
        }
        try:
            resp = await http.post(
                INDEXNOW_ENDPOINT,
                json=payload,
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
        except httpx2.HTTPError as exc:
            raise IndexNowError(f"IndexNow connection failed: {exc}") from exc

        if resp.status_code in (200, 202):
            log.info("Submitted %d URL(s) for host %s to IndexNow", len(chunk), host)
            return
        if resp.status_code == 429:
            raise IndexNowError(f"IndexNow rate limited (429): {resp.text}")
        if resp.status_code in (400, 403, 422):
            raise IndexNowError(f"IndexNow rejected submission ({resp.status_code}): {resp.text}")
        raise IndexNowError(f"IndexNow server error ({resp.status_code}): {resp.text}")

    if client is not None:
        for host, host_urls in by_host.items():
            for i in range(0, len(host_urls), MAX_URLS_PER_REQUEST):
                chunk = host_urls[i : i + MAX_URLS_PER_REQUEST]
                await _send_batch(client, host, chunk)
                total_submitted += len(chunk)
    else:
        async with httpx2.AsyncClient(timeout=_TIMEOUT) as http:
            for host, host_urls in by_host.items():
                for i in range(0, len(host_urls), MAX_URLS_PER_REQUEST):
                    chunk = host_urls[i : i + MAX_URLS_PER_REQUEST]
                    await _send_batch(http, host, chunk)
                    total_submitted += len(chunk)

    return total_submitted
