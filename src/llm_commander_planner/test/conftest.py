import pytest

from llm_commander_planner import Planner, World
from llm_commander_planner.testing import ScriptedClient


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
