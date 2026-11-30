"""Draw a GIF replay of a recorded run (see scripts/record_demo.sh): the robot's real poses over the
Nav2 map, next to what `ask` printed. This is NOT a screen capture of RViz; it is drawn from recorded data.

    python scripts/make_replay_gif.py --run docs/demo_run --map tb3_sandbox.yaml \
        --places src/llm_commander_bringup/config/places.yaml --out docs/demo.gif

Needs Pillow and PyYAML. The map's .pgm must sit next to its .yaml (they ship with nav2_bringup).
"""
from __future__ import annotations

import argparse
import bisect
import csv
import math
import re
from pathlib import Path

# -- layout and look --------------------------------------------------------------------------

PX_PER_M = 62
X_RANGE = (-3.2, 3.2)    # metres shown (map frame)
Y_RANGE = (-3.0, 3.0)
PANEL_W = 330
SPEEDUP = 5              # one GIF frame lasts 1/SPEEDUP of a recorded second at FPS_REAL samples per second
FPS_REAL = 2.5
TRAIL_SECONDS = 14.0
BG, PANEL_BG = (255, 255, 255), (13, 17, 23)
TEXT, DIM, GOOD, BAD, CMD = (201, 209, 217), (125, 133, 144), (63, 185, 80), (248, 81, 73), (121, 192, 255)
ROBOT, TRAIL, WALL, FREE, UNKNOWN = (31, 111, 235), (160, 196, 255), (30, 30, 30), (255, 255, 255), (228, 228, 228)
PLACE, ACTIVE = (110, 118, 129), (219, 109, 40)


# -- data ---------------------------------------------------------------------------------------

def load_poses(path):
    """[(t, x, y, yaw)] sorted by time."""
    with open(path, newline="", encoding="utf-8") as handle:
        rows = [(float(r["t"]), float(r["x"]), float(r["y"]), float(r["yaw"])) for r in csv.DictReader(handle)]
    return sorted(rows)


def load_events(path):
    """[(t, kind, text)] where kind is 'cmd' (a command typed) or 'out' (a line `ask` printed)."""
    events = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[1] in ("cmd", "out"):
            events.append((float(parts[0]), parts[1], parts[2]))
    return sorted(events)


def _angle_lerp(a, b, f):
    d = (b - a + math.pi) % (2 * math.pi) - math.pi
    return a + d * f


def pose_at(poses, t):
    """Pose at time ``t``, interpolated between samples; held at the ends."""
    times = [p[0] for p in poses]
    i = bisect.bisect_right(times, t)
    if i == 0:
        return poses[0][1:]
    if i == len(poses):
        return poses[-1][1:]
    (t0, x0, y0, a0), (t1, x1, y1, a1) = poses[i - 1], poses[i]
    f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
    return (x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, _angle_lerp(a0, a1, f))


GO_TO = re.compile(r"^\[\d+/\d+\] go to (?P<place>.+?)(?:: (?:FAILED|canceled))?$")
FINAL = re.compile(r"^(ok|refused|failed|canceled|Question|unavailable):")


def active_place(events, t):
    """The place the robot is currently being sent to at time ``t``, or ``None``."""
    place = None
    for et, kind, text in events:
        if et > t:
            break
        if kind == "cmd" or FINAL.match(text):
            place = None
        elif (m := GO_TO.match(text)):
            place = None if text.endswith(("FAILED", "canceled")) else m.group("place")
    return place


def terminal_lines(events, t, width):
    """The lines shown in the panel at time ``t``: (text, colour), already wrapped to ``width`` characters."""
    lines = []
    for et, kind, text in events:
        if et > t:
            break
        if kind == "cmd":
            first = True
            for chunk in _wrap(f'ask "{text}"', width - 2):
                lines.append((("$ " if first else "  ") + chunk, CMD))
                first = False
            continue
        colour = GOOD if text.startswith("ok:") else BAD if FINAL.match(text) or text.endswith((": FAILED", ": canceled")) else DIM if text.startswith("planning") else TEXT
        for chunk in _wrap(text, width):
            lines.append((chunk, colour))
    return lines


def _wrap(text, width):
    words, out, line = text.split(" "), [], ""
    for word in words:
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return out + [line] if line else out


def world_to_pixel(x, y):
    """Map-frame metres to pixel coordinates of the map panel (y grows upwards in the world, downwards on screen)."""
    return ((x - X_RANGE[0]) * PX_PER_M, (Y_RANGE[1] - y) * PX_PER_M)


# -- drawing (needs Pillow) ----------------------------------------------------------------------

