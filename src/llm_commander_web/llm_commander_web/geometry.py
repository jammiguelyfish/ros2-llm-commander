"""Small pure helpers for the ROS side of the panel."""
from __future__ import annotations

import math
from collections.abc import Sequence

MAX_PATH_POINTS = 300


def yaw_from_quaternion(x: float, y: float, z: float, w: float) -> float:
    """Heading in radians (counter-clockwise from the map's x axis)."""
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def downsample(points: Sequence[Sequence[float]], limit: int = MAX_PATH_POINTS) -> list[list[float]]:
    """At most ``limit`` evenly spaced points, always keeping the first and the last."""
    if limit < 2:
        raise ValueError("limit must be at least 2")
    pts = [[round(float(p[0]), 3), round(float(p[1]), 3)] for p in points]
    if len(pts) <= limit:
        return pts
    step = (len(pts) - 1) / (limit - 1)
    return [pts[round(i * step)] for i in range(limit)]


def moved(old: dict[str, float] | None, x: float, y: float, yaw: float,
          min_distance: float = 0.005, min_turn: float = math.radians(0.5)) -> bool:
    """Whether a new pose differs enough from the last one sent to be worth sending."""
    if old is None:
        return True
    turn = abs((yaw - old["yaw"] + math.pi) % (2 * math.pi) - math.pi)
    return math.hypot(x - old["x"], y - old["y"]) >= min_distance or turn >= min_turn
