"""The robot, as seen through Nav2's BasicNavigator (nav2_simple_commander)."""
from __future__ import annotations

import math
import time
from typing import Callable

from .places import PlaceBook
from .runner import CANCELED, FAILED, OK, StepResult

_POLL_SECONDS = 0.05

# Nav2's numeric error codes (nav2_msgs action definitions), in words a user can act on.
ERROR_TEXT = {
    100: "the controller failed", 102: "a coordinate transform is missing", 103: "the path was invalid",
    104: "it ran out of patience on the way", 105: "it could not make progress, something may be in the way",
    106: "there was no valid way to drive along the path", 107: "driving took too long",
    200: "planning failed", 202: "a coordinate transform is missing", 203: "the robot's start is outside the map",
    204: "that spot is outside the map", 205: "the robot's start position is blocked",
    206: "that spot is blocked", 207: "planning took too long", 208: "no valid path found",
}


def yaw_to_quaternion(yaw: float) -> tuple[float, float]:
    """(z, w) of a rotation about the vertical axis."""
    return math.sin(yaw / 2.0), math.cos(yaw / 2.0)


class Nav2Robot:
    """Drives through ``navigator``, an object with BasicNavigator's interface.

    Poses are looked up from ``places``; the language model only ever supplies a name.
    """

    def __init__(
        self,
        navigator,
        places: PlaceBook,
        say: Callable[[str], None] = lambda text: None,
        frame: str = "map",
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.navigator = navigator
        self.places = places
        self._say = say
        self.frame = frame
        self._sleep = sleep

    # -- steps -----------------------------------------------------------------------------

    def navigate_to(self, place: str, cancelled: Callable[[], bool]) -> StepResult:
        from geometry_msgs.msg import PoseStamped  # ROS message, imported where it is used

        pose = self.places.pose(place)
        goal = PoseStamped()
        goal.header.frame_id = self.frame
        goal.header.stamp = self.navigator.get_clock().now().to_msg()
        goal.pose.position.x = pose.x
        goal.pose.position.y = pose.y
        goal.pose.orientation.z, goal.pose.orientation.w = yaw_to_quaternion(pose.yaw)
        if not self.navigator.goToPose(goal):
            return StepResult(FAILED, f"Nav2 rejected the goal for {place} (is navigation fully started?)")
        return self._wait_for_task(cancelled, f"reaching {place}")

    def rotate(self, degrees: float, cancelled: Callable[[], bool]) -> StepResult:
        radians = math.radians(degrees)  # positive turns left (counter-clockwise)
        allowance = int(10 + 4 * abs(radians))
        if not self.navigator.spin(spin_dist=radians, time_allowance=allowance):
            return StepResult(FAILED, "Nav2 rejected the turn")
        return self._wait_for_task(cancelled, "turning")

    def say(self, text: str) -> None:
        self._say(text)

    def stop(self) -> None:
        self.navigator.cancelTask()

    # -- helpers ---------------------------------------------------------------------------

    def _wait_for_task(self, cancelled: Callable[[], bool], what: str) -> StepResult:
        from nav2_simple_commander.robot_navigator import TaskResult

        while not self.navigator.isTaskComplete():
            if cancelled():
                self.navigator.cancelTask()
                while not self.navigator.isTaskComplete():  # let Nav2 confirm the cancel
                    self._sleep(_POLL_SECONDS)
                return StepResult(CANCELED)
            self._sleep(_POLL_SECONDS)
        result = self.navigator.getResult()
        if result == TaskResult.SUCCEEDED:
            return StepResult(OK)
        if result == TaskResult.CANCELED:
            return StepResult(CANCELED)
        return StepResult(FAILED, f"Nav2 could not finish {what}{self._failure_reason()}")

    def _failure_reason(self) -> str:
        """Nav2's own explanation, e.g. " (no valid path found)", when it gave one."""
        try:
            result = self.navigator.result_future.result().result
            reason = str(getattr(result, "error_msg", "") or "").strip()
            code = getattr(result, "error_code", 0)
        except Exception:  # noqa: BLE001 - a missing explanation must never hide the failure itself
            return ""
        if reason:
            return f" ({reason})"
        if not code:
            return ""
        return f" ({ERROR_TEXT.get(code, f'Nav2 error code {code}')})"
