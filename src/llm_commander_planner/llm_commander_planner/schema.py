"""The JSON shape the model is asked for. Ollama enforces it while generating; ``validate`` still checks it."""
from __future__ import annotations

from .plan import ACTIONS

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "outcome": {"type": "string", "enum": ["plan", "refuse", "clarify"]},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "place": {"type": ["string", "null"]},
                    "seconds": {"type": ["number", "null"]},
                    "degrees": {"type": ["number", "null"]},
                    "direction": {"type": ["string", "null"], "enum": ["left", "right", None]},
                    "text": {"type": ["string", "null"]},
                },
                "required": ["action"],
            },
        },
        "message": {"type": "string"},
    },
    "required": ["outcome", "steps", "message"],
}
