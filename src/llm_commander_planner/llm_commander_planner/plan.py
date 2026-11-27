"""The result of planning: what the executor is allowed to be handed."""
from __future__ import annotations

from dataclasses import dataclass

NAVIGATE_TO = "navigate_to"
WAIT = "wait"
ROTATE = "rotate"
SAY = "say"
ACTIONS = (NAVIGATE_TO, WAIT, ROTATE, SAY)

PLAN = "plan"
REFUSE = "refuse"
CLARIFY = "clarify"
STOP = "stop"


@dataclass(frozen=True)
class Step:
    """One validated step. Only the field that belongs to ``action`` is set."""

    action: str
    place: str | None = None      # navigate_to: canonical place name
    seconds: float | None = None  # wait
    degrees: float | None = None  # rotate: signed, positive turns left (counter-clockwise)
    text: str | None = None       # say

    def describe(self) -> str:
        if self.action == NAVIGATE_TO:
            return f"go to {self.place}"
        if self.action == WAIT:
            return f"wait {self.seconds:g} s"
        if self.action == ROTATE:
            side = "left" if self.degrees > 0 else "right"
            return f"rotate {abs(self.degrees):g} degrees {side}"
        return f"say {self.text!r}"


@dataclass(frozen=True)
class Outcome:
    """``kind`` is one of plan, refuse, clarify, stop.

    * ``plan``: ``steps`` is a non-empty, validated list.
    * ``refuse`` / ``clarify``: ``message`` explains or asks; ``steps`` is empty.
    * ``stop``: the user asked the robot to stop; the model was not consulted.
    """

    kind: str
    steps: tuple[Step, ...] = ()
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.kind == PLAN
