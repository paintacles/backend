"""Turn one product image into web-sized copies.

Pure and synchronous (CPU bound: run it in a thread). The source is untrusted bytes, so it is
checked before it is decoded: a known type by its leading bytes, dimensions from the header and
a decoded-pixel ceiling, since a small file can expand to gigabytes. Output is WebP at each
requested width (never enlarged), orientation applied, colour mode normalised and all metadata
(EXIF, GPS) dropped.
"""

from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageOps

from shared import thumbhash
from shared.storage import imageinfo, r2

WEB_TYPES = ("image/png", "image/jpeg", "image/webp")
QUALITY = 82
PLACEHOLDER_SIDE = thumbhash.MAX_SIDE


class ImageRejected(Exception):
    """The bytes cannot become a rendition, and trying again will not change that."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Rendition:
    width: int
    height: int
    data: bytes


def sniff(data: bytes) -> str | None:
    head = data[: r2.SIGNATURE_PREFIX_BYTES]
    return next((t for t in WEB_TYPES if r2.matches_signature(head, t)), None)


def build_renditions(
    data: bytes, widths: tuple[int, ...], max_pixels: int
) -> tuple[tuple[int, int], list[Rendition]]:
    """((original_width, original_height), renditions smallest first)."""
    content_type = sniff(data)
    if content_type is None:
        raise ImageRejected("unsupported_type", "only PNG, JPEG and WebP images can be resized")
    header = imageinfo.dimensions(
        imageinfo.buffered(imageinfo.memory_reader(data), len(data)), len(data), content_type
    )
    if header is None or min(header) < 1:
        raise ImageRejected("unreadable", "could not read the image dimensions")
    if header[0] * header[1] > max_pixels:
        raise ImageRejected("too_many_pixels", f"{header[0]}x{header[1]} pixels is over the limit")

    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with Image.open(BytesIO(data)) as opened:
            opened.load()
            image = ImageOps.exif_transpose(opened)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ImageRejected("unreadable", "the image could not be decoded") from exc
    has_alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    image = image.convert("RGBA" if has_alpha else "RGB")

    original_width, original_height = image.size
    sizes = sorted({w for w in widths if w < original_width} | {min(original_width, max(widths))})
    out: list[Rendition] = []
    for width in sizes:
        height = max(1, round(original_height * width / original_width))
        resized = (
            image.copy()
            if width == original_width
            else image.resize((width, height), Image.Resampling.LANCZOS, reducing_gap=2.0)
        )
        buffer = BytesIO()
        resized.save(buffer, "WEBP", quality=QUALITY, method=4)
        out.append(Rendition(width=resized.width, height=resized.height, data=buffer.getvalue()))
    return (original_width, original_height), out


def placeholder_hash(data: bytes) -> str:
    """The ThumbHash (base64) of an already-built rendition, from a copy shrunk to fit 100x100.

    Pure and synchronous like build_renditions. `data` is our own WebP output, so it is not
    re-validated; a failure here is a bug or a full disk, not a bad upload.
    """
    with Image.open(BytesIO(data)) as opened:
        small = opened.convert("RGBA")
    small.thumbnail((PLACEHOLDER_SIDE, PLACEHOLDER_SIDE), Image.Resampling.LANCZOS)
    return thumbhash.to_base64(thumbhash.encode(small.tobytes(), small.width, small.height))
