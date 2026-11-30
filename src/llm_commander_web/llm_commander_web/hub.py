"""What the panel shows, kept in one thread-safe place.

ROS callbacks write into the hub; every open browser tab gets the same events through its own
queue. A new tab first gets a ``snapshot`` (map, places, pose, path, recent log), taken under the
same lock as the subscription, so no event can fall between the snapshot and the stream.
"""
from __future__ import annotations

import itertools
import queue
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any

LOG_KINDS = ("command", "feedback", "result", "say")
LOG_LENGTH = 100
QUEUE_SIZE = 256  # a tab that falls this far behind is dropped; the browser reconnects by itself


@dataclass(frozen=True)
class Event:
    kind: str
    data: dict[str, Any]


class Subscription:
    """One browser tab's stream. Iterate with :meth:`get`; ``None`` means the stream was closed."""

    def __init__(self, hub: "Hub", first: Event):
        self._hub = hub
        self._queue: queue.Queue[Event | None] = queue.Queue(QUEUE_SIZE)
        self._queue.put(first)
        self.closed = False

    def _offer(self, event: Event | None) -> bool:
        try:
            self._queue.put_nowait(event)
            return True
        except queue.Full:
            return False

    def get(self, timeout: float | None = None) -> Event | None:
        """The next event, ``None`` once closed and drained. Raises :class:`queue.Empty` on timeout."""
        if self.closed and self._queue.empty():
            return None
        return self._queue.get(timeout=timeout)

    def close(self) -> None:
        self._hub._remove(self)


class Hub:
    def __init__(self, places: list[dict[str, Any]] | None = None):
        self._lock = threading.Lock()
        self._subs: list[Subscription] = []
        self._ids = itertools.count(1)
        self._places = list(places or [])
        self._map: dict[str, Any] | None = None
        self._map_png: bytes | None = None
        self._pose: dict[str, float] | None = None
        self._path: list[list[float]] = []
        self._ready = False
        self._log: deque[Event] = deque(maxlen=LOG_LENGTH)

    # ---- written by the ROS side -------------------------------------------------------------

    def set_map(self, width: int, height: int, resolution: float, origin: tuple[float, float], png: bytes,
                crop: list[int] | None = None) -> None:
        with self._lock:
            version = (self._map or {}).get("version", 0) + 1
            self._map = {"width": width, "height": height, "resolution": resolution,
                         "origin": [origin[0], origin[1]], "version": version,
                         "crop": list(crop) if crop else [0, 0, width, height]}
            self._map_png = png
            self._broadcast(Event("map", dict(self._map)))

    def set_pose(self, x: float, y: float, yaw: float) -> None:
        with self._lock:
            self._pose = {"x": x, "y": y, "yaw": yaw}
            self._broadcast(Event("pose", dict(self._pose)))

    def set_path(self, points: list[list[float]]) -> None:
        with self._lock:
            self._path = [list(p) for p in points]
            self._broadcast(Event("path", {"points": self._path}))

    def set_ready(self, ready: bool) -> None:
        with self._lock:
            if ready == self._ready:
                return
            self._ready = ready
            self._broadcast(Event("ready", {"ready": ready}))

    def new_command_id(self) -> int:
        return next(self._ids)

    def log(self, kind: str, **data: Any) -> None:
        """Record a command, feedback, result or spoken line, and send it to every tab."""
        if kind not in LOG_KINDS:
            raise ValueError(f"unknown log kind {kind!r}")
        event = Event(kind, data)
        with self._lock:
            self._log.append(event)
            self._broadcast(event)

    # ---- read by the HTTP side ---------------------------------------------------------------

    @property
    def ready(self) -> bool:
        with self._lock:
            return self._ready

    def map_png(self) -> tuple[bytes | None, int]:
        with self._lock:
            return self._map_png, (self._map or {}).get("version", 0)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot()

    def subscribe(self) -> Subscription:
        with self._lock:
            sub = Subscription(self, Event("snapshot", self._snapshot()))
            self._subs.append(sub)
            return sub

    def close(self) -> None:
        """End every stream (used at shutdown)."""
        with self._lock:
            subs, self._subs = self._subs, []
        for sub in subs:
            sub.closed = True
            sub._offer(None)  # wakes a reader blocked on an empty queue

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)

    # ---- internals (call with the lock held) -------------------------------------------------

    def _snapshot(self) -> dict[str, Any]:
        return {
            "map": dict(self._map) if self._map else None,
            "places": [dict(p) for p in self._places],
            "pose": dict(self._pose) if self._pose else None,
            "path": [list(p) for p in self._path],
            "ready": self._ready,
            "log": [{"kind": e.kind, **e.data} for e in self._log],
        }

    def _broadcast(self, event: Event) -> None:
        slow = [sub for sub in self._subs if not sub._offer(event)]
        for sub in slow:  # drop it rather than block the ROS thread; its tab reconnects and gets a new snapshot
            self._subs.remove(sub)
            sub.closed = True  # what it already has is delivered in order, then its stream ends

    def _remove(self, sub: Subscription) -> None:
        with self._lock:
            if sub in self._subs:
                self._subs.remove(sub)
        sub.closed = True
