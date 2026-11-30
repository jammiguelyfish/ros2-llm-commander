"""Turn a ROS occupancy grid into a small PNG the browser can draw. Standard library only.

The image is grey + alpha: walls are opaque, free space is fully transparent and unknown space is
faint. The page tints it with its own theme colours, so one image works in light and dark mode.
"""
from __future__ import annotations

import struct
import zlib
from collections.abc import Sequence

OCCUPIED_FROM = 65  # occupancy (0-100) at or above this is drawn as a wall
FREE_UP_TO = 25     # at or below this is free space
UNKNOWN_ALPHA = 60


def cell_alpha(value: int) -> int:
    """Opacity for one occupancy value: -1 unknown, 0 free ... 100 occupied."""
    if value < 0:
        return UNKNOWN_ALPHA
    if value >= OCCUPIED_FROM:
        return 255
    if value <= FREE_UP_TO:
        return 0
    return round(255 * (value - FREE_UP_TO) / (OCCUPIED_FROM - FREE_UP_TO))


def occupancy_to_png(width: int, height: int, data: Sequence[int]) -> bytes:
    """Encode a row-major occupancy grid as a PNG.

    ROS stores row 0 at the map origin (the bottom); images start at the top, so rows are flipped.
    """
    if width <= 0 or height <= 0:
        raise ValueError("the map must be at least 1x1")
    if len(data) != width * height:
        raise ValueError(f"expected {width * height} cells, got {len(data)}")
    lut = bytes(cell_alpha(v) for v in range(-1, 101))  # index = value + 1
    raw = bytearray()
    for row in range(height - 1, -1, -1):
        raw.append(0)  # PNG filter type: none
        for value in data[row * width:(row + 1) * width]:
            alpha = lut[max(-1, min(100, value)) + 1]
            raw += b"\x00" + bytes((alpha,))  # grey 0 (black), tinted by the page
    return _png(width, height, bytes(raw))


def known_bounds(width: int, height: int, data: Sequence[int], margin: int = 3) -> list[int]:
    """``[left, top, width, height]`` in image pixels around every known cell, so the page can zoom
    to the part of the map that matters. The whole image if nothing is known yet."""
    rows = [r for r in range(height) if any(v >= 0 for v in data[r * width:(r + 1) * width])]
    if not rows:
        return [0, 0, width, height]
    cols = [c for c in range(width) if any(data[r * width + c] >= 0 for r in rows)]
    left, right = max(0, cols[0] - margin), min(width - 1, cols[-1] + margin)
    top = max(0, height - 1 - rows[-1] - margin)        # image rows are flipped
    bottom = min(height - 1, height - 1 - rows[0] + margin)
    return [left, top, right - left + 1, bottom - top + 1]


def _png(width: int, height: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 4, 0, 0, 0)  # 8-bit, grey + alpha
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
