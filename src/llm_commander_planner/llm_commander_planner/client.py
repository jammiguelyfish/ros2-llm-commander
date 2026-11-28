"""Talking to the language model. Standard library only, so the planner has no dependencies."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Protocol


class PlannerUnavailable(Exception):
    """The language model could not be reached or did not answer properly."""


class ChatClient(Protocol):
    def chat(self, messages: list[dict], schema: dict) -> str:
        """Send ``messages`` and return the model's text reply (JSON conforming to ``schema``)."""


class OllamaClient:
    """Ollama's chat endpoint with structured output and temperature 0.

    ``max_tokens`` caps the reply. A small model can fall into a loop and emit steps forever
    (seen with "open the door"); the cap cuts that off in seconds instead of at the timeout,
    and the truncated JSON then fails validation like any other bad answer.
    """

    def __init__(self, model: str | None = None, base_url: str | None = None, timeout: float = 120.0,
                 max_tokens: int | None = None):
        self.model = model or os.environ.get("LLM_COMMANDER_MODEL", "qwen2.5:1.5b-instruct")
        self.base_url = (base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")).rstrip("/")
        self.timeout = timeout
        self.max_tokens = max_tokens or int(os.environ.get("LLM_COMMANDER_MAX_TOKENS", "600"))

    def chat(self, messages: list[dict], schema: dict) -> str:
        body = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "stream": False,
                "format": schema,
                "options": {"temperature": 0, "num_predict": self.max_tokens},
            }
        ).encode()
        request = urllib.request.Request(
            f"{self.base_url}/api/chat", data=body, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:200]
            raise PlannerUnavailable(f"Ollama answered {exc.code}: {detail}") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:  # refused, timeout, bad JSON
            raise PlannerUnavailable(f"could not reach Ollama at {self.base_url}: {exc}") from exc
        try:
            content = payload["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise PlannerUnavailable("Ollama's reply had no message content") from exc
        if not isinstance(content, str):
            raise PlannerUnavailable("Ollama's reply had no message content")
        return content
