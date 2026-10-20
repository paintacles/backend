"""Pixel dimensions straight from file headers, no image library.

A print provider scales whatever it is given, so a thumbnail uploaded as
"artwork" prints as a blur and comes back as a refund. We read width and height
from the header (never decoding pixels, so a hostile file cannot cost us CPU
or memory) and enforce a minimum before anything is stored.

Parsers take a `read(offset, length) -> bytes` callable instead of a buffer, so
the same code reads an in-memory upload and a stored object through ranged GETs
(a TIFF's directory can sit at the very end of a large file).

PDFs are vector or page-sized, not raster: no pixel dimensions, no pixel check.
"""

import os
import struct
from collections.abc import Callable

from shared.storage.errors import StorageError

Reader = Callable[[int, int], bytes]

PDF = "application/pdf"
_SOF_MARKERS = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_MAX_JPEG_SEGMENTS = 512  # a sane file has a few dozen; bounds the header walk


def memory_reader(data: bytes) -> Reader:
    return lambda offset, length: data[offset : offset + length]


def buffered(read: Reader, size: int, window: int = 64 * 1024) -> Reader:
    """Serve small header reads from one fetched window.

    A header walk makes many tiny reads (a JPEG has one per segment). Against
    object storage each would be a request, so a hostile file made of hundreds of
    segments could cost hundreds of requests. One window covers a normal header;
    a read outside it fetches the next window, so total requests stay a handful.
    """
    cache = {"start": 0, "data": b""}

    def reader(offset: int, length: int) -> bytes:
        start, data = cache["start"], cache["data"]
        if offset >= start and offset + length <= start + len(data):
            return data[offset - start : offset - start + length]
        fetch = max(window, length)
        cache["start"] = offset
        cache["data"] = read(offset, min(fetch, max(size - offset, 0)) or length)
        return cache["data"][:length]

    return reader


def _png(read: Reader, size: int) -> tuple[int, int] | None:
    head = read(0, 24)
    if len(head) < 24 or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def _jpeg(read: Reader, size: int) -> tuple[int, int] | None:
    pos = 2  # past SOI
    for _ in range(_MAX_JPEG_SEGMENTS):
        head = read(pos, 4)
        if len(head) < 2 or head[0] != 0xFF:
            return None
        marker = head[1]
        if marker == 0xFF:  # fill byte before a marker
            pos += 1
            continue
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:  # standalone, no length
            pos += 2
            continue
        if marker in (0xD9, 0xDA):  # EOI / start of scan reached with no frame header
            return None
        if len(head) < 4:
            return None
        length = struct.unpack(">H", head[2:4])[0]
        if marker in _SOF_MARKERS:
            frame = read(pos + 4, 5)
            if len(frame) < 5:
                return None
            height, width = struct.unpack(">HH", frame[1:5])
            return width, height
        pos += 2 + length
    return None


def _webp(read: Reader, size: int) -> tuple[int, int] | None:
    head = read(0, 30)
    if len(head) < 21 or head[:4] != b"RIFF" or head[8:12] != b"WEBP":
        return None
    kind = head[12:16]
    # Each encoding needs a different amount of header; check what that one reads.
    if kind == b"VP8 " and len(head) >= 30:
        if head[23:26] != b"\x9d\x01\x2a":
            return None
        width, height = struct.unpack("<HH", head[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if kind == b"VP8L" and len(head) >= 25:
        if head[20] != 0x2F:
            return None
        bits = struct.unpack("<I", head[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8X" and len(head) >= 30:
        width = int.from_bytes(head[24:27], "little") + 1
        height = int.from_bytes(head[27:30], "little") + 1
        return width, height
    return None


def _tiff(read: Reader, size: int) -> tuple[int, int] | None:
    head = read(0, 8)
    if len(head) < 8 or head[:2] not in (b"II", b"MM"):
        return None
    end = "<" if head[:2] == b"II" else ">"
    if struct.unpack(end + "H", head[2:4])[0] != 42:
        return None
    ifd = struct.unpack(end + "I", head[4:8])[0]
    count_raw = read(ifd, 2)
    if len(count_raw) < 2:
        return None
    count = struct.unpack(end + "H", count_raw)[0]
    if not 0 < count <= 512:
        return None
    entries = read(ifd + 2, count * 12)
    if len(entries) < count * 12:
        return None
    found: dict[int, int] = {}
    for i in range(count):
        tag, kind = struct.unpack(end + "HH", entries[i * 12 : i * 12 + 4])
        if tag not in (256, 257):
            continue
        raw = entries[i * 12 + 8 : i * 12 + 12]
        if kind == 3:  # SHORT
            found[tag] = struct.unpack(end + "H", raw[:2])[0]
        elif kind == 4:  # LONG
            found[tag] = struct.unpack(end + "I", raw)[0]
    if 256 not in found or 257 not in found:
        return None
    return found[256], found[257]


_PARSERS: dict[str, Callable[[Reader, int], tuple[int, int] | None]] = {
    "image/png": _png,
    "image/jpeg": _jpeg,
    "image/webp": _webp,
    "image/tiff": _tiff,
}


def dimensions(read: Reader, size: int, content_type: str) -> tuple[int, int] | None:
    """(width, height) in pixels, or None if the type has none or the header is unreadable."""
    parser = _PARSERS.get(content_type)
    if parser is None:
        return None
    try:
        return parser(read, size)
    except struct.error, ValueError, IndexError:
        return None


def _limit(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def min_pixels() -> int:
    """Shortest side, in pixels, below which artwork is refused (ARTWORK_MIN_PIXELS)."""
    return _limit("ARTWORK_MIN_PIXELS", 1000)


def max_pixels() -> int:
    """Longest side above which artwork is refused (ARTWORK_MAX_PIXELS)."""
    return _limit("ARTWORK_MAX_PIXELS", 30000)


def inspect(read: Reader, size: int, content_type: str) -> tuple[int, int] | None:
    """Enforce the pixel policy. Returns (w, h), or None for a PDF.

    Raises StorageError when an image's size cannot be read or is outside the
    allowed range. Message text is safe to show the uploader.
    """
    if content_type == PDF:
        return None
    dims = dimensions(buffered(read, size), size, content_type)
    if dims is None:
        raise StorageError("could not read the image dimensions from the file header")
    width, height = dims
    if width < 1 or height < 1:
        raise StorageError("image has no pixels")
    low, high = min_pixels(), max_pixels()
    if min(width, height) < low:
        raise StorageError(
            f"image is too small to print: {width}x{height}px (shortest side must be at least {low}px)"
        )
    if max(width, height) > high:
        raise StorageError(
            f"image is too large: {width}x{height}px (longest side at most {high}px)"
        )
    return width, height
