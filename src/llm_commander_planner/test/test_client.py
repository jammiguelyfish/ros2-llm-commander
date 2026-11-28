"""OllamaClient against a throwaway local HTTP server, so no model is needed."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from llm_commander_planner import PLAN_SCHEMA, OllamaClient, PlannerUnavailable


@pytest.fixture
def server():
    state = {"status": 200, "body": {"message": {"role": "assistant", "content": "{\"ok\": true}"}}, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers["Content-Length"])
            state["requests"].append((self.path, json.loads(self.rfile.read(length))))
            body = state["body"] if isinstance(state["body"], bytes) else json.dumps(state["body"]).encode()
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    state["url"] = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield state
    httpd.shutdown()
    httpd.server_close()


def test_sends_a_structured_zero_temperature_request(server):
    client = OllamaClient(model="tiny", base_url=server["url"])
    reply = client.chat([{"role": "user", "content": "hi"}], PLAN_SCHEMA)
    assert reply == '{"ok": true}'
    path, body = server["requests"][0]
    assert path == "/api/chat"
    assert body["model"] == "tiny" and body["stream"] is False
    assert body["format"] == PLAN_SCHEMA and body["options"] == {"temperature": 0, "num_predict": 600}
    assert body["messages"] == [{"role": "user", "content": "hi"}]


def test_http_errors_become_planner_unavailable(server):
    server["status"], server["body"] = 404, {"error": "model 'tiny' not found"}
    with pytest.raises(PlannerUnavailable, match="404.*not found"):
        OllamaClient(model="tiny", base_url=server["url"]).chat([], PLAN_SCHEMA)


@pytest.mark.parametrize("body", [{"nope": 1}, {"message": {}}, {"message": {"content": 5}}, b"not json"])
def test_unexpected_replies_become_planner_unavailable(server, body):
    server["body"] = body
    with pytest.raises(PlannerUnavailable):
        OllamaClient(model="tiny", base_url=server["url"]).chat([], PLAN_SCHEMA)


def test_connection_refused_becomes_planner_unavailable():
    with pytest.raises(PlannerUnavailable, match="could not reach"):
        OllamaClient(model="tiny", base_url="http://127.0.0.1:9", timeout=2).chat([], PLAN_SCHEMA)


def test_the_reply_length_can_be_capped(server):
    OllamaClient(model="tiny", base_url=server["url"], max_tokens=50).chat([], PLAN_SCHEMA)
    assert server["requests"][0][1]["options"]["num_predict"] == 50


def test_the_token_cap_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("LLM_COMMANDER_MAX_TOKENS", "123")
    assert OllamaClient().max_tokens == 123


def test_model_and_url_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("LLM_COMMANDER_MODEL", "from-env")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://example:1234/")
    client = OllamaClient()
    assert client.model == "from-env" and client.base_url == "http://example:1234"
