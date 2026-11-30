"""The CI stand-in for Ollama must speak the planner's protocol and give the plans the CI checks rely on."""
import importlib.util
import sys
import threading
from pathlib import Path

import pytest

from llm_commander_planner import OllamaClient, Planner, Step, World

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("fake_ollama_script", ROOT / "scripts" / "fake_ollama.py")
fake = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fake
spec.loader.exec_module(fake)

WORLD = World.of("dock", "kitchen", "office", "living room")


@pytest.fixture(scope="module")
def planner():
    server = fake.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Planner(OllamaClient(base_url=f"http://127.0.0.1:{server.server_address[1]}", timeout=10), WORLD)
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("command,expected", [
    ("go to the kitchen", [Step("navigate_to", place="kitchen")]),
    ("go to the office, wait 2 seconds, then go to the dock",
     [Step("navigate_to", place="office"), Step("wait", seconds=2.0), Step("navigate_to", place="dock")]),
    ("go to the office, then the living room, then the kitchen, then the dock",
     [Step("navigate_to", place=p) for p in ("office", "living room", "kitchen", "dock")]),
    ("say hello", [Step("say", text="hello")]),
    ("turn left 90 degrees and go to the dock", [Step("rotate", degrees=90.0), Step("navigate_to", place="dock")]),
    ("turn right 45 degrees", [Step("rotate", degrees=-45.0)]),
])
def test_plans_come_through_the_real_planner(planner, command, expected):
    outcome = planner.plan(command)
    assert outcome.kind == "plan" and list(outcome.steps) == expected


def test_anything_else_is_refused(planner):
    assert planner.plan("open the door").kind == "refuse"


def test_stop_never_reaches_the_server(planner):
    assert planner.plan("stop").kind == "stop"


def test_rules_directly():
    assert fake.plan_for("GO TO THE KITCHEN")["steps"] == [{"action": "navigate_to", "place": "kitchen"}]
    assert fake.plan_for("dance")["outcome"] == "refuse"
    assert fake.command_from([{"role": "system", "content": "x"}, {"role": "user", "content": "Command: go home"}]) == "go home"
