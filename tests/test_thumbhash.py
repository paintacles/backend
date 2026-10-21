"""The ThumbHash encoder against the reference implementation (npm `thumbhash` 0.1.1), and the
placeholder made from a rendition."""

import base64
from io import BytesIO

import pytest
from PIL import Image

from shared import images, thumbhash

# (width, height, seed, with_alpha, hash from the reference `rgbaToThumbHash`). The pixels are
# noise from the generator below: smooth test images have exactly-zero coefficients that land on
# a rounding midpoint, where one last-bit difference in `cos` flips a nibble (visually nothing).
REFERENCE = {
    "landscape": (40, 25, 1, False, "df07020c82778fca73a6a8757974706ff98997"),
    "portrait": (18, 30, 2, False, "2008020c0475695c857b654604a50695865039"),
    "square": (8, 8, 3, False, "e0e7051706a5f35395aac79c9b82954476a0ad794f507204"),
    "alpha": (20, 20, 4, True, "1fe8810d04091273c7c285b50bd7057750789dbf86c8a5a896"),
    "largest": (100, 100, 5, False, "dff701070087985698677975960a764a88989ae0fc59700c"),
    "wide": (100, 7, 6, False, "e0070209821f2eb955a5a646fac56b05df"),
}


def _noise(width: int, height: int, seed: int, with_alpha: bool) -> bytes:
    state = seed

    def byte() -> int:
        nonlocal state
        state = (state * 1103515245 + 12345) % 2147483648
        return (state >> 16) & 255

    out = bytearray()
    for _ in range(width * height):
        out += bytes((byte(), byte(), byte()))
        out.append((0 if byte() < 100 else 255) if with_alpha else 255)
    return bytes(out)


@pytest.mark.parametrize("name", REFERENCE)
def test_the_encoder_matches_the_reference_byte_for_byte(name):
    width, height, seed, with_alpha, expected = REFERENCE[name]
    assert (
        thumbhash.encode(_noise(width, height, seed, with_alpha), width, height).hex() == expected
    )


def test_a_flat_colour_and_a_single_pixel_encode():
    assert (
        thumbhash.encode(bytes((200, 120, 40, 255)) * 16, 4, 4).hex()
        == "9e9b02070058533f8887887478287857888f9380081e8b00"
    )
    assert (
        thumbhash.encode(bytes((10, 20, 30, 255)), 1, 1).hex()
        == "85e709270408f708888788708f7088f80888707ff8f7870f"
    )


def test_the_encoder_refuses_sizes_it_cannot_hash():
    for width, height in ((101, 10), (10, 101), (0, 5), (5, 0)):
        with pytest.raises(ValueError):
            thumbhash.encode(b"", width, height)
    with pytest.raises(ValueError):
        thumbhash.encode(b"\x00" * 7, 2, 1)  # not width * height * 4 bytes


def test_the_text_form_is_plain_base64():
    raw = thumbhash.encode(_noise(8, 8, 3, False), 8, 8)
    assert base64.b64decode(thumbhash.to_base64(raw)) == raw


def _webp(width: int, height: int, mode: str = "RGB") -> bytes:
    buffer = BytesIO()
    Image.effect_noise((width, height), 60).convert(mode).save(buffer, "WEBP")
    return buffer.getvalue()


@pytest.mark.parametrize("size", [(1, 1), (100, 100), (320, 213), (213, 320), (4500, 3000)])
def test_a_placeholder_can_be_made_from_any_rendition_size(size):
    text = images.placeholder_hash(_webp(*size))
    raw = base64.b64decode(text)
    assert 5 < len(raw) <= 40 and len(text) <= 64  # fits the column
    header16 = raw[3] | (raw[4] << 8)
    assert bool(header16 >> 15) == (size[0] > size[1])  # the aspect ratio travels with it


def test_a_grey_or_palette_source_still_hashes():
    assert images.placeholder_hash(_webp(64, 48, "L"))
    assert images.placeholder_hash(_webp(64, 48, "RGBA"))
