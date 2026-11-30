"""Record the robot's pose in the map frame to a CSV while something else drives it.

    python3 scripts/record_run.py --out poses.csv      # stop with Ctrl+C

Columns: epoch seconds, x, y, yaw (metres, radians, map frame). Used by scripts/record_demo.sh.
"""
from __future__ import annotations

import argparse
import csv
import math
import time


def yaw_of(q) -> float:
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--hz", type=float, default=10.0)
    parser.add_argument("--frame", default="base_footprint")
    args = parser.parse_args(argv)

    import rclpy
    from rclpy.node import Node
    from rclpy.time import Time
    from tf2_ros import Buffer, TransformListener

    rclpy.init()
    node = Node("pose_recorder")
    buffer = Buffer()
    TransformListener(buffer, node)
    with open(args.out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["t", "x", "y", "yaw"])

        def sample():
            try:
                tf = buffer.lookup_transform("map", args.frame, Time())
            except Exception:  # noqa: BLE001 - not available yet, try again next tick
                return
            p, q = tf.transform.translation, tf.transform.rotation
            writer.writerow([f"{time.time():.3f}", f"{p.x:.4f}", f"{p.y:.4f}", f"{yaw_of(q):.4f}"])
            handle.flush()

        node.create_timer(1.0 / args.hz, sample)
        try:
            rclpy.spin(node)
        except KeyboardInterrupt:
            pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
