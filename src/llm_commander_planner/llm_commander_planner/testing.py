"""Helpers for testing code that uses the planner, without a language model."""
from __future__ import annotations

import json


class ScriptedClient:
    """Stands in for the model: returns the next scripted reply and records what it was sent.

    A reply can be a string (sent as is) or a dict (sent as JSON).
    """

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[dict] = []

    def chat(self, messages, schema):
        self.calls.append({"messages": messages, "schema": schema})
        if not self.replies:
            raise AssertionError("the model was called more times than the test scripted")
        reply = self.replies.pop(0)
        return reply if isinstance(reply, str) else json.dumps(reply)


def plan_json(*steps: dict, message: str = "") -> dict:
    return {"outcome": "plan", "steps": list(steps), "message": message}


def nav(place: str) -> dict:
    return {"action": "navigate_to", "place": place}
