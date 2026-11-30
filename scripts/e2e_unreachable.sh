#!/usr/bin/env bash
# Live check: a place Nav2 cannot reach is reported in plain words, and the robot stays usable.
#   bash scripts/e2e_unreachable.sh
cd "$(dirname "$0")/.."
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export TURTLEBOT3_MODEL=waffle

cleanup() { pkill -f "ros2 launch llm_commander_bringup" 2>/dev/null; pkill -f commander_node 2>/dev/null; pkill -f loopback_simulator 2>/dev/null; pkill -f component_container 2>/dev/null; pkill -f /opt/ros/jazzy/lib/nav2_ 2>/dev/null; pkill -f map_server 2>/dev/null; true; }
cleanup; sleep 2
cat > /tmp/unreachable_places.yaml <<'EOF'
places:
  dock: {x: -2.0, y: -0.5}
  faraway: {x: 40.0, y: 40.0}
EOF
ros2 launch llm_commander_bringup sim.launch.py places_file:=/tmp/unreachable_places.yaml > /tmp/unreachable_launch.log 2>&1 &
for _ in $(seq 1 90); do timeout 5 ros2 lifecycle get /bt_navigator 2>/dev/null | grep -q '^active' && break; sleep 2; done
sleep 3
echo "=== go to faraway"; ros2 run llm_commander_executor ask "go to faraway" 2>&1 | grep -v RTPS_TRANSPORT
echo "=== go to the dock"; ros2 run llm_commander_executor ask "go to the dock" 2>&1 | grep -v RTPS_TRANSPORT
cleanup
