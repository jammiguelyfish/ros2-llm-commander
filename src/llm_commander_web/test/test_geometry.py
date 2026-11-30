import math

import pytest

from llm_commander_web.geometry import downsample, moved, yaw_from_quaternion


class TestYaw:
    @pytest.mark.parametrize("angle", [0.0, 0.5, math.pi / 2, -2.0, math.pi - 0.01])
    def test_round_trip_from_a_rotation_about_z(self, angle):
        q = (0.0, 0.0, math.sin(angle / 2), math.cos(angle / 2))
        assert yaw_from_quaternion(*q) == pytest.approx(angle)


class TestDownsample:
    def test_short_paths_are_kept_and_rounded(self):
        assert downsample([(0.12345, 1.0), (2, 3)]) == [[0.123, 1.0], [2.0, 3.0]]

    def test_long_paths_keep_the_ends_and_the_limit(self):
        points = [(i, 0) for i in range(1000)]
        out = downsample(points, limit=50)
        assert len(out) == 50
        assert out[0] == [0.0, 0.0] and out[-1] == [999.0, 0.0]
        xs = [p[0] for p in out]
        assert xs == sorted(xs)

    def test_empty(self):
        assert downsample([]) == []

    def test_limit_must_allow_both_ends(self):
        with pytest.raises(ValueError):
            downsample([(0, 0)], limit=1)


class TestMoved:
    def test_first_pose_always_counts(self):
        assert moved(None, 0, 0, 0)

    def test_tiny_changes_do_not(self):
        old = {"x": 1.0, "y": 1.0, "yaw": 0.0}
        assert not moved(old, 1.001, 1.0, 0.001)

    def test_distance_or_turn_does(self):
        old = {"x": 1.0, "y": 1.0, "yaw": 0.0}
        assert moved(old, 1.02, 1.0, 0.0)
        assert moved(old, 1.0, 1.0, math.radians(2))

    def test_turn_wraps_around(self):
        old = {"x": 0.0, "y": 0.0, "yaw": math.pi - 0.001}
        assert not moved(old, 0.0, 0.0, -math.pi + 0.001)
