"""The parts of the replay generator that decide what is drawn when (no Pillow needed for these)."""
import importlib.util
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("replay_gif_script", ROOT / "scripts" / "make_replay_gif.py")
rg = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = rg
spec.loader.exec_module(rg)


def test_pose_is_interpolated_and_held_at_the_ends():
    poses = [(10.0, 0.0, 0.0, 0.0), (12.0, 2.0, 4.0, 1.0)]
    assert rg.pose_at(poses, 9.0) == (0.0, 0.0, 0.0)
    assert rg.pose_at(poses, 13.0) == (2.0, 4.0, 1.0)
    x, y, yaw = rg.pose_at(poses, 11.0)
    assert (x, y) == (1.0, 2.0) and yaw == pytest.approx(0.5)


def test_heading_takes_the_short_way_round():
    poses = [(0.0, 0.0, 0.0, math.radians(170)), (1.0, 0.0, 0.0, math.radians(-170))]
    assert abs(math.degrees(rg.pose_at(poses, 0.5)[2])) == pytest.approx(180.0)


EVENTS = [
    (1.0, "cmd", "go to the kitchen then the dock"),
    (2.0, "out", "planning..."),
    (3.0, "out", "[1/2] go to kitchen"),
    (6.0, "out", "[2/2] go to dock"),
    (9.0, "out", "ok: Done."),
    (10.0, "cmd", "stop"),
    (10.5, "out", "[1/3] go to office"),
    (11.0, "out", "[1/3] go to office: canceled"),
    (11.1, "out", "canceled: Stopped."),
]


@pytest.mark.parametrize("t,expected", [
    (0.5, None), (2.5, None), (3.5, "kitchen"), (7.0, "dock"), (9.5, None), (10.7, "office"), (11.05, None), (12.0, None),
])
def test_the_active_place_follows_the_plan(t, expected):
    assert rg.active_place(EVENTS, t) == expected


def test_terminal_shows_only_what_has_happened_by_then():
    lines = [text for text, _ in rg.terminal_lines(EVENTS, 3.5, 40)]
    assert lines == ['$ ask "go to the kitchen then the dock"', "planning...", "[1/2] go to kitchen"]


def test_terminal_wraps_long_lines_and_colours_results():
    lines = rg.terminal_lines(EVENTS, 9.0, 20)
    assert all(len(text) <= 20 for text, _ in lines)
    assert lines[-1] == ("ok: Done.", rg.GOOD)
    assert lines[0][1] == rg.CMD


def test_failures_and_cancels_are_coloured_as_problems():
    colours = dict(rg.terminal_lines(EVENTS, 12.0, 40))
    assert colours["canceled: Stopped."] == rg.BAD and colours["[1/3] go to office: canceled"] == rg.BAD


def test_world_to_pixel_puts_north_up_and_the_origin_of_the_view_at_the_corner():
    left, top = rg.world_to_pixel(rg.X_RANGE[0], rg.Y_RANGE[1])
    assert (left, top) == (0.0, 0.0)
    _, up = rg.world_to_pixel(0.0, 1.0)
    _, down = rg.world_to_pixel(0.0, -1.0)
    assert up < down


def test_loading_events_skips_malformed_lines(tmp_path):
    path = tmp_path / "e.tsv"
    path.write_text("1.5\tcmd\tgo\nbroken line\n2.5\tout\tok: Done.\n3.0\tother\tignored\n", encoding="utf-8")
    assert rg.load_events(path) == [(1.5, "cmd", "go"), (2.5, "out", "ok: Done.")]


def test_a_gif_can_be_built_from_a_tiny_run(tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("yaml")
    from PIL import Image

    (tmp_path / "poses.csv").write_text("t,x,y,yaw\n10.0,-2.0,-0.5,0.0\n12.0,1.0,0.5,0.5\n", encoding="utf-8")
    (tmp_path / "events.tsv").write_text("10.0\tcmd\tgo to the kitchen\n10.5\tout\t[1/1] go to kitchen\n12.0\tout\tok: Done.\n", encoding="utf-8")
    image = Image.new("L", (400, 400), 255)
    image.save(tmp_path / "m.pgm")
    (tmp_path / "m.yaml").write_text("image: m.pgm\nresolution: 0.05\norigin: [-10.0, -10.0, 0.0]\n", encoding="utf-8")
    places = tmp_path / "places.yaml"
    places.write_text("places:\n  kitchen: {x: 1.0, y: 0.5}\n", encoding="utf-8")
    out = tmp_path / "out.gif"
    frames, _ = rg.build(tmp_path, tmp_path / "m.yaml", places, out)
    with Image.open(out) as gif:
        assert frames > 3 and gif.n_frames >= 2   # Pillow merges identical neighbouring frames
        assert gif.size[0] > rg.PANEL_W
