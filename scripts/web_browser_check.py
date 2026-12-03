#!/usr/bin/env python3
"""Use the web panel in a real (headless) browser against a running stack, the way a person would.

    python3 -m venv /tmp/pw && /tmp/pw/bin/pip install -r scripts/requirements-browser.txt
    /tmp/pw/bin/playwright install --with-deps chromium        # or without --with-deps if not root
    /tmp/pw/bin/python scripts/web_browser_check.py --port 8080 [--screenshot docs/web_panel.png]

It waits for the map to be drawn, clicks a place on the map, sends the command, watches the log
until the robot arrives, starts a long plan and presses Stop, then checks the layout at phone width
and in dark mode. Any error in the browser console fails the check. Prints PASS/FAIL lines.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.request

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

LONG = "go to the office, then the living room, then the kitchen, then the dock"


class Check:
    def __init__(self):
        self.failed = False

    def __call__(self, ok: bool, name: str, detail: str = "") -> bool:
        print(f"{'PASS' if ok else 'FAIL'}: browser: {name}{'' if ok else f' ({detail})'}", flush=True)
        self.failed |= not ok
        return ok


def state(port):
    with urllib.request.urlopen(f"http://localhost:{port}/api/state", timeout=10) as response:
        return json.load(response)


def place_on_screen(page, name):
    """Where the page draws a place, in page coordinates (uses the page's own view.js)."""
    return page.evaluate(
        """async (name) => {
            const { fitMap, worldToScreen } = await import('/view.js');
            const s = await (await fetch('/api/state')).json();
            const canvas = document.getElementById('map');
            const rect = canvas.getBoundingClientRect();
            const fit = fitMap(s.map, rect.width, rect.height);
            const place = s.places.find((p) => p.name === name);
            const [x, y] = worldToScreen(s.map, fit, place.x, place.y);
            return { x: rect.left + x, y: rect.top + y };
        }""",
        name,
    )


COUNT_DRAWN = """() => {
    const c = document.getElementById('map');
    const data = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    let n = 0;
    for (let i = 3; i < data.length; i += 4) if (data[i] > 0) n++;
    return n;
}"""


def drawn_pixels(page, minimum=5000, seconds=10):
    """Painted pixels on the map canvas, waiting up to `seconds` for at least `minimum`.

    The page hides its "waiting for the map" hint one animation frame before it draws,
    so an immediate count can see an empty canvas.
    """
    try:
        page.wait_for_function(f"() => ({COUNT_DRAWN})() > {minimum}", timeout=seconds * 1000)
    except PlaywrightError:
        pass  # report the count we have; the caller's check fails
    return page.evaluate(COUNT_DRAWN)


def log_count(page, text):
    return page.locator("#log li", has_text=text).count()


def wait_for_new_log(page, text, before, seconds):
    """Wait until more log lines contain ``text`` than ``before``: the log also holds earlier commands."""
    page.wait_for_function(
        """([text, before]) => [...document.querySelectorAll('#log li')]
               .filter((li) => li.textContent.includes(text)).length > before""",
        arg=[text, before], timeout=seconds * 1000,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--place", default="office")
    parser.add_argument("--screenshot", help="save a screenshot of the panel while the robot drives")
    args = parser.parse_args(argv)
    url = f"http://localhost:{args.port}/"
    check = Check()
    problems: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 860}, color_scheme="light")
        page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
        try:
            page.goto(url)
            page.locator("#map-hint").wait_for(state="hidden", timeout=60_000)
            pixels = drawn_pixels(page)
            check(pixels > 5000, "map, places and robot are drawn", f"{pixels} pixels")
            page.locator("#ready", has_text="commander ready").wait_for(timeout=60_000)
            check(True, "status shows the commander is ready")
            check(page.locator("#link").inner_text() == "connected", "live connection", page.locator("#link").inner_text())

            spot = place_on_screen(page, args.place)
            page.mouse.click(spot["x"], spot["y"])
            value = page.locator("#command").input_value()
            check(value == f"go to the {args.place}", "clicking a place fills in the command", repr(value))

            done_before, started_before = log_count(page, "ok: Done."), log_count(page, "[1/1]")
            page.locator("#send").click()
            if args.screenshot:
                wait_for_new_log(page, "[1/1]", started_before, 60)
                page.wait_for_timeout(6000)  # let the robot get going so its path and trail show
                page.screenshot(path=args.screenshot)
                print(f"saved {args.screenshot}")
            wait_for_new_log(page, "ok: Done.", done_before, 120)
            s = state(args.port)
            place = next(pl for pl in s["places"] if pl["name"] == args.place)
            distance = math.hypot(s["pose"]["x"] - place["x"], s["pose"]["y"] - place["y"])
            check(distance < 0.5, f"robot drove to the {args.place} from the panel", f"{distance:.2f} m away")

            page.locator(".chip", has_text=LONG).click()
            check(page.locator("#command").input_value() == LONG, "an example fills in the command")
            started_before, stopped_before = log_count(page, "[1/4]"), log_count(page, "canceled: Stopped.")
            page.locator("#command").press("Enter")
            wait_for_new_log(page, "[1/4]", started_before, 60)
            page.wait_for_timeout(1500)
            page.locator("#stop").click()
            wait_for_new_log(page, "canceled: Stopped.", stopped_before, 30)
            check(True, "Stop cancels a running plan")

            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(300)
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check(overflow <= 0, "no sideways scrolling at phone width", f"{overflow}px too wide")

            light = page.evaluate("getComputedStyle(document.body).backgroundColor")
            page.emulate_media(color_scheme="dark")
            page.wait_for_timeout(300)
            dark = page.evaluate("getComputedStyle(document.body).backgroundColor")
            check(light != dark, "dark mode changes the colours", f"{light} vs {dark}")
            page.locator("#map-hint").wait_for(state="hidden")
            pixels = drawn_pixels(page)
            check(pixels > 5000, "map is redrawn in dark mode", f"{pixels} pixels")
        except PlaywrightError as error:
            check(False, "panel interaction", str(error).splitlines()[0])
        finally:
            browser.close()

    check(not problems, "no errors in the browser console", "; ".join(problems))
    return 1 if check.failed else 0


if __name__ == "__main__":
    sys.exit(main())
