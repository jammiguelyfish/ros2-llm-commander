#!/usr/bin/env bash
# Load ROS and the built workspace, then run whatever was asked for.
set -e
source /opt/ros/jazzy/setup.bash
source /ws/install/setup.bash
exec "$@"
