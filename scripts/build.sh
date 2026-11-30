#!/usr/bin/env bash
# Build all packages. Run inside Ubuntu 24.04 with ROS 2 Jazzy installed:  bash scripts/build.sh
set -eo pipefail   # no -u: the ROS setup scripts use unset variables
cd "$(dirname "$0")/.." || exit 1
source /opt/ros/jazzy/setup.bash
colcon build "$@"
