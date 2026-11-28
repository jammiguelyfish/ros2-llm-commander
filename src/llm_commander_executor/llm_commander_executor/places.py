"""Named places and where they are on the map. Only the executor ever sees the poses."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llm_commander_planner import Limits, World


@dataclass(frozen=True)
class Pose2D:
    x: float
    y: float
    yaw: float = 0.0  # radians, counter-clockwise from the map's x axis


@dataclass(frozen=True)
class PlaceBook:
    poses: dict[str, Pose2D]
    aliases: dict[str, tuple[str, ...]]

    def world(self, limits: Limits | None = None) -> World:
        """The names (and aliases) the planner may use, without any coordinates."""
        return World({name: self.aliases.get(name, ()) for name in self.poses}, limits or Limits())

    def pose(self, place: str) -> Pose2D:
        return self.poses[place]


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{where} must be a number, got {value!r}")
    return float(value)


def parse_places(data: Any) -> PlaceBook:
    """Validate the contents of a places file.

    .. code-block:: yaml

        places:
          kitchen: {x: 1.6, y: 0.55, yaw: 0.0, aliases: [cooking area]}
          dock:    {x: -2.0, y: -0.5}
    """
    if not isinstance(data, dict) or not isinstance(data.get("places"), dict) or not data["places"]:
        raise ValueError('the places file needs a "places:" mapping with at least one place')
    poses: dict[str, Pose2D] = {}
    aliases: dict[str, tuple[str, ...]] = {}
    for name, spec in data["places"].items():
        where = f"place {name!r}"
        if not isinstance(name, str) or not name.strip():
            raise ValueError("place names must be non-empty text")
        if not isinstance(spec, dict):
            raise ValueError(f"{where} must be a mapping with x and y")
        unknown = set(spec) - {"x", "y", "yaw", "aliases"}
        if unknown:
            raise ValueError(f"{where} has unknown field(s): {', '.join(sorted(map(str, unknown)))}")
        if "x" not in spec or "y" not in spec:
            raise ValueError(f"{where} needs both x and y")
        poses[name] = Pose2D(_number(spec["x"], f"{where} x"), _number(spec["y"], f"{where} y"),
                             _number(spec.get("yaw", 0.0), f"{where} yaw"))
        names = spec.get("aliases") or []
        if not isinstance(names, list) or not all(isinstance(a, str) for a in names):
            raise ValueError(f"{where} aliases must be a list of text")
        aliases[name] = tuple(names)
    PlaceBook(poses, aliases).world()  # reject duplicate or blank names now, not at the first command
    return PlaceBook(poses, aliases)


def load_places(path: str | Path) -> PlaceBook:
    import yaml  # imported here so the rest of the package does not need PyYAML

    with open(path, encoding="utf-8") as handle:
        return parse_places(yaml.safe_load(handle))
