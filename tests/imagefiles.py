"""Build minimal but structurally valid image files with a chosen pixel size.

Only headers are real (no pixel data): the parsers under test read dimensions
from headers, and we never decode pixels. Sizes default to something printable.
"""

import struct
import zlib

BIG = (2400, 3000)  # comfortably above the default minimum


def png(width: int = BIG[0], height: int = BIG[1], tag: bytes = b"") -> bytes:
    """`tag` is appended after IEND so distinct files can share dimensions."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = b"IHDR" + ihdr
    iend = b"IEND"
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", len(ihdr))
        + chunk
        + struct.pack(">I", zlib.crc32(chunk))
        + struct.pack(">I", 0)
        + iend
        + struct.pack(">I", zlib.crc32(iend))
        + tag
    )


def jpeg(
    width: int = BIG[0], height: int = BIG[1], app_segments: int = 0, tag: bytes = b""
) -> bytes:
    out = b"\xff\xd8"
    for _ in range(app_segments):  # EXIF/ICC-like segments before the frame header
        body = b"x" * 1000
        out += b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body
    sof = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    out += b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof
    out += b"\xff\xda\x00\x02" + tag + b"\xff\xd9"
    return out


def webp(width: int = BIG[0], height: int = BIG[1], kind: str = "VP8X", tag: bytes = b"") -> bytes:
    if kind == "VP8X":
        data = (
            b"\x00\x00\x00\x00"
            + (width - 1).to_bytes(3, "little")
            + (height - 1).to_bytes(3, "little")
        )
        chunk = b"VP8X" + struct.pack("<I", len(data)) + data
    elif kind == "VP8L":
        bits = (width - 1) | ((height - 1) << 14)
        data = b"\x2f" + struct.pack("<I", bits) + b"\x00"
        chunk = b"VP8L" + struct.pack("<I", len(data)) + data
    else:  # lossy "VP8 "
        data = b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", width, height)
        chunk = b"VP8 " + struct.pack("<I", len(data)) + data
    body = b"WEBP" + chunk + tag
    return b"RIFF" + struct.pack("<I", len(body)) + body


def tiff(
    width: int = BIG[0],
    height: int = BIG[1],
    little: bool = True,
    ifd_at_end: bool = True,
    tag: bytes = b"",
) -> bytes:
    """`ifd_at_end` puts the directory after a block of 'pixel data', as streaming writers do."""
    end = "<" if little else ">"
    pixels = b"\x00" * (300_000 if ifd_at_end else 0) + tag
    ifd_offset = 8 + len(pixels)
    entries = [
        struct.pack(end + "HHII", 256, 4, 1, width),
        struct.pack(end + "HHII", 257, 3, 1, height << 16 if not little else height),
    ]
    header = (b"II*\x00" if little else b"MM\x00*") + struct.pack(end + "I", ifd_offset)
    ifd = struct.pack(end + "H", len(entries)) + b"".join(entries) + struct.pack(end + "I", 0)
    return header + pixels + ifd


def pdf(tag: bytes = b"") -> bytes:
    return b"%PDF-1.7\n1 0 obj<<>>endobj\n%%EOF\n" + tag


GOOD = {
    "image/png": png(),
    "image/jpeg": jpeg(),
    "image/webp": webp(),
    "image/tiff": tiff(),
    "application/pdf": pdf(),
}
