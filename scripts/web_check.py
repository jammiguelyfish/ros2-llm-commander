#!/usr/bin/env python3
"""Check the web panel against a running stack (simulator + commander + web node). Standard library only.

    python3 scripts/web_check.py [--port 8080] [--place kitchen]

It loads the page, waits for the map, the places, the robot's pose and the commander, then sends
"go to the <place>" through the panel's API, follows the live event stream until the result, and
checks that the robot ended up at the place. It also checks that the panel refuses a command from
another web origin. Prints PASS/FAIL lines; exits 0 only if everything passed.
"""
from __future__ import annotations

import argparse
import http.client
import json
import math
import socket
import sys
import time


class Check:
    def __init__(self):
        self.failed = False

    def __call__(self, ok: bool, name: str, detail: str = "") -> bool:
        print(f"{'PASS' if ok else 'FAIL'}: web panel: {name}{'' if ok else f' ({detail})'}", flush=True)
        self.failed |= not ok
        return ok


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = json.dumps(body).encode() if body is not None else None
    conn.request(method, path, body=data, headers={"Host": f"localhost:{port}", **(headers or {})})
    response = conn.getresponse()
    payload = response.read()
    conn.close()
    return response.status, response.getheader("Content-Type", ""), payload


def wait_for_state(port, seconds):
    """The panel's state once it has a map, places, a pose and a ready commander (or the last one seen)."""
    deadline = time.monotonic() + seconds
    state = {}
    while time.monotonic() < deadline:
        try:
            _, _, body = request(port, "GET", "/api/state")
            state = json.loads(body)
            if state["map"] and state["places"] and state["pose"] and state["ready"]:
                return state
        except (OSError, ValueError):
            pass
        time.sleep(1)
    return state


class EventStream:
    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=60)
        self.sock.sendall(f"GET /api/events HTTP/1.1\r\nHost: localhost:{port}\r\n\r\n".encode())
        self.file = self.sock.makefile("rb")
        while self.file.readline() not in (b"\r\n", b""):  # status line and headers
            pass

    def next(self):
        kind = data = None
        while True:
            line = self.file.readline()
            if not line:
                raise EOFError("the event stream ended")
            line = line.decode().rstrip("\r\n")
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
            elif line == "" and kind:
                return kind, data

    def close(self):
        self.file.close()
        self.sock.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--place", default="kitchen")
    parser.add_argument("--wait", type=float, default=90, help="seconds to wait for the panel to be ready")
    args = parser.parse_args(argv)
    check = Check()
    port = args.port

    try:
        status, kind, body = request(port, "GET", "/")
    except OSError as error:
        check(False, "page loads", f"cannot connect to port {port}: {error}")
        return 1
    check(status == 200 and kind.startswith("text/html") and b"app.js" in body, "page loads", f"HTTP {status}")

    state = wait_for_state(port, args.wait)
    names = [p["name"] for p in state.get("places", [])]
    check(bool(state.get("map")), "map received", "no map")
    check(args.place in names, "places listed", f"got {names}")
    check(bool(state.get("pose")), "robot pose from TF", "no pose")
    check(bool(state.get("ready")), "commander ready", "not ready")
    if state.get("map"):
        status, kind, png = request(port, "GET", f"/api/map.png?v={state['map']['version']}")
        check(status == 200 and png.startswith(b"\x89PNG"), "map image", f"HTTP {status}")
    if check.failed:
        return 1

    status, _, _ = request(port, "POST", "/api/command", {"command": "go to the dock"},
                           {"Content-Type": "application/json", "Origin": "http://evil.example"})
    check(status == 403, "refuses a command from another origin", f"HTTP {status}")

    stream = EventStream(port)
    try:
        first, _ = stream.next()
        check(first == "snapshot", "event stream starts with a snapshot", first)
        status, _, body = request(port, "POST", "/api/command", {"command": f"go to the {args.place}"},
                                  {"Content-Type": "application/json", "Origin": f"http://localhost:{port}"})
        if not check(status == 202, "command accepted", f"HTTP {status} {body!r}"):
            return 1
        command_id = json.loads(body)["id"]
        seen, poses, result, path_points = set(), [], None, 0
        deadline = time.monotonic() + 120
        while result is None and time.monotonic() < deadline:
            kind, data = stream.next()
            seen.add(kind)
            if kind == "pose":
                poses.append(data)
            elif kind == "path":
                path_points = max(path_points, len(data["points"]))
            elif kind == "result" and data.get("id") == command_id:
                result = data
        check(result is not None and result["success"] and result["outcome"] == "done",
              f"go to the {args.place} through the panel", f"result {result}")
        check({"command", "feedback"} <= seen, "command and feedback events streamed", f"saw {sorted(seen)}")
        check(path_points > 1, "Nav2's planned path streamed", f"longest path {path_points} points")
        check(len(poses) > 5, "pose updates while driving", f"{len(poses)} poses")
    except (OSError, EOFError) as error:
        check(False, "event stream", str(error))
        return 1
    finally:
        stream.close()

    place = next(p for p in state["places"] if p["name"] == args.place)
    _, _, body = request(port, "GET", "/api/state")
    pose = json.loads(body)["pose"]
    distance = math.hypot(pose["x"] - place["x"], pose["y"] - place["y"])
    check(distance < 0.5, f"robot is at the {args.place}", f"{distance:.2f} m away")
    return 1 if check.failed else 0


if __name__ == "__main__":
    sys.exit(main())