def load_map(yaml_path):
    import yaml
    from PIL import Image

    meta = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8"))
    image = Image.open(Path(yaml_path).with_name(meta["image"])).convert("L")
    res, (ox, oy, _) = float(meta["resolution"]), meta["origin"]
    width, height = image.size
    # crop to the area we show, then scale up
    left, right = int((X_RANGE[0] - ox) / res), int((X_RANGE[1] - ox) / res)
    top, bottom = int(height - (Y_RANGE[1] - oy) / res), int(height - (Y_RANGE[0] - oy) / res)
    crop = image.crop((left, top, right, bottom))
    out = Image.new("RGB", crop.size)
    out.putdata([WALL if v < 100 else FREE if v > 240 else UNKNOWN for v in crop.tobytes()])
    size = (round((X_RANGE[1] - X_RANGE[0]) * PX_PER_M), round((Y_RANGE[1] - Y_RANGE[0]) * PX_PER_M))
    return out.resize(size, Image.NEAREST)


def load_places(path):
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return {name: (float(spec["x"]), float(spec["y"])) for name, spec in data["places"].items()}


def _font(size):
    from PIL import ImageFont

    for name in ("consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc", "LiberationMono-Regular.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_frame(base, places, poses, events, t, t0):
    from PIL import Image, ImageDraw

    h = base.size[1]
    frame = Image.new("RGB", (base.size[0] + PANEL_W, h), PANEL_BG)
    frame.paste(base, (0, 0))
    d = ImageDraw.Draw(frame)
    font, small = _font(14), _font(11)

    # places
    current = active_place(events, t)
    for name, (x, y) in places.items():
        px, py = world_to_pixel(x, y)
        colour = ACTIVE if name == current else PLACE
        r = 9 if name == current else 6
        d.ellipse([px - r, py - r, px + r, py + r], outline=colour, width=2)
        d.text((px + 11, py - 7), name, fill=colour, font=small)

    # trail and robot
    pts = [world_to_pixel(x, y) for (pt, x, y, _) in poses if t - TRAIL_SECONDS <= pt <= t]
    if len(pts) > 1:
        d.line(pts, fill=TRAIL, width=3)
    x, y, yaw = pose_at(poses, t)
    cx, cy = world_to_pixel(x, y)
    L, W = 0.30 * PX_PER_M, 0.20 * PX_PER_M
    c, s = math.cos(yaw), math.sin(yaw)
    tip = (cx + c * L, cy - s * L)
    left = (cx - c * L * 0.5 + s * W, cy + s * L * 0.5 + c * W)
    right = (cx - c * L * 0.5 - s * W, cy + s * L * 0.5 - c * W)
    d.polygon([tip, left, right], fill=ROBOT)

    d.text((8, h - 18), "replay of a recorded run (real simulator poses)", fill=(110, 110, 110), font=small)

    # terminal panel
    width_chars = (PANEL_W - 20) // 8
    rows = (h - 20) // 18
    lines = terminal_lines(events, t, width_chars)[-rows:]
    for i, (text, colour) in enumerate(lines):
        d.text((base.size[0] + 10, 10 + i * 18), text, fill=colour, font=font)
    return frame


def build(run_dir, map_yaml, places_yaml, out):
    from PIL import Image

    run = Path(run_dir)
    poses, events = load_poses(run / "poses.csv"), load_events(run / "events.tsv")
    base, places = load_map(map_yaml), load_places(places_yaml)
    start = max(poses[0][0], events[0][0] - 1.0)
    end = max(poses[-1][0], events[-1][0]) + 1.5
    step = 1.0 / FPS_REAL
    times = [start + i * step for i in range(int((end - start) / step) + 1)]
    frames = [render_frame(base, places, poses, events, t, start) for t in times]

    # one shared palette keeps the GIF small and stops colours flickering between frames
    picks = frames[:: max(1, len(frames) // 8)][:8]
    swatch_h = 20
    sample = Image.new("RGB", (frames[0].width, frames[0].height * len(picks) + swatch_h))
    for i, frame in enumerate(picks):
        sample.paste(frame, (0, i * frames[0].height))
    # make sure every theme colour survives the 48-colour palette, even ones that are rare in the sample
    theme = [BG, PANEL_BG, TEXT, DIM, GOOD, BAD, CMD, ROBOT, TRAIL, WALL, FREE, UNKNOWN, PLACE, ACTIVE]
    block = frames[0].width // len(theme)
    for i, colour in enumerate(theme):
        sample.paste(Image.new("RGB", (block, swatch_h), colour), (i * block, sample.height - swatch_h))
    palette = sample.quantize(colors=48, method=Image.Quantize.MEDIANCUT)
    paletted = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    duration = int(1000 * step / SPEEDUP)
    paletted[0].save(out, save_all=True, append_images=paletted[1:], duration=[duration] * (len(paletted) - 1) + [1500],
                     loop=0, optimize=True, disposal=1)
    return len(frames), duration


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--run", default="docs/demo_run")
    parser.add_argument("--map", required=True, help="the map's .yaml (its .pgm must be next to it)")
    parser.add_argument("--places", default="src/llm_commander_bringup/config/places.yaml")
    parser.add_argument("--out", default="docs/demo.gif")
    args = parser.parse_args(argv)
    count, duration = build(args.run, args.map, args.places, args.out)
    size = Path(args.out).stat().st_size / 1024
    print(f"wrote {args.out}: {count} frames, {duration} ms each, {size:.0f} KB")


if __name__ == "__main__":
    main()
