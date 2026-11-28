"""One command in, one result out: plan it, then run it. Pure Python."""
from __future__ import annotations

from typing import Callable

from llm_commander_planner import CLARIFY, PLAN, REFUSE, STOP, Planner, PlannerUnavailable
from llm_commander_planner.plan import NAVIGATE_TO, ROTATE

from .runner import Feedback, RunResult, Robot, run_plan

NAV_DOWN_MESSAGE = "Navigation isn't ready, so I can't drive anywhere. If the simulation just started, wait a few seconds and try again."
UNAVAILABLE_MESSAGE = "I can't reach the language model right now, so I can't plan that. Is Ollama running?"


def handle_command(
    planner: Planner,
    command: str,
    robot: Robot,
    feedback: Feedback | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    ready: Callable[[], bool] | None = None,
    **run_options,
) -> RunResult:
    """Plan ``command`` and, if the plan is valid, run it on ``robot``.

    ``ready`` says whether navigation is up. It is only consulted for plans that
    need to drive, so a plan that only talks or waits still runs without Nav2.
    """
    feedback = feedback or (lambda *args: None)
    feedback(0, 0, "planning", "planning")
    try:
        outcome = planner.plan(command)
    except PlannerUnavailable:
        return RunResult(False, "unavailable", UNAVAILABLE_MESSAGE)

    if outcome.kind == STOP:
        robot.stop()
        return RunResult(True, "stop", outcome.message)
    if outcome.kind == REFUSE:
        return RunResult(False, "refused", outcome.message)
    if outcome.kind == CLARIFY:
        return RunResult(False, "clarify", outcome.message)
    assert outcome.kind == PLAN
    drives = any(step.action in (NAVIGATE_TO, ROTATE) for step in outcome.steps)
    if drives and ready is not None and not ready():
        return RunResult(False, "failed", NAV_DOWN_MESSAGE)
    return run_plan(outcome.steps, robot, feedback, cancelled, **run_options)
