"""ROS 2 node: the ``execute_command`` action server.

Send it a sentence; it plans with the local model, checks the plan, and drives Nav2.
"""
from __future__ import annotations

import threading

import rclpy
from geometry_msgs.msg import PoseWithCovarianceStamped
from llm_commander_interfaces.action import ExecuteCommand
from nav2_simple_commander.robot_navigator import BasicNavigator
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from std_msgs.msg import String

from llm_commander_planner import OllamaClient, Planner

from .commander import handle_command
from .nav2_robot import Nav2Robot, yaw_to_quaternion
from .places import load_places

NAV2_READY_TIMEOUT = 5.0


class CommanderNode(Node):
    def __init__(self):
        super().__init__("llm_commander")
        self.declare_parameter("places_file", "")
        self.declare_parameter("model", "")
        self.declare_parameter("ollama_url", "")
        self.declare_parameter("publish_initial_pose", False)  # the loopback simulator has no AMCL
        self.declare_parameter("initial_place", "dock")
        self.declare_parameter("initial_pose_seconds", 40.0)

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
        self._busy = threading.Lock()

        group = ReentrantCallbackGroup()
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
        self._initial_timer = self.create_timer(0.5, self._publish_initial_pose)

    def _publish_initial_pose(self):
        if self.get_clock().now().nanoseconds > self._initial_until:
            self._initial_timer.cancel()
            return
        self._initial.header.stamp = self.get_clock().now().to_msg()
        self._initial_pub.publish(self._initial)

    # -- action server --------------------------------------------------------------------

    def _say(self, text: str):
        self.get_logger().info(f"say: {text}")
        self.says.publish(String(data=text))

    def _on_goal(self, goal_request):
        if not self._busy.acquire(blocking=False):
            self.get_logger().warning("Rejected a command: another one is still running")
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    def _execute(self, goal_handle):
        command = goal_handle.request.command
        self.get_logger().info(f"Command: {command!r}")

        def feedback(index, count, step, status):
            msg = ExecuteCommand.Feedback()
            msg.step_index, msg.step_count, msg.step, msg.status = index, count, step, status
            goal_handle.publish_feedback(msg)

        try:
            result = handle_command(
                self.planner, command, self.robot, feedback, lambda: goal_handle.is_cancel_requested,
                ready=self._nav2_ready,
            )
        except Exception as exc:  # noqa: BLE001 - never leave a goal hanging
            self.get_logger().error(f"Unexpected error: {exc!r}")
            goal_handle.abort()
            return self._result(False, "failed", f"Unexpected error: {exc}")
        finally:
            self._busy.release()

        self.get_logger().info(f"Result: {result.outcome}: {result.message}")
        if result.outcome == "canceled":
            goal_handle.canceled()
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
        client = getattr(self.navigator, "nav_to_pose_client", None)
        return client is None or client.wait_for_server(timeout_sec=NAV2_READY_TIMEOUT)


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
