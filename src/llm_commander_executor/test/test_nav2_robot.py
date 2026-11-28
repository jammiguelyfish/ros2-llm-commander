"""Nav2Robot against a fake navigator. Needs the ROS message and Nav2 Python packages, so it runs inside ROS."""
import math

import pytest

pytest.importorskip("geometry_msgs")
robot_navigator = pytest.importorskip("nav2_simple_commander.robot_navigator")
TaskResult = robot_navigator.TaskResult

from llm_commander_executor.nav2_robot import Nav2Robot, yaw_to_quaternion
from llm_commander_executor.places import parse_places
from llm_commander_executor.runner import CANCELED, FAILED, OK

PLACES = parse_places({"places": {"kitchen": {"x": 1.5, "y": -0.5, "yaw": math.pi / 2}}})


class FakeClock:
    def now(self):
        class Time:
            def to_msg(self):
                from builtin_interfaces.msg import Time

                return Time(sec=7, nanosec=0)

        return Time()


class FakeNavigator:
    def __init__(self, result=TaskResult.SUCCEEDED, polls=3, accept=True):
        self.result = result
        self.polls = polls
        self.accept = accept
        self.goals, self.spins, self.cancels = [], [], 0
        self._left = 0
        self._canceled = False

    def get_clock(self):
        return FakeClock()

    def goToPose(self, pose):
        self.goals.append(pose)
        self._left = self.polls
        return self.accept

    def spin(self, spin_dist, time_allowance):
        self.spins.append((spin_dist, time_allowance))
        self._left = self.polls
        return self.accept

    def cancelTask(self):
        self.cancels += 1
        self._canceled = True

    def isTaskComplete(self):
        if self._canceled:
            self._left = max(0, self._left - 1) if self._left > 1 else 0
            return self._left == 0
        self._left -= 1
        return self._left <= 0

    def getResult(self):
        return TaskResult.CANCELED if self._canceled else self.result


class _Wrapped:
    def __init__(self, result):
        self._result = result

    def result(self):
        class Outer:
            pass

        outer = Outer()
        outer.result = self._result
        return outer


def test_failure_includes_nav2s_own_explanation():
    class Result:
        error_code = 205
        error_msg = "no valid path found"

    nav = FakeNavigator(result=TaskResult.FAILED)
    nav.result_future = _Wrapped(Result())
    result = robot_for(nav).navigate_to("kitchen", lambda: False)
    assert result.status == FAILED
    assert result.detail == "Nav2 could not finish reaching kitchen (no valid path found)"


@pytest.mark.parametrize("code,words", [
    (204, "that spot is outside the map"),
    (206, "that spot is blocked"),
    (208, "no valid path found"),
    (105, "it could not make progress"),
    (7777, "Nav2 error code 7777"),
])
def test_error_codes_become_words(code, words):
    class Result:
        error_code = code
        error_msg = ""

    nav = FakeNavigator(result=TaskResult.FAILED)
    nav.result_future = _Wrapped(Result())
    detail = robot_for(nav).navigate_to("kitchen", lambda: False).detail
    assert detail.startswith("Nav2 could not finish reaching kitchen (") and words in detail


def test_failure_message_survives_a_navigator_without_details():
    # FakeNavigator has no result_future at all: the explanation is optional
    assert robot_for(FakeNavigator(result=TaskResult.FAILED)).navigate_to("kitchen", lambda: False).detail == (
        "Nav2 could not finish reaching kitchen"
    )


def robot_for(nav, said=None):
    return Nav2Robot(nav, PLACES, say=(said.append if said is not None else (lambda t: None)), sleep=lambda s: None)


def test_navigate_sends_the_place_pose_in_the_map_frame():
    nav = FakeNavigator()
    assert robot_for(nav).navigate_to("kitchen", lambda: False).status == OK
    pose = nav.goals[0]
    assert pose.header.frame_id == "map" and pose.header.stamp.sec == 7
    assert (pose.pose.position.x, pose.pose.position.y) == (1.5, -0.5)
    assert pose.pose.orientation.z == pytest.approx(math.sin(math.pi / 4))
    assert pose.pose.orientation.w == pytest.approx(math.cos(math.pi / 4))


def test_a_goal_nav2_rejects_fails_the_step():
    result = robot_for(FakeNavigator(accept=False)).navigate_to("kitchen", lambda: False)
    assert result.status == FAILED and "rejected" in result.detail and "fully started" in result.detail


def test_nav2_failure_is_reported_with_what_was_being_attempted():
    result = robot_for(FakeNavigator(result=TaskResult.FAILED)).navigate_to("kitchen", lambda: False)
    assert result.status == FAILED and "reaching kitchen" in result.detail


def test_nav2_cancel_result_is_canceled():
    assert robot_for(FakeNavigator(result=TaskResult.CANCELED)).navigate_to("kitchen", lambda: False).status == CANCELED


def test_cancel_request_cancels_the_nav2_goal_and_waits_for_it():
    nav = FakeNavigator(polls=50)
    result = robot_for(nav).navigate_to("kitchen", lambda: True)
    assert result.status == CANCELED and nav.cancels == 1


def test_rotate_converts_degrees_to_radians_left_positive():
    nav = FakeNavigator()
    robot = robot_for(nav)
    assert robot.rotate(90.0, lambda: False).status == OK
    assert robot.rotate(-180.0, lambda: False).status == OK
    assert nav.spins[0][0] == pytest.approx(math.pi / 2)
    assert nav.spins[1][0] == pytest.approx(-math.pi)


def test_rotate_allows_more_time_for_bigger_turns():
    nav = FakeNavigator()
    robot = robot_for(nav)
    robot.rotate(10.0, lambda: False)
    robot.rotate(360.0, lambda: False)
    assert nav.spins[1][1] > nav.spins[0][1] >= 10


def test_a_rejected_turn_fails_the_step():
    assert robot_for(FakeNavigator(accept=False)).rotate(90.0, lambda: False).status == FAILED


def test_say_goes_to_the_callback():
    said = []
    robot_for(FakeNavigator(), said).say("hello")
    assert said == ["hello"]


def test_stop_cancels_the_current_task():
    nav = FakeNavigator()
    robot_for(nav).stop()
    assert nav.cancels == 1


def test_yaw_to_quaternion():
    assert yaw_to_quaternion(0.0) == (0.0, 1.0)
    z, w = yaw_to_quaternion(math.pi)
    assert z == pytest.approx(1.0) and w == pytest.approx(0.0, abs=1e-12)
