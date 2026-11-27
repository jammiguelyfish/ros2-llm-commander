import json

import pytest

from llm_commander_planner import Planner, World


class ScriptedClient:
    """Stands in for the language model: returns the next scripted reply and records what it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, schema):
        self.calls.append({"messages": messages, "schema": schema})
        if not self.replies:
            raise AssertionError("the model was called more times than the test scripted")
        reply = self.replies.pop(0)
        return reply if isinstance(reply, str) else json.dumps(reply)


@pytest.fixture
def world():
    return World.of("kitchen", "dock", "office", dock=("charging station", "home"))


@pytest.fixture
def scripted():
    return ScriptedClient


@pytest.fixture
def make_planner(world):
    def make(*replies, retries=1):
        client = ScriptedClient(*replies)
        return Planner(client, world, retries=retries), client

    return make


def plan_json(*steps, message=""):
    return {"outcome": "plan", "steps": list(steps), "message": message}
