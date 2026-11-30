import http.client
import json
import socket
import threading
import time

import pytest

from llm_commander_web.hub import Hub
from llm_commander_web.server import MAX_BODY, MAX_COMMAND, NotReady, PanelServer, _hostname


class FakeCommander:
    def __init__(self):
        self.ready = True
        self.commands = []

    def __call__(self, command):
        if not self.ready:
            raise NotReady
        self.commands.append(command)
        return len(self.commands)


@pytest.fixture
def panel():
    hub = Hub([{"name": "kitchen", "x": 1.0, "y": 2.0, "aliases": []}])
    commander = FakeCommander()
    server = PanelServer(hub, commander, host="127.0.0.1", port=0, heartbeat=0.2)
    server.start()
    yield server, hub, commander
    server.stop()


def request(server, method, path, body=None, headers=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    conn.putrequest(method, path, skip_host=True)
    conn.putheader("Host", host if host is not None else f"localhost:{server.port}")
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        conn.putheader("Content-Length", str(len(data)))
    for key, value in (headers or {}).items():
        conn.putheader(key, value)
    conn.endheaders(data)
    response = conn.getresponse()
    payload = response.read()
    conn.close()
    return response, payload


def post(server, body, headers=None, **kw):
    return request(server, "POST", "/api/command", body, {"Content-Type": "application/json", **(headers or {})}, **kw)


class TestStaticFiles:
    @pytest.mark.parametrize("path, kind", [("/", "text/html"), ("/app.js", "text/javascript"),
                                            ("/view.js", "text/javascript"), ("/style.css", "text/css")])
    def test_served_with_the_right_type(self, panel, path, kind):
        response, body = request(panel[0], "GET", path)
        assert response.status == 200
        assert response.getheader("Content-Type").startswith(kind)
        assert body

    def test_security_headers(self, panel):
        response, _ = request(panel[0], "GET", "/")
        assert response.getheader("X-Content-Type-Options") == "nosniff"
        assert "default-src 'self'" in response.getheader("Content-Security-Policy")
        assert response.getheader("X-Frame-Options") == "DENY"

    @pytest.mark.parametrize("path", ["/../server.py", "/static/app.js", "/server.py", "/%2e%2e/hub.py", "/nope"])
    def test_nothing_else_is_served(self, panel, path):
        response, _ = request(panel[0], "GET", path)
        assert response.status == 404

    def test_the_page_only_loads_files_the_server_serves(self, panel):
        _, html = request(panel[0], "GET", "/")
        assert b'src="app.js"' in html and b'href="style.css"' in html
        _, app = request(panel[0], "GET", "/app.js")
        assert b'from "./view.js"' in app


class TestApi:
    def test_state(self, panel):
        server, hub, _ = panel
        hub.set_pose(1.0, 2.0, 0.0)
        response, body = request(server, "GET", "/api/state")
        assert response.status == 200
        state = json.loads(body)
        assert state["pose"] == {"x": 1.0, "y": 2.0, "yaw": 0.0}
        assert state["places"][0]["name"] == "kitchen"
        assert response.getheader("Cache-Control") == "no-store"

    def test_map_png_404_until_the_map_arrives(self, panel):
        server, hub, _ = panel
        assert request(server, "GET", "/api/map.png")[0].status == 404
        hub.set_map(1, 1, 0.05, (0, 0), b"\x89PNG fake")
        response, body = request(server, "GET", "/api/map.png?v=1")
        assert response.status == 200 and response.getheader("Content-Type") == "image/png"
        assert body == b"\x89PNG fake"

    @pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH"])
    def test_other_methods(self, panel, method):
        assert request(panel[0], method, "/api/command")[0].status == 405


class TestCommands:
    def test_accepted(self, panel):
        server, _, commander = panel
        response, body = post(server, {"command": "  go to   the kitchen "})
        assert response.status == 202
        assert json.loads(body) == {"id": 1}
        assert commander.commands == ["go to the kitchen"]  # whitespace tidied

    def test_same_origin_browser_request_is_accepted(self, panel):
        server = panel[0]
        origin = f"http://localhost:{server.port}"
        assert post(server, {"command": "stop"}, {"Origin": origin})[0].status == 202

    def test_other_origins_are_refused(self, panel):
        server, _, commander = panel
        response, _ = post(server, {"command": "go to the kitchen"}, {"Origin": "http://evil.example"})
        assert response.status == 403
        assert commander.commands == []

    def test_unknown_host_is_refused(self, panel):
        """A DNS-rebinding page reaches 127.0.0.1 with its own name in Host."""
        server, _, commander = panel
        response, _ = post(server, {"command": "go"}, host=f"evil.example:{server.port}")
        assert response.status == 403
        assert request(server, "GET", "/api/state", host="evil.example")[0].status == 403
        assert commander.commands == []

    def test_allowed_hosts_can_be_extended(self):
        hub = Hub()
        server = PanelServer(hub, FakeCommander(), port=0, allowed_hosts=["robot.lan"])
        server.start()
        try:
            assert request(server, "GET", "/api/state", host="robot.lan:8080")[0].status == 200
            assert request(server, "GET", "/api/state", host="ROBOT.LAN")[0].status == 200
        finally:
            server.stop()

    def test_form_posts_are_refused(self, panel):
        """Other sites can send form posts without a preflight; only JSON is accepted."""
        server, _, commander = panel
        response, _ = request(server, "POST", "/api/command", b"command=go",
                              {"Content-Type": "application/x-www-form-urlencoded"})
        assert response.status == 415
        response, _ = request(server, "POST", "/api/command", b'{"command": "go"}', {"Content-Type": "text/plain"})
        assert response.status == 415
        assert commander.commands == []

    @pytest.mark.parametrize("body", [{"command": ""}, {"command": "   "}, {"command": 5}, {"text": "go"}, ["go"], "go"])
    def test_bad_bodies(self, panel, body):
        assert post(panel[0], body)[0].status == 400

    def test_invalid_json(self, panel):
        assert post(panel[0], b"{not json")[0].status == 400
        assert post(panel[0], b"\xff\xfe")[0].status == 400

    def test_too_long(self, panel):
        assert post(panel[0], {"command": "a" * (MAX_COMMAND + 1)})[0].status == 400
        assert post(panel[0], {"command": "a" * MAX_COMMAND})[0].status == 202

    def test_body_too_large(self, panel):
        response, _ = post(panel[0], b"x" * (MAX_BODY + 1))
        assert response.status == 413
        assert response.getheader("Connection") == "close"

    def test_unread_body_is_never_parsed_as_a_request(self, panel):
        """A rejected body that looks like a request must not run on the same connection."""
        server, _, commander = panel
        crlf = "\r\n"
        inner_body = '{"command": "evil"}'
        smuggled = crlf.join(["POST /api/command HTTP/1.1", "Host: localhost", "Content-Type: application/json",
                              f"Content-Length: {len(inner_body)}", "", inner_body]).encode()
        outer = crlf.join(["POST /api/command HTTP/1.1", "Host: localhost", "Content-Type: text/plain",
                           f"Content-Length: {len(smuggled)}", "", ""]).encode()
        with socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
            sock.sendall(outer + smuggled)
            replies = b""
            while chunk := sock.recv(4096):
                replies += chunk
        assert replies.count(b"HTTP/1.1 ") == 1 and b" 415 " in replies
        assert commander.commands == []

    def test_missing_length(self, panel):
        conn = http.client.HTTPConnection("127.0.0.1", panel[0].port, timeout=5)
        conn.putrequest("POST", "/api/command", skip_host=True)
        conn.putheader("Host", "localhost")
        conn.putheader("Content-Type", "application/json")
        conn.endheaders()
        assert conn.getresponse().status == 411
        conn.close()

    def test_commander_not_running(self, panel):
        server, _, commander = panel
        commander.ready = False
        response, body = post(server, {"command": "go to the kitchen"})
        assert response.status == 503
        assert "not running" in json.loads(body)["error"]

    def test_unknown_post_path(self, panel):
        assert request(panel[0], "POST", "/api/other", {"command": "x"}, {"Content-Type": "application/json"})[0].status == 404


def read_events(sock_file, count):
    """Read ``count`` SSE events (skipping comments) as (kind, data) pairs."""
    events, kind, data = [], None, None
    while len(events) < count:
        line = sock_file.readline().decode().rstrip("\n")
        if line.startswith("event: "):
            kind = line[7:]
        elif line.startswith("data: "):
            data = json.loads(line[6:])
        elif line == "" and kind:
            events.append((kind, data))
            kind = data = None
    return events


def open_stream(server):
    sock = socket.create_connection(("127.0.0.1", server.port), timeout=5)
    sock.sendall(f"GET /api/events HTTP/1.1\r\nHost: localhost:{server.port}\r\n\r\n".encode())
    stream = sock.makefile("rb")
    status = stream.readline()
    assert b"200" in status
    headers = {}
    while (line := stream.readline()) not in (b"\r\n", b""):
        key, _, value = line.decode().partition(":")
        headers[key.lower()] = value.strip()
    assert headers["content-type"].startswith("text/event-stream")
    return sock, stream


class TestEventStream:
    def test_snapshot_then_live_events(self, panel):
        server, hub, _ = panel
        sock, stream = open_stream(server)
        try:
            [(kind, snap)] = read_events(stream, 1)
            assert kind == "snapshot" and snap["places"][0]["name"] == "kitchen"
            hub.set_pose(1.5, 0.5, 0.1)
            hub.log("result", id=1, success=True, outcome="done", message="Done.")
            assert read_events(stream, 2) == [
                ("pose", {"x": 1.5, "y": 0.5, "yaw": 0.1}),
                ("result", {"id": 1, "success": True, "outcome": "done", "message": "Done."}),
            ]
        finally:
            sock.close()

    def test_heartbeat_comments_while_idle(self, panel):
        server = panel[0]
        sock, stream = open_stream(server)
        try:
            read_events(stream, 1)
            lines = [stream.readline() for _ in range(2)]
            assert lines[0].startswith(b":")
        finally:
            sock.close()

    def test_closed_tab_is_cleaned_up(self, panel):
        server, hub, _ = panel
        sock, stream = open_stream(server)
        read_events(stream, 1)
        assert hub.subscriber_count == 1
        stream.close()  # the file object holds its own reference to the socket
        sock.close()
        deadline = time.monotonic() + 3
        while hub.subscriber_count and time.monotonic() < deadline:  # noticed at the next heartbeat
            time.sleep(0.05)
        assert hub.subscriber_count == 0

    def test_stop_ends_open_streams(self):
        hub = Hub()
        server = PanelServer(hub, FakeCommander(), port=0, heartbeat=10)
        server.start()
        sock, stream = open_stream(server)
        read_events(stream, 1)
        stopper = threading.Thread(target=server.stop)
        stopper.start()
        stopper.join(timeout=5)
        assert not stopper.is_alive()
        assert stream.read() == b""  # the stream ended
        sock.close()


@pytest.mark.parametrize("header, host", [("localhost:8080", "localhost"), ("LOCALHOST", "localhost"),
                                          ("127.0.0.1:80", "127.0.0.1"), ("[::1]:8080", "::1"),
                                          ("[::1]", "::1"), ("", ""), ("[broken", "")])
def test_hostname(header, host):
    assert _hostname(header) == host
