import pytest

from llm_commander_executor.runner import CANCELED, FAILED, OK, StepResult


class FakeRobot:
    """Records what it was asked to do. ``fail_at`` / ``cancel_at`` pick a call (1-based) to fail or cancel."""

    def __init__(self, fail_at=None, cancel_at=None, fail_detail="path blocked"):
        self.calls = []
        self.said = []
        self.stopped = 0
        self.fail_at = fail_at
        self.cancel_at = cancel_at
        self.fail_detail = fail_detail

    def _drive(self, label):
        self.calls.append(label)
        n = len(self.calls)
        if n == self.fail_at:
            return StepResult(FAILED, self.fail_detail)
        if n == self.cancel_at:
            return StepResult(CANCELED)
        return StepResult(OK)

    def navigate_to(self, place, cancelled):
        return self._drive(("navigate_to", place))

    def rotate(self, degrees, cancelled):
        return self._drive(("rotate", degrees))

    def say(self, text):
        self.said.append(text)

    def stop(self):
        self.stopped += 1


class FakeClock:
    """A clock that only moves when the code under test sleeps."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def robot():
    return FakeRobot()


@pytest.fixture
def clock():
    return FakeClock()
