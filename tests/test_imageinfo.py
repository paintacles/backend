"""Dimension parsing and the pixel policy, on hand-built headers."""

import pytest

from shared.storage import imageinfo
from shared.storage.errors import StorageError
from tests import imagefiles as img


def dims(data: bytes, content_type: str):
    return imageinfo.dimensions(imageinfo.memory_reader(data), len(data), content_type)


def test_png():
    assert dims(img.png(1234, 5678), "image/png") == (1234, 5678)


@pytest.mark.parametrize("segments", [0, 1, 40])
def test_jpeg_even_when_the_frame_header_follows_many_app_segments(segments):
    assert dims(img.jpeg(3000, 2000, app_segments=segments), "image/jpeg") == (3000, 2000)


@pytest.mark.parametrize("kind", ["VP8X", "VP8L", "VP8 "])
def test_webp_all_three_encodings(kind):
    assert dims(img.webp(4000, 3000, kind=kind), "image/webp") == (4000, 3000)


@pytest.mark.parametrize("little", [True, False])
@pytest.mark.parametrize("ifd_at_end", [True, False])
def test_tiff_both_byte_orders_and_directory_placement(little, ifd_at_end):
    data = img.tiff(2500, 1800, little=little, ifd_at_end=ifd_at_end)
    assert dims(data, "image/tiff") == (2500, 1800)


def test_ranged_reads_never_need_the_whole_file():
    data = img.tiff(2500, 1800, ifd_at_end=True)
    reads: list[tuple[int, int]] = []

    def read(offset: int, length: int) -> bytes:
        reads.append((offset, length))
        return data[offset : offset + length]

    assert imageinfo.dimensions(read, len(data), "image/tiff") == (2500, 1800)
    assert sum(length for _, length in reads) < 200  # header + directory, not 300 kB


def test_pdf_has_no_pixel_dimensions_and_skips_the_policy():
    assert dims(img.pdf(), "application/pdf") is None
    assert imageinfo.inspect(imageinfo.memory_reader(img.pdf()), 10, "application/pdf") is None


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (b"\x89PNG\r\n\x1a\n" + b"junk", "image/png"),  # truncated header
        (b"\xff\xd8\xff\xe0", "image/jpeg"),  # no frame header
        (b"\xff\xd8\xff\xda\x00\x02", "image/jpeg"),  # scan before any frame
        (b"RIFF\x00\x00\x00\x00WEBPXXXX" + b"\x00" * 20, "image/webp"),
        (b"II*\x00\xff\xff\xff\x7f", "image/tiff"),  # directory beyond the file
        (b"", "image/png"),
    ],
)
def test_unreadable_headers_are_none_not_a_crash(data, content_type):
    assert dims(data, content_type) is None


def test_jpeg_segment_walk_is_bounded():
    endless = b"\xff\xd8" + (b"\xff\xe1\x00\x02") * 5000
    assert dims(endless, "image/jpeg") is None


def inspect(data: bytes, content_type: str):
    return imageinfo.inspect(imageinfo.memory_reader(data), len(data), content_type)


def test_policy_accepts_printable_and_returns_the_size():
    assert inspect(img.png(2400, 3000), "image/png") == (2400, 3000)


def test_policy_rejects_a_thumbnail_naming_the_minimum():
    with pytest.raises(StorageError, match="too small to print.*1000px"):
        inspect(img.png(800, 5000), "image/png")


def test_policy_rejects_absurd_sizes():
    with pytest.raises(StorageError, match="too large"):
        inspect(img.png(40000, 2000), "image/png")


def test_policy_rejects_unreadable_images_and_zero_pixels():
    with pytest.raises(StorageError, match="could not read"):
        inspect(b"\x89PNG\r\n\x1a\n" + b"junk", "image/png")
    with pytest.raises(StorageError, match="no pixels"):
        inspect(img.png(0, 3000), "image/png")


def test_limits_are_configurable(monkeypatch):
    monkeypatch.setenv("ARTWORK_MIN_PIXELS", "100")
    assert inspect(img.png(300, 200), "image/png") == (300, 200)
    monkeypatch.setenv("ARTWORK_MAX_PIXELS", "250")
    with pytest.raises(StorageError, match="too large"):
        inspect(img.png(300, 200), "image/png")
    monkeypatch.setenv("ARTWORK_MIN_PIXELS", "not-a-number")
    monkeypatch.delenv("ARTWORK_MAX_PIXELS")
    assert imageinfo.min_pixels() == 1000  # a bad value falls back, never disables the check


def test_a_header_walk_costs_a_handful_of_reads_not_one_per_segment():
    data = img.jpeg(3000, 2000, app_segments=40)  # 40 segments before the frame header
    reads: list[tuple[int, int]] = []

    def read(offset: int, length: int) -> bytes:
        reads.append((offset, length))
        return data[offset : offset + length]

    assert inspect_with(read, data, "image/jpeg") == (3000, 2000)
    assert len(reads) <= 2, reads


def test_reads_past_the_window_fetch_the_next_one_and_stay_correct():
    # 70 x 1000-byte segments push the frame header past the first 64 KiB window.
    data = img.jpeg(3000, 2000, app_segments=70)
    reads: list[tuple[int, int]] = []

    def read(offset: int, length: int) -> bytes:
        reads.append((offset, length))
        return data[offset : offset + length]

    assert inspect_with(read, data, "image/jpeg") == (3000, 2000)
    assert 2 <= len(reads) <= 3


def inspect_with(read, data: bytes, content_type: str):
    return imageinfo.inspect(read, len(data), content_type)
