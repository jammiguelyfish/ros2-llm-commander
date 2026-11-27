"""What the robot knows about its surroundings and what it is allowed to do."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class Limits:
    """Hard limits the validator enforces, whatever the language model says."""

    max_steps: int = 10
    max_wait_seconds: float = 60.0
    max_total_wait_seconds: float = 120.0
    max_rotate_degrees: float = 360.0
    max_say_chars: int = 200
    max_message_chars: int = 300
    max_command_chars: int = 500


def normalize(name: str) -> str:
    """Lower-case, treat ``_`` and ``-`` as spaces, drop a leading article."""
    text = re.sub(r"[\s_\-]+", " ", str(name).strip().lower())
    return re.sub(r"^(the|a|an|my)\s+", "", text).strip()


@dataclass(frozen=True)
class World:
    """Named places the robot may be sent to.

    ``places`` maps a canonical place name to optional aliases, for example
    ``{"kitchen": ("cooking area",), "dock": ("charging station", "home")}``.
    Poses are not stored here: the language model only ever names places, and
    the executor turns names into map poses.
    """

    places: Mapping[str, tuple[str, ...]]
    limits: Limits = field(default_factory=Limits)

    def __post_init__(self):
        if not self.places:
            raise ValueError("a world needs at least one place")
        seen: dict[str, str] = {}
        for canonical, aliases in self.places.items():
            for label in (canonical, *aliases):
                key = normalize(label)
                if not key:
                    raise ValueError(f"empty place name under {canonical!r}")
                if seen.setdefault(key, canonical) != canonical:
                    raise ValueError(f"{label!r} names both {seen[key]!r} and {canonical!r}")
        object.__setattr__(self, "_lookup", seen)

    @classmethod
    def of(cls, *names: str, limits: Limits | None = None, **aliases: tuple[str, ...]) -> "World":
        """``World.of("kitchen", "dock", office=("workroom",))``."""
        places = {name: () for name in names}
        places.update({name: tuple(alias) for name, alias in aliases.items()})
        return cls(places, limits or Limits())

    @property
    def names(self) -> list[str]:
        return list(self.places)

    def resolve(self, name: object) -> str | None:
        """Canonical place for ``name`` (any case, with or without "the"), else ``None``."""
        if not isinstance(name, str):
            return None
        return self._lookup.get(normalize(name))  # type: ignore[attr-defined]
