"""Sentence in, validated outcome out."""
from __future__ import annotations

import json
import re

from .client import ChatClient, PlannerUnavailable
from .plan import REFUSE, STOP, Outcome
from .prompt import build_messages, correction_message
from .schema import PLAN_SCHEMA
from .validate import validate
from .world import World

# A command that is only one of these means "stop now". It is matched directly so
# stopping never waits for, or depends on, the language model. "stop by the kitchen"
# is not a stop command: only the whole message counts.
STOP_WORDS = {
    "stop", "halt", "freeze", "abort", "cancel", "stand down", "emergency stop",
    "stop now", "stop moving", "stop the robot", "stop please", "please stop",
    "stop right now", "cancel that", "cancel it", "cancel everything", "abort mission",
}

GIVE_UP = "I couldn't turn that into a safe plan. Please say it another way."


def is_stop(command: str) -> bool:
    words = re.sub(r"[^a-z ]+", " ", command.lower())
    return " ".join(words.split()) in STOP_WORDS


def parse_json_object(raw: str):
    """Parse the model's reply, tolerating code fences or text around the object."""
    text = raw.strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            return json.loads(text[start : end + 1])
        except ValueError:
            pass
    return None


class Planner:
    def __init__(self, client: ChatClient, world: World, retries: int = 1):
        self.client = client
        self.world = world
        self.retries = retries

    def plan(self, command: str) -> Outcome:
        """Plan ``command``. Never returns steps that failed validation.

        Raises :class:`PlannerUnavailable` only when the model cannot be reached.
        """
        command = " ".join(str(command).split())
        limits = self.world.limits
        if not command:
            return Outcome(REFUSE, message="Tell me what to do.")
        if is_stop(command):
            return Outcome(STOP, message="Stopping.")
        if len(command) > limits.max_command_chars:
            return Outcome(REFUSE, message=f"That command is too long. Keep it under {limits.max_command_chars} characters.")

        messages = build_messages(self.world, command)
        for attempt in range(self.retries + 1):
            raw = self.client.chat(messages, PLAN_SCHEMA)
            data = parse_json_object(raw)
            outcome, errors = (None, ["the answer was not valid JSON"]) if data is None else validate(data, self.world)
            if outcome is not None:
                return outcome
            if attempt < self.retries:
                messages = messages + [{"role": "assistant", "content": raw}, correction_message(errors)]
        return Outcome(REFUSE, message=GIVE_UP)
