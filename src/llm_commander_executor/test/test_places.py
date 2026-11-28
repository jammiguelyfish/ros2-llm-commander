from pathlib import Path

import pytest

from llm_commander_executor.places import Pose2D, load_places, parse_places

SHIPPED = Path(__file__).resolve().parents[2] / "llm_commander_bringup" / "config" / "places.yaml"


def test_parses_poses_and_aliases():
    book = parse_places({"places": {"kitchen": {"x": 1, "y": 2.5, "yaw": 0.5, "aliases": ["cooking area"]}, "dock": {"x": 0, "y": 0}}})
    assert book.pose("kitchen") == Pose2D(1.0, 2.5, 0.5)
    assert book.pose("dock") == Pose2D(0.0, 0.0, 0.0)
    assert book.aliases["kitchen"] == ("cooking area",)


def test_the_planner_world_has_names_but_no_coordinates():
    world = parse_places({"places": {"kitchen": {"x": 1, "y": 2, "aliases": ["cooking area"]}}}).world()
    assert world.names == ["kitchen"]
    assert world.resolve("the cooking area") == "kitchen"
    assert "1" not in repr(world.places)


@pytest.mark.parametrize("data", [
    None, [], {}, {"places": {}}, {"places": []},
    {"places": {"a": "here"}},
    {"places": {"a": {"x": 1}}},
    {"places": {"a": {"y": 1}}},
    {"places": {"a": {"x": "1", "y": 2}}},
    {"places": {"a": {"x": True, "y": 2}}},
    {"places": {"a": {"x": float("nan"), "y": 2}}},
    {"places": {"a": {"x": 1, "y": 2, "z": 3}}},
    {"places": {"a": {"x": 1, "y": 2, "aliases": "home"}}},
    {"places": {"a": {"x": 1, "y": 2, "aliases": [3]}}},
    {"places": {"": {"x": 1, "y": 2}}},
    {"places": {"a": {"x": 1, "y": 2, "aliases": ["b"]}, "b": {"x": 3, "y": 4}}},  # alias clashes with a place
])
def test_bad_files_are_rejected(data):
    with pytest.raises(ValueError):
        parse_places(data)


def test_the_shipped_places_file_is_valid():
    pytest.importorskip("yaml")
    book = load_places(SHIPPED)
    assert {"dock", "kitchen", "office", "living room"} <= set(book.poses)
    assert book.world().resolve("charging station") == "dock"
    # every place must sit inside the tb3_sandbox room (about x -2.8..2.6, y -2.5..2.5)
    for pose in book.poses.values():
        assert -2.6 <= pose.x <= 2.4 and -2.3 <= pose.y <= 2.3


def test_load_places_reads_yaml(tmp_path):
    pytest.importorskip("yaml")
    path = tmp_path / "p.yaml"
    path.write_text("places:\n  a: {x: 1.5, y: -2}\n", encoding="utf-8")
    assert load_places(path).pose("a") == Pose2D(1.5, -2.0, 0.0)
