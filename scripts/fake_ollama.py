"""A stand-in for Ollama, for CI and tests. NOT a language model.

It answers ``POST /api/chat`` with a plan picked by a few keyword rules, in the same JSON shape the
planner asks the real model for. That lets the whole stack (planner, validator, executor, Nav2,
simulator) run end to end on a machine with no model installed.

    python scripts/fake_ollama.py --port 11434

Rules, applied left to right over the command text:
    kitchen / office / living room / dock  ->  navigate_to
    wait N seconds                         ->  wait
    turn left|right N degrees              ->  rotate
    say <word>                             ->  say
Anything else gets a refusal.
"""
from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

TOKEN = re.compile(
    r"(?P<place>living room|kitchen|office|dock)"
    r"|wait (?P<wait>\d+) seconds?"
    r"|turn (?P<side>left|right) (?P<deg>\d+) degrees"
    r"|say (?P<say>\w+)"
)


def plan_for(command: str) -> dict:
    steps = []
    for m in TOKEN.finditer(command.lower()):
        if m.group("place"):
            steps.append({"action": "navigate_to", "place": m.group("place")})
        elif m.group("wait"):
            steps.append({"action": "wait", "seconds": int(m.group("wait"))})
        elif m.group("side"):
            steps.append({"action": "rotate", "degrees": int(m.group("deg")), "direction": m.group("side")})
        else:
            steps.append({"action": "say", "text": m.group("say")})
    if not steps:
        return {"outcome": "refuse", "steps": [], "message": "I can't do that. I can only drive, turn, wait and speak."}
    return {"outcome": "plan", "steps": steps, "message": ""}


def command_from(messages: list[dict]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            return str(message.get("content", "")).removeprefix("Command:").strip()
    return ""


class Handler(BaseHTTPRequestHandler):
    def _send(self, payload: dict, status: int = 200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # health check, like Ollama's model list
        self._send({"models": [{"name": "fake-ollama"}]} if self.path == "/api/tags" else {"error": "not found"},
                   200 if self.path == "/api/tags" else 404)

    def do_POST(self):
        if self.path != "/api/chat":
            return self._send({"error": "not found"}, 404)
        length = int(self.headers.get("Content-Length", 0))
        request = json.loads(self.rfile.read(length) or b"{}")
        reply = plan_for(command_from(request.get("messages", [])))
        self._send({"model": request.get("model", "fake-ollama"), "done": True,
                    "message": {"role": "assistant", "content": json.dumps(reply)}})

    def log_message(self, *args):  # keep CI logs quiet
        pass


def make_server(port: int = 11434, host: str = "127.0.0.1") -> HTTPServer:
    return HTTPServer((host, port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args(argv)
    server = make_server(args.port, args.host)
    print(f"fake Ollama on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
