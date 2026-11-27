import pytest

from llm_commander_planner import Limits, World


def test_resolves_names_aliases_case_and_articles(world):
    assert world.resolve("kitchen") == "kitchen"
    assert world.resolve("Kitchen") == "kitchen"
    assert world.resolve("the kitchen") == "kitchen"
    assert world.resolve("  THE   Kitchen ") == "kitchen"
    assert world.resolve("charging station") == "dock"
    assert world.resolve("the Charging-Station") == "dock"
    assert world.resolve("home") == "dock"


def test_unknown_or_non_text_names_do_not_resolve(world):
    assert world.resolve("bathroom") is None
    assert world.resolve("") is None
    assert world.resolve(None) is None
    assert world.resolve(7) is None
    assert world.resolve(["kitchen"]) is None


def test_names_keep_their_order(world):
    assert world.names == ["kitchen", "dock", "office"]


def test_a_world_needs_places():
    with pytest.raises(ValueError):
        World({})


def test_two_places_cannot_share_a_name():
    with pytest.raises(ValueError, match="names both"):
        World({"kitchen": ("hall",), "office": ("the hall",)})


def test_blank_names_are_rejected():
    with pytest.raises(ValueError):
        World({"kitchen": ("  ",)})


def test_limits_can_be_customised():
    assert World.of("a", limits=Limits(max_steps=3)).limits.max_steps == 3
