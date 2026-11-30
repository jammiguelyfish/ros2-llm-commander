import struct
import zlib

import pytest

from llm_commander_web.mapimage import UNKNOWN_ALPHA, cell_alpha, known_bounds, occupancy_to_png


def decode(png: bytes):
    """Minimal PNG reader for what occupancy_to_png writes: (width, height, rows of alpha values)."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pos, chunks = 8, {}
    while pos < len(png):
        (length,) = struct.unpack(">I", png[pos:pos + 4])
        kind, body = png[pos + 4:pos + 8], png[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", png[pos + 8 + length:pos + 12 + length])
        assert crc == zlib.crc32(kind + body), kind
        chunks[kind] = body
        pos += 12 + length
    width, height, depth, colour, *_ = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
    assert (depth, colour) == (8, 4)  # 8-bit grey + alpha
    raw = zlib.decompress(chunks[b"IDAT"])
    stride = 1 + width * 2
    rows = []
    for r in range(height):
        line = raw[r * stride:(r + 1) * stride]
        assert line[0] == 0  # no filter
        rows.append(list(line[2::2]))  # alpha bytes
    assert b"IEND" in chunks
    return width, height, rows


class TestCellAlpha:
    def test_walls_free_and_unknown(self):
        assert cell_alpha(100) == 255
        assert cell_alpha(65) == 255
        assert cell_alpha(0) == 0
        assert cell_alpha(25) == 0
        assert cell_alpha(-1) == UNKNOWN_ALPHA

    def test_in_between_values_fade(self):
        assert 0 < cell_alpha(45) < 255
        assert cell_alpha(30) < cell_alpha(60)


class TestOccupancyToPng:
    def test_round_trip_and_rows_are_flipped(self):
        # 3x2 map. ROS row 0 (bottom): wall, free, unknown. Row 1 (top): free, free, wall.
        data = [100, 0, -1,
                0, 0, 100]
        width, height, rows = decode(occupancy_to_png(3, 2, data))
        assert (width, height) == (3, 2)
        assert rows[0] == [0, 0, 255]               # image top = ROS row 1
        assert rows[1] == [255, 0, UNKNOWN_ALPHA]   # image bottom = ROS row 0

    def test_out_of_range_values_are_clamped(self):
        _, _, rows = decode(occupancy_to_png(2, 1, [127, -5]))
        assert rows[0] == [255, UNKNOWN_ALPHA]

    def test_rejects_a_size_mismatch(self):
        with pytest.raises(ValueError, match="expected 4 cells"):
            occupancy_to_png(2, 2, [0, 0, 0])

    def test_rejects_an_empty_map(self):
        with pytest.raises(ValueError):
            occupancy_to_png(0, 3, [])


class TestKnownBounds:
    def test_box_around_known_cells_in_image_coordinates(self):
        w, h = 10, 8
        data = [-1] * (w * h)
        for r, c in [(2, 3), (4, 6)]:  # ROS rows 2..4, cols 3..6
            data[r * w + c] = 0
        left, top, width, height = known_bounds(w, h, data, margin=0)
        assert (left, width) == (3, 4)
        # image rows: ROS row 4 -> image row 3, ROS row 2 -> image row 5
        assert (top, height) == (3, 3)

    def test_margin_is_clipped_to_the_map(self):
        data = [0] * 4
        assert known_bounds(2, 2, data, margin=5) == [0, 0, 2, 2]

    def test_nothing_known_means_the_whole_map(self):
        assert known_bounds(3, 2, [-1] * 6) == [0, 0, 3, 2]
