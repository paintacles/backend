"""Downloads of URLs that came from outside: one fetcher, one set of rules.

The resize sweep, the Printify mockup mirror and the Printify design-file sync all go through
shared.safe_fetch: https, an allowlisted host, no redirects, a byte ceiling that holds even when
the source lies about its size, and a malformed header that cannot take a sweep down.
"""

import json

import httpx2
import pytest

from domains.catalog import image_service, printify_sync
from domains.catalog.models import Product
from shared import safe_fetch
from shared.storage import r2
from tests import imagefiles
from tests.test_image_renditions import _bare_image, _bare_product, _jpeg
from tests.test_product_artwork import RAW

# conftest swaps printify_sync._fetch_artwork for every test; keep the real one to exercise it.
REAL_FETCH_ARTWORK = printify_sync._fetch_artwork

HOST = "img.example.com"
URL = f"https://{HOST}/a.png"


class Net:
    """A fake network: path -> (status, body, headers). Records every request that is made."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, bytes, dict]] = {}
        self.requests: list[httpx2.Request] = []
        self.error: Exception | None = None

    def put(self, path: str, body: bytes = b"", status: int = 200, **headers) -> str:
        self.routes[path] = (status, body, headers)
        return f"https://{HOST}{path}"

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.error:
            raise self.error
        status, body, headers = self.routes.get(request.url.path, (404, b"", {}))
        return httpx2.Response(status, content=body, headers=headers)


@pytest.fixture
def net(monkeypatch):
    fake = Net()
    real = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2, "AsyncClient", lambda **kw: real(transport=httpx2.MockTransport(fake.handler), **kw)
    )
    monkeypatch.setenv("IMAGE_HOST_ALLOWLIST", HOST)
    monkeypatch.setenv("R2_PUBLIC_BASE", "https://cdn.example.com")
    return fake


async def fetch(url: str, max_bytes: int = 1000):
    return await safe_fetch.fetch(url, allowed_hosts={HOST}, max_bytes=max_bytes)


# -- the fetcher --------------------------------------------------------------------------------


async def test_an_allowed_file_comes_back_with_its_content_type(net):
    url = net.put("/a.png", b"hello", **{"content-type": "image/png; charset=binary"})
    assert await fetch(url) == (b"hello", "image/png")


@pytest.mark.parametrize(
    "url",
    [
        "http://img.example.com/a.png",  # not https
        "https://evil.example.com/a.png",  # not on the list
        "https://user:pw@img.example.com/a.png",  # credentials in the URL
        "https://img.example.com.evil.example/a.png",  # look-alike host
        "https://169.254.169.254/latest/meta-data",  # an address, not a name on the list
        "https://[::1]/",
        "file:///etc/passwd",
        "not a url",
        "",
    ],
)
async def test_a_url_off_the_allowlist_is_refused_without_any_request(net, url):
    with pytest.raises(safe_fetch.FetchRejected) as exc:
        await fetch(url)
    assert exc.value.code == "host_not_allowed" and net.requests == []


async def test_a_redirect_is_not_followed(net):
    net.put("/a.png", status=302, location="https://169.254.169.254/")
    with pytest.raises(safe_fetch.FetchRejected) as exc:
        await fetch(URL)
    assert exc.value.code == "source_unavailable" and len(net.requests) == 1


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_a_busy_or_failing_source_is_transient(net, status):
    net.put("/a.png", status=status)
    with pytest.raises(safe_fetch.FetchTransient):
        await fetch(URL)


async def test_a_dead_network_is_transient(net):
    net.error = httpx2.ConnectError("no route")
    with pytest.raises(safe_fetch.FetchTransient):
        await fetch(URL)


async def test_a_missing_file_is_a_permanent_refusal(net):
    with pytest.raises(safe_fetch.FetchRejected) as exc:
        await fetch(URL)
    assert exc.value.code == "source_unavailable"


async def test_a_declared_size_over_the_ceiling_is_refused(net):
    net.put("/a.png", b"x", **{"content-length": "5000"})
    with pytest.raises(safe_fetch.FetchRejected) as exc:
        await fetch(URL, max_bytes=1000)
    assert exc.value.code == "too_large"


async def test_a_body_over_the_ceiling_is_refused_even_when_the_header_lies(net):
    net.put("/a.png", b"x" * 5000, **{"content-length": "10"})
    with pytest.raises(safe_fetch.FetchRejected) as exc:
        await fetch(URL, max_bytes=1000)
    assert exc.value.code == "too_large"


async def test_a_body_at_the_ceiling_passes(net):
    net.put("/a.png", b"x" * 1000)
    assert len((await fetch(URL, max_bytes=1000))[0]) == 1000


@pytest.mark.parametrize("header", ["abc", "", "1e3", "-"])
async def test_a_malformed_content_length_is_ignored_and_the_stream_still_counts(net, header):
    net.put("/a.png", b"ok", **{"content-length": header})
    assert (await fetch(URL))[0] == b"ok"
    net.put("/b.png", b"x" * 5000, **{"content-length": header})
    with pytest.raises(safe_fetch.FetchRejected) as exc:
        await fetch(f"https://{HOST}/b.png", max_bytes=1000)
    assert exc.value.code == "too_large"


# -- the resize sweep ---------------------------------------------------------------------------


async def test_one_malformed_header_does_not_stall_the_rest_of_the_queue(db, net, monkeypatch):
    uploads = {}

    async def fake_put(key, data, content_type, cache_control=None):
        uploads[key] = len(data)

    monkeypatch.setattr(r2, "aput_bytes", fake_put)
    pid = await _bare_product(db)
    poison = await _bare_image(db, pid, net.put("/poison.jpg", b"x", **{"content-length": "abc"}))
    fine = await _bare_image(db, pid, net.put("/fine.jpg", _jpeg(900, 600)))
    report = await image_service.process_pending(db)  # no exception escapes the sweep
    assert fine.rendition_status == "ready" and report["processed"] == 2
    assert poison.rendition_status == "failed" and poison.rendition_error == "unsupported_type"
    assert poison.rendition_attempts == image_service.MAX_ATTEMPTS  # settled, never retried
    assert (await image_service.process_pending(db))["processed"] == 0


# -- the Printify mockup mirror -----------------------------------------------------------------


@pytest.fixture
def stored(monkeypatch):
    uploads: dict[str, tuple[bytes, str]] = {}

    async def fake_put(key, data, content_type, cache_control=None):
        uploads[key] = (data, content_type)

    monkeypatch.setattr(r2, "aput_bytes", fake_put)
    return uploads


async def test_a_mockup_on_an_allowed_host_is_copied_to_our_storage(net, stored):
    url = net.put("/m.png", imagefiles.png(), **{"content-type": "image/png"})
    mirrored = await printify_sync._mirror_image(url)
    assert mirrored.startswith("https://cdn.example.com/printify/") and len(stored) == 1


@pytest.mark.parametrize(
    "url",
    ["https://evil.example.com/m.png", "http://img.example.com/m.png", "https://169.254.169.254/"],
)
async def test_a_mockup_from_anywhere_else_is_never_requested(net, stored, url):
    with pytest.raises(safe_fetch.FetchRejected):
        await printify_sync._mirror_image(url)
    assert net.requests == [] and stored == {}


async def test_a_redirecting_or_oversized_mockup_is_not_copied(net, stored, monkeypatch):
    redirect = net.put("/r.png", status=302, location="https://169.254.169.254/")
    with pytest.raises(safe_fetch.FetchRejected):
        await printify_sync._mirror_image(redirect)
    monkeypatch.setenv("IMAGE_MAX_SOURCE_BYTES", str(1024 * 1024))
    big = net.put("/big.png", b"\x89PNG\r\n\x1a\n" + b"0" * 2_000_000)
    with pytest.raises(safe_fetch.FetchRejected) as exc:
        await printify_sync._mirror_image(big)
    assert exc.value.code == "too_large" and stored == {}


async def test_an_unmirrorable_mockup_keeps_its_source_url_on_import(db, net, stored):
    raw = json.loads(RAW.read_text())
    product, _ = await printify_sync.import_printify_product(db, raw, None, mirror_images=True)
    assert product.images and all(i.url.startswith("https://") for i in product.images)
    assert not any(i.url.startswith("https://cdn.example.com/printify/") for i in product.images)
    assert net.requests == []  # the Printify hosts are not on this test's allowlist


# -- the Printify design files ------------------------------------------------------------------


async def test_design_files_have_their_own_allowlist_defaulting_to_printifys_bucket(monkeypatch):
    from domains.catalog.schemas import DEFAULT_ARTWORK_HOSTS, _allowed_artwork_hosts

    monkeypatch.delenv("ARTWORK_HOST_ALLOWLIST", raising=False)
    assert _allowed_artwork_hosts() == set(DEFAULT_ARTWORK_HOSTS)
    assert "pfy-prod-image-storage.s3.us-east-2.amazonaws.com" in _allowed_artwork_hosts()
    monkeypatch.setenv("ARTWORK_HOST_ALLOWLIST", " A.example.com , b.example.com ")
    assert _allowed_artwork_hosts() == {"a.example.com", "b.example.com"}
    monkeypatch.setenv("ARTWORK_HOST_ALLOWLIST", "")
    assert _allowed_artwork_hosts() == set()  # set but empty: nothing is allowed


async def test_the_printify_sample_payloads_hosts_are_each_allowed_by_their_own_list(monkeypatch):
    """The sample payload's design files and mockups live on different hosts; each list must
    admit exactly its own, or the sync would silently fetch nothing."""
    from urllib.parse import urlsplit

    from domains.catalog.schemas import _allowed_artwork_hosts, _allowed_image_hosts

    raw = json.loads(RAW.read_text())
    monkeypatch.delenv("ARTWORK_HOST_ALLOWLIST", raising=False)
    monkeypatch.setenv("IMAGE_HOST_ALLOWLIST", "images-api.printify.com")
    art = printify_sync.print_artwork(raw)
    assert art and {urlsplit(a["src"]).hostname for a in art} <= _allowed_artwork_hosts()
    assert {urlsplit(i["src"]).hostname for i in raw["images"]} <= _allowed_image_hosts()
    assert not {urlsplit(a["src"]).hostname for a in art} & _allowed_image_hosts()


async def test_a_design_file_url_off_the_allowlist_is_never_requested(net):
    with pytest.raises(safe_fetch.FetchRejected):
        await REAL_FETCH_ARTWORK("https://evil.example.com/d.png", "image/png")
    assert net.requests == []


async def test_a_design_file_falls_back_to_its_declared_type(net, monkeypatch):
    monkeypatch.setenv("ARTWORK_HOST_ALLOWLIST", HOST)
    url = net.put("/d.png", imagefiles.png(), **{"content-type": "application/octet-stream"})
    data, content_type = await REAL_FETCH_ARTWORK(url, "image/png")
    assert data and content_type == "image/png"


async def test_a_refused_design_file_is_counted_as_failed_not_raised(db, monkeypatch):
    raw = json.loads(RAW.read_text())

    async def refuse(url, declared_type):
        raise safe_fetch.FetchRejected("host_not_allowed", "no")

    monkeypatch.setattr(printify_sync, "_fetch_artwork", refuse)
    product, report = await printify_sync.import_printify_product(db, raw, None, fetch_artwork=True)
    assert isinstance(product, Product)
    assert report["artwork_fetched"] == 0 and sorted(report["artwork_failed"]) == ["back", "front"]
