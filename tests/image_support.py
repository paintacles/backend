"""Fake image host and fake storage for tests that run the resize sweep (registered as a pytest
plugin in conftest, so any test can ask for `source` and `stored`)."""

import httpx2
import pytest

from domains.catalog import image_service
from shared.storage import r2

HOST = "img.example.com"


class Source:
    """A fake image host: path -> (status, body, headers). Counts requests."""

    def __init__(self) -> None:
        self.files: dict[str, tuple[int, bytes, dict]] = {}
        self.hits = 0

    def put(self, name: str, body: bytes, status: int = 200, **headers) -> str:
        self.files[f"/{name}"] = (status, body, headers)
        return f"https://{HOST}/{name}"

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.hits += 1
        status, body, headers = self.files.get(request.url.path, (404, b"", {}))
        return httpx2.Response(status, content=body, headers=headers)


@pytest.fixture
def source(monkeypatch):
    fake = Source()
    real = httpx2.AsyncClient
    monkeypatch.setattr(
        image_service.httpx2,
        "AsyncClient",
        lambda **kw: real(transport=httpx2.MockTransport(fake.handler), **kw),
    )
    monkeypatch.setenv("IMAGE_HOST_ALLOWLIST", HOST)
    monkeypatch.setenv("R2_PUBLIC_BASE", "https://cdn.example.com")
    return fake


@pytest.fixture
def stored(monkeypatch):
    uploads: dict[str, tuple[int, str, str | None]] = {}

    async def fake_put(key, data, content_type, cache_control=None):
        uploads[key] = (len(data), content_type, cache_control)

    monkeypatch.setattr(r2, "aput_bytes", fake_put)
    return uploads
