"""Decides what happens to a command that arrives while another one may be running. Pure Python."""
from __future__ import annotations

import enum
import threading
from typing import Callable


class Admit(enum.Enum):
    RUN = "run"                # nothing was running: go ahead and plan and run it
    BUSY = "busy"              # another command is running: refuse this one
    STOP = "stop"              # a stop command; something was running, so it has been told to stop
    NOTHING_TO_STOP = "idle"   # a stop command, but nothing was running


class CommandGate:
    """One command runs at a time, but a stop command is always let through.

    A stop never touches the robot itself: it only raises a flag. The thread that
    is running the plan polls :attr:`stop_requested` and cancels its own goal. That
    keeps all robot calls on one thread, so nothing races, and stopping does not
    wait for the language model.
    """

    def __init__(self, is_stop: Callable[[str], bool]):
        self._is_stop = is_stop
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def admit(self, command: str) -> Admit:
        if self._is_stop(command):
            if not self._lock.locked():
                return Admit.NOTHING_TO_STOP
            self._stop.set()
            return Admit.STOP
        if not self._lock.acquire(blocking=False):
            return Admit.BUSY
        self._stop.clear()  # a stop from before this command must not cancel it
        return Admit.RUN

    def release(self) -> None:
        """Call when a command admitted with ``RUN`` has finished."""
        self._lock.release()

    @property
    def stop_requested(self) -> bool:
        return self._stop.is_set()

    @property
    def busy(self) -> bool:
        return self._lock.locked()
