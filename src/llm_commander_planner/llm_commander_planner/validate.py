"""Checks what the language model returned. Nothing reaches the robot without passing here."""
from __future__ import annotations

import math
from typing import Any

from .plan import (ACTIONS, CLARIFY, NAVIGATE_TO, PLAN, REFUSE, ROTATE, SAY, WAIT, Outcome, Step)
from .world import World

OUTCOMES = (PLAN, REFUSE, CLARIFY)

# The fields each action uses. Any other field must be absent or null.
_FIELDS = {
    NAVIGATE_TO: {"place"},
    WAIT: {"seconds"},
    ROTATE: {"degrees", "direction"},
    SAY: {"text"},
}
_STEP_FIELDS = set().union(*_FIELDS.values())
DIRECTIONS = {"left": 1.0, "right": -1.0}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate(data: Any, world: World) -> tuple[Outcome | None, list[str]]:
    """Return ``(outcome, [])`` when ``data`` is acceptable, else ``(None, errors)``.

    The errors are written to be shown back to the model so it can correct itself.
    """
    limits = world.limits
    if not isinstance(data, dict):
        return None, ["the answer must be a JSON object"]

    errors: list[str] = []
    kind = data.get("outcome")
    if kind not in OUTCOMES:
        return None, [f'"outcome" must be one of {", ".join(OUTCOMES)}']

    message = data.get("message", "")
    if message is None:
        message = ""
    if not isinstance(message, str):
        errors.append('"message" must be text')
        message = ""
    message = message.strip()
    if len(message) > limits.max_message_chars:
        errors.append(f'"message" is longer than {limits.max_message_chars} characters')

    steps_raw = data.get("steps", [])
    if steps_raw is None:
        steps_raw = []
    if not isinstance(steps_raw, list):
        return None, errors + ['"steps" must be a list']

    if kind in (REFUSE, CLARIFY):
        if steps_raw:
            errors.append(f'"steps" must be empty when outcome is "{kind}"')
        if not message:
            errors.append(f'"message" is required when outcome is "{kind}"')
        return (None, errors) if errors else (Outcome(kind, (), message), [])

    # kind == PLAN
    if not steps_raw:
        errors.append('a "plan" needs at least one step; use "refuse" or "clarify" otherwise')
    if len(steps_raw) > limits.max_steps:
        errors.append(f"a plan can have at most {limits.max_steps} steps (got {len(steps_raw)})")

    steps: list[Step] = []
    total_wait = 0.0
    for i, raw in enumerate(steps_raw[: limits.max_steps], start=1):
        step, step_errors = _check_step(raw, world)
        errors += [f"step {i}: {e}" for e in step_errors]
        if step is None:
            continue
        steps.append(step)
        if step.action == WAIT:
            total_wait += step.seconds or 0.0
    if total_wait > limits.max_total_wait_seconds:
        errors.append(f"total waiting is {total_wait:g} s, at most {limits.max_total_wait_seconds:g} s is allowed")

    if errors:
        return None, errors
    return Outcome(PLAN, tuple(steps), message), []


def _check_step(raw: Any, world: World) -> tuple[Step | None, list[str]]:
    limits = world.limits
    if not isinstance(raw, dict):
        return None, ["a step must be a JSON object"]
    action = raw.get("action")
    if action not in ACTIONS:
        return None, [f'"action" must be one of {", ".join(ACTIONS)} (got {action!r})']

    errors: list[str] = []
    unknown = sorted(set(raw) - _STEP_FIELDS - {"action"})
    if unknown:
        errors.append(f"unknown field(s): {', '.join(unknown)}")
    for field in _STEP_FIELDS - _FIELDS[action]:
        if raw.get(field) is not None:
            errors.append(f'"{field}" does not belong to a {action} step')

    value = raw.get(next(iter(sorted(_FIELDS[action] - {"direction"}))))
    step: Step | None = None
    if action == NAVIGATE_TO:
        place = world.resolve(value)
        if place is None:
            known = ", ".join(world.names)
            errors.append(f"unknown place {value!r}; the known places are: {known}")
        else:
            step = Step(NAVIGATE_TO, place=place)
    elif action == WAIT:
        if not _is_number(value):
            errors.append('"seconds" must be a number')
        elif not 0 < value <= limits.max_wait_seconds:
            errors.append(f'"seconds" must be above 0 and at most {limits.max_wait_seconds:g}')
        else:
            step = Step(WAIT, seconds=float(value))
    elif action == ROTATE:
        direction = raw.get("direction")
        if direction not in DIRECTIONS:
            errors.append('"direction" must be "left" or "right"')
        if not _is_number(value):
            errors.append('"degrees" must be a number')
        elif not 0 < value <= limits.max_rotate_degrees:
            errors.append(f'"degrees" must be above 0 and at most {limits.max_rotate_degrees:g}; use "direction" for left or right')
        elif direction in DIRECTIONS:
            step = Step(ROTATE, degrees=float(value) * DIRECTIONS[direction])
    else:  # SAY
        if not isinstance(value, str) or not value.strip():
            errors.append('"text" must be non-empty text')
        elif len(value.strip()) > limits.max_say_chars:
            errors.append(f'"text" is longer than {limits.max_say_chars} characters')
        else:
            step = Step(SAY, text=value.strip())

    return (None, errors) if errors else (step, [])
