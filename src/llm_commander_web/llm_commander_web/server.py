"""The panel's HTTP server: a few static files, a JSON API and a Server-Sent Events stream.

Standard library only, no ROS imports. The ROS node hands it a :class:`~.hub.Hub` and a ``submit``
function; tests hand it fakes.

    GET  /                 the page (also /app.js, /view.js, /style.css)
    GET  /api/state        everything the page shows, as JSON
    GET  /api/map.png      the map image (404 until the map has arrived)
    GET  /api/events       a live stream: snapshot, then map, pose, path, ready, command, feedback, result, say
    POST /api/command      {"command": "go to the kitchen"}  ->  202 {"id": 3}

The panel can drive the robot, so it is careful about who may call it: it listens on localhost by
default, only answers requests whose Host is in ``allowed_hosts`` (which stops DNS-rebinding pages),
and only accepts commands sent as JSON from its own origin (which stops other sites' forms).
"""
from __future__ import annotations

import json
import queue
import threading
from collections.abc import Callable, Iterable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .hub import Hub

STATIC_DIR = Path(__file__).parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/view.js": ("view.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
MAX_BODY = 4096
MAX_COMMAND = 300
HEARTBEAT_SECONDS = 15.0
DEFAULT_HOSTS = ("localhost", "127.0.0.1", "::1")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self'; "
                               "script-src 'self'; connect-src 'self'; frame-ancestors 'none'",
}


class NotReady(Exception):
    """The commander is not running, so a command cannot be sent."""


Submit = Callable[[str], int]


class PanelServer:
    """Serve the panel on ``host:port`` (port 0 picks a free one; see :attr:`port`)."""

    def __init__(self, hub: Hub, submit: Submit, host: str = "127.0.0.1", port: int = 8080,
                 allowed_hosts: Iterable[str] = (), heartbeat: float = HEARTBEAT_SECONDS,
                 static_dir: Path = STATIC_DIR):
        handler = type("Handler", (_Handler,), {
            "hub": hub, "submit": staticmethod(submit), "heartbeat": heartbeat, "static_dir": static_dir,
            "allowed_hosts": frozenset(h.lower() for h in (*DEFAULT_HOSTS, *allowed_hosts)),
        })
        self.hub = hub
        self._httpd = ThreadingHTTPServer((host, port), handler)
        self._httpd.daemon_threads = True
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._httpd.server_address[1]

    def start(self) -> None:
        self._thread = threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.1},
                                        name="web-panel", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.hub.close()  # ends the event streams so their threads finish
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread:
            self._thread.join(timeout=5)


class _Handler(BaseHTTPRequestHandler):
    hub: Hub
    submit: Submit
    heartbeat: float
    static_dir: Path
    allowed_hosts: frozenset[str]
    server_version = "llm-commander-panel"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002 - keep the console for ROS logs
        pass

    # ---- routing -----------------------------------------------------------------------------

    def do_GET(self):
        if not self._host_allowed():
            return
        path = urlsplit(self.path).path
        if path in STATIC_FILES:
            name, content_type = STATIC_FILES[path]
            return self._send(HTTPStatus.OK, (self.static_dir / name).read_bytes(), content_type)
        if path == "/api/state":
            return self._json(HTTPStatus.OK, self.hub.snapshot())
        if path == "/api/map.png":
            png, _ = self.hub.map_png()
            if png is None:
                return self._json(HTTPStatus.NOT_FOUND, {"error": "The map has not arrived yet."})
            return self._send(HTTPStatus.OK, png, "image/png")
        if path == "/api/events":
            return self._events()
        self._json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    def do_POST(self):
        if not self._host_allowed():
            return
        if urlsplit(self.path).path != "/api/command":
            return self._json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
        if not self._same_origin():
            return self._json(HTTPStatus.FORBIDDEN, {"error": "Commands are only accepted from the panel itself."})
        if self.headers.get_content_type() != "application/json":
            return self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Send JSON."})
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._json(HTTPStatus.LENGTH_REQUIRED, {"error": "Content-Length is required."})
        if length < 0 or length > MAX_BODY:
            return self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "That request is too large."})
        try:
            body = json.loads(self.rfile.read(length) or b"null")
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._json(HTTPStatus.BAD_REQUEST, {"error": "That is not valid JSON."})
        command = body.get("command") if isinstance(body, dict) else None
        if not isinstance(command, str) or not command.strip():
            return self._json(HTTPStatus.BAD_REQUEST, {"error": 'Send {"command": "..."} with some text.'})
        command = " ".join(command.split())
        if len(command) > MAX_COMMAND:
            return self._json(HTTPStatus.BAD_REQUEST, {"error": f"Keep commands under {MAX_COMMAND} characters."})
        try:
            command_id = self.submit(command)
        except NotReady:
            return self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "The commander is not running yet."})
        self._json(HTTPStatus.ACCEPTED, {"id": command_id})

    def do_PUT(self):
        self._not_allowed()

    do_DELETE = do_PATCH = do_PUT

    # ---- checks ------------------------------------------------------------------------------

    def _host_allowed(self) -> bool:
        host = _hostname(self.headers.get("Host", ""))
        if host in self.allowed_hosts:
            return True
        self._json(HTTPStatus.FORBIDDEN, {"error": "Unknown host. Add it to the panel's allowed_hosts."})
        return False

    def _same_origin(self) -> bool:
        """Browsers send Origin on cross-site POSTs; a request from the page itself matches its Host.
        Tools such as curl send no Origin, and they cannot be tricked into sending commands."""
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        return urlsplit(origin).netloc.lower() == self.headers.get("Host", "").lower()

    # ---- responses ---------------------------------------------------------------------------

    def _events(self):
        sub = self.hub.subscribe()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        self.close_connection = True
        try:
            while True:
                try:
                    event = sub.get(timeout=self.heartbeat)
                except queue.Empty:
                    self.wfile.write(b": still here\n\n")  # finds closed tabs, keeps proxies from timing out
                    self.wfile.flush()
                    continue
                if event is None:
                    return
                payload = json.dumps(event.data, separators=(",", ":"))
                self.wfile.write(f"event: {event.kind}\ndata: {payload}\n\n".encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            sub.close()

    def _json(self, status: HTTPStatus, data) -> None:
        self._send(status, json.dumps(data).encode(), "application/json")

    def _not_allowed(self):
        self._json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "Method not allowed."})

    def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        if status >= 400:
            # An error may leave an unread request body behind; never parse it as the next request.
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)


def _hostname(host_header: str) -> str:
    """``localhost:8080`` -> ``localhost``; ``[::1]:8080`` -> ``::1``."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[1:host.find("]")] if "]" in host else ""
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host
