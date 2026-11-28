import pytest

from conftest import FakeRobot
from llm_commander_executor.commander import NAV_DOWN_MESSAGE, UNAVAILABLE_MESSAGE, handle_command
from llm_commander_planner import Planner, PlannerUnavailable, World
from llm_commander_planner.testing import ScriptedClient, nav, plan_json

WORLD = World.of("kitchen", "dock")


def planner(*replies):
    return Planner(ScriptedClient(*replies), WORLD)


def run(replies, robot=None, command="do it", **kwargs):
    robot = robot or FakeRobot()
    return handle_command(planner(*replies), command, robot, **kwargs), robot


def test_plans_then_runs(clock):
    result, robot = run([plan_json(nav("kitchen"), {"action": "wait", "seconds": 1}, nav("dock"))],
                        sleep=clock.sleep, monotonic=clock.monotonic)
    assert (result.success, result.outcome, result.steps_completed) == (True, "done", 3)
    assert robot.calls == [("navigate_to", "kitchen"), ("navigate_to", "dock")]


def test_feedback_starts_with_planning():
    events = []
    run([plan_json(nav("kitchen"))], feedback=lambda *e: events.append(e))
    assert events[0] == (0, 0, "planning", "planning")
    assert events[1][3] == "running"


def test_a_refusal_is_reported_and_nothing_moves():
    result, robot = run([{"outcome": "refuse", "steps": [], "message": "I can't open doors."}])
    assert (result.success, result.outcome, result.message) == (False, "refused", "I can't open doors.")
    assert robot.calls == []


def test_a_clarifying_question_is_passed_back():
    result, robot = run([{"outcome": "clarify", "steps": [], "message": "Which room?"}])
    assert (result.outcome, result.message) == ("clarify", "Which room?") and robot.calls == []


def test_stop_halts_the_robot_without_asking_the_model():
    robot = FakeRobot()
    client = ScriptedClient()
    result = handle_command(Planner(client, WORLD), "STOP!", robot)
    assert (result.success, result.outcome) == (True, "stop")
    assert robot.stopped == 1 and client.calls == []


def test_model_outage_is_reported_clearly():
    class Down:
        def chat(self, messages, schema):
            raise PlannerUnavailable("refused")

    robot = FakeRobot()
    result = handle_command(Planner(Down(), WORLD), "go to the kitchen", robot)
    assert (result.success, result.outcome, result.message) == (False, "unavailable", UNAVAILABLE_MESSAGE)
    assert robot.calls == []


def test_driving_plans_need_navigation_to_be_ready():
    result, robot = run([plan_json(nav("kitchen"))], ready=lambda: False)
    assert (result.success, result.outcome, result.message) == (False, "failed", NAV_DOWN_MESSAGE)
    assert robot.calls == []


def test_plans_that_only_talk_run_without_navigation():
    result, robot = run([plan_json({"action": "say", "text": "hello"})], ready=lambda: False)
    assert result.success and robot.said == ["hello"]


def test_ready_is_not_consulted_when_nothing_drives(clock):
    def ready():
        raise AssertionError("must not be called")

    result, _ = run([plan_json({"action": "wait", "seconds": 1})], ready=ready, sleep=clock.sleep, monotonic=clock.monotonic)
    assert result.success


def test_a_failure_while_driving_is_reported():
    result, robot = run([plan_json(nav("kitchen"), nav("dock"))], robot=FakeRobot(fail_at=1))
    assert result.outcome == "failed" and "go to kitchen" in result.message and len(robot.calls) == 1


def test_invalid_plans_never_reach_the_robot():
    bad = plan_json(nav("moon"))
    result, robot = run([bad, bad])
    assert result.outcome == "refused" and robot.calls == []
