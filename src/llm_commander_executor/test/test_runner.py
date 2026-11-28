from conftest import FakeRobot
from llm_commander_executor.runner import run_plan
from llm_commander_planner import Step


def steps(*items):
    return [Step(*item) if isinstance(item, tuple) else item for item in items]


KITCHEN, DOCK = Step("navigate_to", place="kitchen"), Step("navigate_to", place="dock")


def test_runs_steps_in_order_and_reports_done(robot, clock):
    plan = [KITCHEN, Step("wait", seconds=2.0), Step("rotate", degrees=-90.0), Step("say", text="hi"), DOCK]
    result = run_plan(plan, robot, sleep=clock.sleep, monotonic=clock.monotonic)
    assert (result.success, result.outcome, result.steps_completed) == (True, "done", 5)
    assert robot.calls == [("navigate_to", "kitchen"), ("rotate", -90.0), ("navigate_to", "dock")]
    assert robot.said == ["hi"]


def test_wait_takes_the_requested_time(robot, clock):
    run_plan([Step("wait", seconds=1.0)], robot, sleep=clock.sleep, monotonic=clock.monotonic)
    assert abs(clock.now - 1.0) < 1e-9
    assert max(clock.sleeps) <= 0.1 + 1e-9  # in small slices, so cancel is noticed quickly


def test_feedback_reports_every_step(robot, clock):
    events = []
    run_plan([KITCHEN, Step("wait", seconds=0.2), DOCK], robot, feedback=lambda *e: events.append(e),
             sleep=clock.sleep, monotonic=clock.monotonic)
    assert events == [
        (1, 3, "go to kitchen", "running"), (1, 3, "go to kitchen", "done"),
        (2, 3, "wait 0.2 s", "running"), (2, 3, "wait 0.2 s", "done"),
        (3, 3, "go to dock", "running"), (3, 3, "go to dock", "done"),
    ]


def test_a_failed_step_stops_the_plan_and_names_the_step(clock):
    robot = FakeRobot(fail_at=1)
    events = []
    result = run_plan([KITCHEN, Step("say", text="arrived"), DOCK], robot, feedback=lambda *e: events.append(e),
                      sleep=clock.sleep, monotonic=clock.monotonic)
    assert (result.success, result.outcome, result.steps_completed) == (False, "failed", 0)
    assert result.message == "Step 1 (go to kitchen) failed: path blocked"
    assert robot.calls == [("navigate_to", "kitchen")] and robot.said == []
    assert events[-1] == (1, 3, "go to kitchen", "failed")


def test_a_failure_part_way_counts_completed_steps(clock):
    robot = FakeRobot(fail_at=2)
    result = run_plan([KITCHEN, DOCK, KITCHEN], robot, sleep=clock.sleep, monotonic=clock.monotonic)
    assert (result.outcome, result.steps_completed) == ("failed", 1)
    assert len(robot.calls) == 2


def test_cancel_before_the_first_step(robot):
    result = run_plan([KITCHEN], robot, cancelled=lambda: True)
    assert (result.success, result.outcome, result.steps_completed) == (False, "canceled", 0)
    assert robot.calls == []


def test_cancel_during_a_wait_is_noticed_within_a_slice(robot, clock):
    result = run_plan([Step("wait", seconds=30.0)], robot, cancelled=lambda: clock.now >= 0.25,
                      sleep=clock.sleep, monotonic=clock.monotonic)
    assert result.outcome == "canceled" and clock.now < 0.5


def test_cancel_reported_by_the_robot_ends_the_plan(clock):
    robot = FakeRobot(cancel_at=1)
    result = run_plan([KITCHEN, DOCK], robot, sleep=clock.sleep, monotonic=clock.monotonic)
    assert (result.outcome, result.steps_completed) == ("canceled", 0)
    assert len(robot.calls) == 1


def test_cancel_between_steps_skips_the_rest(clock):
    robot = FakeRobot()
    state = {"after_first": False}

    def cancelled():
        return state["after_first"]

    def feedback(index, count, step, status):
        if status == "done":
            state["after_first"] = True

    result = run_plan([KITCHEN, DOCK], robot, feedback=feedback, cancelled=cancelled)
    assert (result.outcome, result.steps_completed) == ("canceled", 1)
    assert robot.calls == [("navigate_to", "kitchen")]


def test_an_empty_plan_is_done(robot):
    assert run_plan([], robot).success
