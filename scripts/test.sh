#!/usr/bin/env bash
# Run every unit test inside the built ROS workspace:  bash scripts/test.sh
set -eo pipefail   # no -u: the ROS setup scripts use unset variables
cd "$(dirname "$0")/.." || exit 1
source /opt/ros/jazzy/setup.bash
source install/setup.bash
python3 -m pytest -q "$@"
