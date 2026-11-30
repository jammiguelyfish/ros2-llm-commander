"""ROS 2 node behind the web panel.

It listens to the map, the robot's position (TF), Nav2's planned path and what the robot says, and
it sends commands to the ``execute_command`` action like ``ask`` does. It never talks to Nav2 or the
model directly: the panel is just another client of the commander, with the same rules.
"""
from __future__ import annotations

import queue
import time
from functools import partial

import rclpy
from llm_commander_interfaces.action import ExecuteCommand
from nav_msgs.msg import OccupancyGrid, Path
from rclpy.action import ActionClient
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.time import Time
from std_msgs.msg import String
from tf2_ros import Buffer, TransformException, TransformListener

from llm_commander_executor.places import load_places

from .geometry import downsample, moved, yaw_from_quaternion
from .hub import Hub
from .mapimage import known_bounds, occupancy_to_png
from .server import NotReady, PanelServer

BUSY_MESSAGE = "The robot is busy with another command. Say 'stop' first, or wait."
POSE_HEARTBEAT = 1.0  # send the pose at least this often, even when the robot stands still


class WebPanelNode(Node):
    def __init__(self):
        super().__init__("llm_commander_web")
        self.declare_parameter("places_file", "")
        self.declare_parameter("host", "127.0.0.1")
        self.declare_parameter("port", 8080)
        self.declare_parameter("allowed_hosts", "")  # comma-separated, for opening the panel from another machine
        self.declare_parameter("pose_rate", 10.0)
        self.declare_parameter("map_frame", "map")
        self.declare_parameter("robot_frame", "base_footprint")

        places_file = self.get_parameter("places_file").value
        places = []
        if places_file:
            book = load_places(places_file)
            places = [{"name": name, "x": p.x, "y": p.y, "aliases": list(book.aliases.get(name, ()))}
                      for name, p in book.poses.items()]
        self.hub = Hub(places)
        self._map_frame = self.get_parameter("map_frame").value
        self._robot_frame = self.get_parameter("robot_frame").value
        self._last_pose: dict[str, float] | None = None
        self._last_pose_sent = 0.0
        self._outbox: queue.Queue[tuple[int, str]] = queue.Queue()

        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(OccupancyGrid, "map", self._on_map, latched)
        self.create_subscription(Path, "plan", self._on_plan, 10)
        self.create_subscription(String, "robot_says", self._on_say, 10)
        self._tf = Buffer()
        self._tf_listener = TransformListener(self._tf, self)
        self._client = ActionClient(self, ExecuteCommand, "execute_command")

        self.create_timer(1.0 / max(1.0, float(self.get_parameter("pose_rate").value)), self._update_pose)
        self.create_timer(0.5, self._update_ready)
        self.create_timer(0.05, self._send_pending)

        host = self.get_parameter("host").value
        allowed = [h.strip() for h in self.get_parameter("allowed_hosts").value.split(",") if h.strip()]
        self.server = PanelServer(self.hub, self.submit, host=host, port=int(self.get_parameter("port").value),
                                  allowed_hosts=allowed)
        self.server.start()
        shown = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host
        self.get_logger().info(f"Web panel: http://{shown}:{self.server.port}")

    # ---- called from the HTTP server's threads ---------------------------------------------

    def submit(self, command: str) -> int:
        """Queue a command for the ROS thread to send. Raises :class:`NotReady` without a commander."""
        if not self.hub.ready:
            raise NotReady
        command_id = self.hub.new_command_id()
        self.hub.log("command", id=command_id, text=command)
        self._outbox.put((command_id, command))
        return command_id

    # ---- ROS callbacks (all on the executor's thread) --------------------------------------

    def _on_map(self, msg: OccupancyGrid):
        info = msg.info
        png = occupancy_to_png(info.width, info.height, msg.data)
        self.hub.set_map(info.width, info.height, info.resolution,
                         (info.origin.position.x, info.origin.position.y), png,
                         known_bounds(info.width, info.height, msg.data))
        self.get_logger().info(f"Map received: {info.width}x{info.height} at {info.resolution} m per cell")

    def _on_plan(self, msg: Path):
        self.hub.set_path(downsample([(p.pose.position.x, p.pose.position.y) for p in msg.poses]))

    def _on_say(self, msg: String):
        self.hub.log("say", text=msg.data)

    def _update_pose(self):
        try:
            t = self._tf.lookup_transform(self._map_frame, self._robot_frame, Time())
        except TransformException:
            return
        x, y = t.transform.translation.x, t.transform.translation.y
        q = t.transform.rotation
        yaw = yaw_from_quaternion(q.x, q.y, q.z, q.w)
        now = time.monotonic()
        if moved(self._last_pose, x, y, yaw) or now - self._last_pose_sent >= POSE_HEARTBEAT:
            self._last_pose = {"x": x, "y": y, "yaw": yaw}
            self._last_pose_sent = now
            self.hub.set_pose(round(x, 3), round(y, 3), round(yaw, 4))

    def _update_ready(self):
        self.hub.set_ready(self._client.server_is_ready())

    def _send_pending(self):
        while True:
            try:
                command_id, command = self._outbox.get_nowait()
            except queue.Empty:
                return
            future = self._client.send_goal_async(ExecuteCommand.Goal(command=command),
                                                  feedback_callback=partial(self._on_feedback, command_id))
            future.add_done_callback(partial(self._on_goal_response, command_id))

    def _on_feedback(self, command_id: int, message):
        fb = message.feedback
        self.hub.log("feedback", id=command_id, index=fb.step_index, count=fb.step_count,
                     step=fb.step, status=fb.status)

    def _on_goal_response(self, command_id: int, future):
        handle = future.result()
        if handle is None or not handle.accepted:
            self.hub.log("result", id=command_id, success=False, outcome="busy", message=BUSY_MESSAGE)
            return
        handle.get_result_async().add_done_callback(partial(self._on_result, command_id))

    def _on_result(self, command_id: int, future):
        self.hub.set_path([])  # the plan is over, so its path no longer means anything
        wrapped = future.result()
        if wrapped is None:
            self.hub.log("result", id=command_id, success=False, outcome="failed", message="No result came back.")
            return
        r = wrapped.result
        self.hub.log("result", id=command_id, success=r.success, outcome=r.outcome, message=r.message)

    def destroy_node(self):
        self.server.stop()
        return super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = WebPanelNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
