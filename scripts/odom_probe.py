"""Count /odom messages for 3 seconds and print the last position. Used by the end-to-end scripts.

While the robot moves there are messages; once it has really stopped there are none (or none that change).
"""
import sys

import rclpy
from nav_msgs.msg import Odometry
from rclpy.qos import qos_profile_sensor_data


def main():
    rclpy.init()
    node = rclpy.create_node("odom_probe")
    seen = []
    node.create_subscription(Odometry, "/odom", lambda m: seen.append(m.pose.pose.position), qos_profile_sensor_data)
    end = node.get_clock().now().nanoseconds + 3_000_000_000
    while node.get_clock().now().nanoseconds < end:
        rclpy.spin_once(node, timeout_sec=0.1)
    if seen:
        moved = ((seen[-1].x - seen[0].x) ** 2 + (seen[-1].y - seen[0].y) ** 2) ** 0.5
        print(f"{len(seen)} odom msgs in 3 s, moved {moved:.2f} m, last x={seen[-1].x:.2f} y={seen[-1].y:.2f}")
    else:
        print("0 odom msgs in 3 s (robot idle)")
    rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
