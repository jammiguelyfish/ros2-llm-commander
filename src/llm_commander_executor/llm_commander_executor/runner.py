"""Runs a validated plan step by step. Pure Python: the robot is an interface, so this is testable without ROS."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Protocol

from llm_commander_planner import Step
from llm_commander_planner.plan import NAVIGATE_TO, ROTATE, SAY, WAIT

OK = "ok"
FAILED = "failed"
CANCELED = "canceled"

# Outcomes reported to the caller.
DONE = "done"


@dataclass(frozen=True)
class StepResult:
    status: str = OK
    detail: str = ""


class Robot(Protocol):
    """What the executor needs from a robot. ``cancelled()`` is polled while a step runs."""

    def navigate_to(self, place: str, cancelled: Callable[[], bool]) -> StepResult: ...
    def rotate(self, degrees: float, cancelled: Callable[[], bool]) -> StepResult: ...
    def say(self, text: str) -> None: ...
    def stop(self) -> None: ...


@dataclass(frozen=True)
class RunResult:
    success: bool
    outcome: str
    message: str
    steps_completed: int = 0


# feedback(step_index, step_count, description, status); index 0 means "planning"
Feedback = Callable[[int, int, str, str], None]


def _wait(seconds: float, cancelled, sleep, monotonic) -> StepResult:
    end = monotonic() + seconds
    while True:
        if cancelled():
            return StepResult(CANCELED)
        remaining = end - monotonic()
        if remaining <= 0:
            return StepResult(OK)
        sleep(min(0.1, remaining))


def run_plan(
    steps,
    robot: Robot,
    feedback: Feedback | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> RunResult:
    """Run ``steps`` in order. A failed step ends the run; the rest are never attempted."""
    feedback = feedback or (lambda *args: None)
    steps = list(steps)
    total = len(steps)
    for index, step in enumerate(steps, start=1):
        done = index - 1
        if cancelled():
            return RunResult(False, CANCELED, "Canceled.", done)
        description = step.describe()
        feedback(index, total, description, "running")
        result = _run_step(step, robot, cancelled, sleep, monotonic)
        if result.status == CANCELED:
            feedback(index, total, description, "canceled")
            return RunResult(False, CANCELED, "Canceled.", done)
        if result.status != OK:
            feedback(index, total, description, "failed")
            reason = f": {result.detail}" if result.detail else ""
            return RunResult(False, FAILED, f"Step {index} ({description}) failed{reason}", done)
        feedback(index, total, description, "done")
    return RunResult(True, DONE, "Done.", total)


def _run_step(step: Step, robot: Robot, cancelled, sleep, monotonic) -> StepResult:
    if step.action == NAVIGATE_TO:
        return robot.navigate_to(step.place, cancelled)
    if step.action == ROTATE:
        return robot.rotate(step.degrees, cancelled)
    if step.action == WAIT:
        return _wait(step.seconds, cancelled, sleep, monotonic)
    if step.action == SAY:
        robot.say(step.text)
        return StepResult(OK)
    return StepResult(FAILED, f"unknown step type {step.action!r}")
