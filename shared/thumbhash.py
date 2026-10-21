"""ThumbHash encoder: a ~25 byte blurred preview of an image.

A port of `rgbaToThumbHash` from https://github.com/evanw/thumbhash (MIT, Evan Wallace),
kept line for line so the output matches the reference byte for byte. Only the encoder lives
here; the storefront decodes with the `thumbhash` npm package. Pure and synchronous
(CPU bound: run it in a thread). Input must be at most 100x100 pixels. The original is
published under the MIT licence; keep that attribution if this file is copied.
"""

import base64
import math

MAX_SIDE = 100


def _round(value: float) -> int:
    """JavaScript's Math.round (halves go up), not Python's banker's rounding."""
    return math.floor(value + 0.5)


def _encode_channel(
    channel: list[float], w: int, h: int, nx: int, ny: int
) -> tuple[float, list[float], float]:
    dc = 0.0
    ac: list[float] = []
    scale = 0.0
    for cy in range(ny):
        cx = 0
        while cx * ny < nx * (ny - cy):
            fx = [math.cos(math.pi / w * cx * (x + 0.5)) for x in range(w)]
            f = 0.0
            for y in range(h):
                fy = math.cos(math.pi / h * cy * (y + 0.5))
                row = y * w
                for x in range(w):
                    f += channel[row + x] * fx[x] * fy
            f /= w * h
            if cx or cy:
                ac.append(f)
                scale = max(scale, abs(f))
            else:
                dc = f
            cx += 1
    if scale:
        ac = [0.5 + 0.5 / scale * value for value in ac]
    return dc, ac, scale


def encode(rgba: bytes, width: int, height: int) -> bytes:
    """The ThumbHash of `width` x `height` RGBA pixels (row by row, not premultiplied)."""
    if width < 1 or height < 1 or width > MAX_SIDE or height > MAX_SIDE:
        raise ValueError(f"{width}x{height} doesn't fit in {MAX_SIDE}x{MAX_SIDE}")
    count = width * height
    if len(rgba) != count * 4:
        raise ValueError("rgba must hold width * height * 4 bytes")

    avg_r = avg_g = avg_b = avg_a = 0.0
    for i in range(count):
        j = i * 4
        alpha = rgba[j + 3] / 255
        avg_r += alpha / 255 * rgba[j]
        avg_g += alpha / 255 * rgba[j + 1]
        avg_b += alpha / 255 * rgba[j + 2]
        avg_a += alpha
    if avg_a:
        avg_r /= avg_a
        avg_g /= avg_a
        avg_b /= avg_a

    has_alpha = avg_a < count
    l_limit = 5 if has_alpha else 7
    longest = max(width, height)
    lx = max(1, _round(l_limit * width / longest))
    ly = max(1, _round(l_limit * height / longest))
    lum: list[float] = []
    p: list[float] = []
    q: list[float] = []
    a: list[float] = []
    for i in range(count):
        j = i * 4
        alpha = rgba[j + 3] / 255
        r = avg_r * (1 - alpha) + alpha / 255 * rgba[j]
        g = avg_g * (1 - alpha) + alpha / 255 * rgba[j + 1]
        b = avg_b * (1 - alpha) + alpha / 255 * rgba[j + 2]
        lum.append((r + g + b) / 3)
        p.append((r + g) / 2 - b)
        q.append(r - g)
        a.append(alpha)

    l_dc, l_ac, l_scale = _encode_channel(lum, width, height, max(3, lx), max(3, ly))
    p_dc, p_ac, p_scale = _encode_channel(p, width, height, 3, 3)
    q_dc, q_ac, q_scale = _encode_channel(q, width, height, 3, 3)
    a_dc, a_ac, a_scale = _encode_channel(a, width, height, 5, 5) if has_alpha else (0.0, [], 0.0)

    is_landscape = width > height
    header24 = (
        _round(63 * l_dc)
        | (_round(31.5 + 31.5 * p_dc) << 6)
        | (_round(31.5 + 31.5 * q_dc) << 12)
        | (_round(31 * l_scale) << 18)
        | (int(has_alpha) << 23)
    )
    header16 = (
        (ly if is_landscape else lx)
        | (_round(63 * p_scale) << 3)
        | (_round(63 * q_scale) << 9)
        | (int(is_landscape) << 15)
    )
    out = bytearray(
        [header24 & 255, (header24 >> 8) & 255, header24 >> 16, header16 & 255, header16 >> 8]
    )
    if has_alpha:
        out.append(_round(15 * a_dc) | (_round(15 * a_scale) << 4))
    ac_start = len(out)
    factors = [
        value for group in (l_ac, p_ac, q_ac, *([a_ac] if has_alpha else [])) for value in group
    ]
    out.extend(bytes((len(factors) + 1) // 2))
    for index, f in enumerate(factors):
        out[ac_start + (index >> 1)] |= _round(15 * f) << ((index & 1) << 2)
    return bytes(out)


def to_base64(raw: bytes) -> str:
    """The text form stored and served: standard base64, which `atob` decodes in the browser."""
    return base64.b64encode(raw).decode("ascii")
