"""ROS 2 node: the ``execute_command`` action server.

Send it a sentence; it plans with the local model, checks the plan, and drives Nav2.
"""
from __future__ import annotations

import threading

import rclpy
from geometry_msgs.msg import PoseWithCovarianceStamped
from lifecycle_msgs.msg import State
from lifecycle_msgs.srv import GetState
from llm_commander_interfaces.action import ExecuteCommand
from nav2_simple_commander.robot_navigator import BasicNavigator
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from std_msgs.msg import String

from llm_commander_planner import OllamaClient, Planner, is_stop

from .commander import handle_command
from .gate import Admit, CommandGate
from .runner import RunResult
from .nav2_robot import Nav2Robot, yaw_to_quaternion
from .places import load_places

STATE_QUERY_TIMEOUT = 3.0
NAV2_NODE = "bt_navigator"


class CommanderNode(Node):
    def __init__(self):
        super().__init__("llm_commander")
        self.declare_parameter("places_file", "")
        self.declare_parameter("model", "")
        self.declare_parameter("ollama_url", "")
        self.declare_parameter("publish_initial_pose", False)  # the loopback simulator has no AMCL
        self.declare_parameter("initial_place", "dock")
        self.declare_parameter("initial_pose_seconds", 300.0)  # upper limit: it stops as soon as Nav2 is active

        places_file = self.get_parameter("places_file").value
        if not places_file:
            raise RuntimeError("set the places_file parameter to a places YAML file")
        self.places = load_places(places_file)
        model = self.get_parameter("model").value or None
        url = self.get_parameter("ollama_url").value or None
        self.planner = Planner(OllamaClient(model=model, base_url=url), self.places.world())

        self.says = self.create_publisher(String, "robot_says", 10)
        self.navigator = BasicNavigator()
        self.robot = Nav2Robot(self.navigator, self.places, say=self._say)
        self.gate = CommandGate(is_stop)
        self._stop_hit_something = False

        group = ReentrantCallbackGroup()
        self._group = group
        self._nav2_state = self.create_client(GetState, f"/{NAV2_NODE}/get_state", callback_group=group)
        self._server = ActionServer(
            self, ExecuteCommand, "execute_command",
            execute_callback=self._execute,
            goal_callback=self._on_goal,
            cancel_callback=lambda goal: CancelResponse.ACCEPT,
            callback_group=group,
        )

        if self.get_parameter("publish_initial_pose").value:
            self._start_initial_pose()
        self.get_logger().info(f"Ready: places {', '.join(self.places.poses)}; model {self.planner.client.model}")

    # -- initial pose (loopback simulator only) -------------------------------------------

    def _start_initial_pose(self):
        place = self.get_parameter("initial_place").value
        pose = self.places.pose(place)
        self._initial = PoseWithCovarianceStamped()
        self._initial.header.frame_id = "map"
        self._initial.pose.pose.position.x = pose.x
        self._initial.pose.pose.position.y = pose.y
        self._initial.pose.pose.orientation.z, self._initial.pose.pose.orientation.w = yaw_to_quaternion(pose.yaw)
        self._initial_pub = self.create_publisher(PoseWithCovarianceStamped, "initialpose", 10)
        self._initial_until = self.get_clock().now().nanoseconds + int(
            self.get_parameter("initial_pose_seconds").value * 1e9
        )
        self._initial_timer = self.create_timer(0.5, self._publish_initial_pose, callback_group=self._group)
        self._next_state_check = 0.0

    def _publish_initial_pose(self):
        now = self.get_clock().now().nanoseconds
        if now > self._initial_until:
            self._initial_timer.cancel()
            return
        if now >= self._next_state_check:  # keep publishing until Nav2 has what it needs and is active
            self._next_state_check = now + int(2e9)
            if self._nav2_ready():
                self.get_logger().info("Nav2 is active; initial pose no longer needed")
                self._initial_timer.cancel()
                return
        self._initial.header.stamp = self.get_clock().now().to_msg()
        self._initial_pub.publish(self._initial)

    # -- action server --------------------------------------------------------------------

    def _say(self, text: str):
        self.get_logger().info(f"say: {text}")
        self.says.publish(String(data=text))

    def _on_goal(self, goal_request):
        # A stop command is always accepted, even while another command runs.
        decision = self.gate.admit(goal_request.command)
        if decision in (Admit.STOP, Admit.NOTHING_TO_STOP):
            self._stop_hit_something = decision is Admit.STOP
        if decision is Admit.BUSY:
            self.get_logger().warning("Rejected a command: another one is still running")
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    def _execute(self, goal_handle):
        command = goal_handle.request.command
        self.get_logger().info(f"Command: {command!r}")

        if is_stop(command):
            # The gate only raised a flag: the running command cancels its own Nav2 goal.
            message = "Stopping." if self._stop_hit_something else "Nothing is running."
            self.get_logger().info(f"Result: stop: {message}")
            goal_handle.succeed()
            return self._result(True, "stop", message)

        def feedback(index, count, step, status):
            msg = ExecuteCommand.Feedback()
            msg.step_index, msg.step_count, msg.step, msg.status = index, count, step, status
            goal_handle.publish_feedback(msg)

        def cancelled():
            return goal_handle.is_cancel_requested or self.gate.stop_requested

        try:
            result = handle_command(
                self.planner, command, self.robot, feedback, cancelled, ready=self._nav2_ready,
            )
        except Exception as exc:  # noqa: BLE001 - never leave a goal hanging
            self.get_logger().error(f"Unexpected error: {exc!r}")
            goal_handle.abort()
            return self._result(False, "failed", f"Unexpected error: {exc}")
        finally:
            stopped = self.gate.stop_requested
            self.gate.release()

        if result.outcome == "canceled" and stopped and not goal_handle.is_cancel_requested:
            result = RunResult(False, "canceled", "Stopped.", result.steps_completed)
        self.get_logger().info(f"Result: {result.outcome}: {result.message}")
        if result.outcome == "canceled" and goal_handle.is_cancel_requested:
            goal_handle.canceled()  # only valid once the client asked for the cancel
        elif result.success:
            goal_handle.succeed()
        else:
            goal_handle.abort()
        return self._result(result.success, result.outcome, result.message, result.steps_completed)

    @staticmethod
    def _result(success, outcome, message, steps=0):
        out = ExecuteCommand.Result()
        out.success, out.outcome, out.message, out.steps_completed = success, outcome, message, steps
        return out

    def _nav2_ready(self) -> bool:
        """True when the navigation lifecycle node is active (its action server alone proves nothing)."""
        if not self._nav2_state.service_is_ready():
            return False
        done = threading.Event()
        future = self._nav2_state.call_async(GetState.Request())
        future.add_done_callback(lambda _: done.set())
        if not done.wait(STATE_QUERY_TIMEOUT) or future.result() is None:
            return False
        return future.result().current_state.id == State.PRIMARY_STATE_ACTIVE


def main(args=None):
    rclpy.init(args=args)
    node = CommanderNode()
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
