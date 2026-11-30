#!/usr/bin/env bash
# Start the simulator + commander, ask a command early and again once Nav2 is up.
#   bash scripts/diag_startup.sh [seconds_before_first_command]
cd "$(dirname "$0")/.."
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export TURTLEBOT3_MODEL=waffle
DELAY=${1:-3}
LOG=/tmp/diag_launch.log

cleanup() { pkill -f "ros2 launch llm_commander_bringup" 2>/dev/null; pkill -f commander_node 2>/dev/null; pkill -f loopback_simulator 2>/dev/null; pkill -f component_container 2>/dev/null; pkill -f /opt/ros/jazzy/lib/nav2_ 2>/dev/null; pkill -f map_server 2>/dev/null; true; }
cleanup; sleep 2
ros2 launch llm_commander_bringup sim.launch.py > $LOG 2>&1 &
# wait for the commander's action server only, not for Nav2
for _ in $(seq 1 60); do ros2 action list 2>/dev/null | grep -q "^/execute_command$" && break; sleep 1; done
sleep "$DELAY"
echo "=== early command (Nav2 is probably still starting)"
ros2 run llm_commander_executor ask "go to the kitchen" 2>&1 | grep -v RTPS_TRANSPORT
echo "=== a command that does not need navigation, same moment"
ros2 run llm_commander_executor ask "say hello" 2>&1 | grep -v RTPS_TRANSPORT
echo "=== waiting for Nav2 to become active..."
for _ in $(seq 1 90); do timeout 5 ros2 lifecycle get /bt_navigator 2>/dev/null | grep -q '^active' && break; sleep 2; done
sleep 3
echo "=== same command once Nav2 is active"
ros2 run llm_commander_executor ask "go to the kitchen" 2>&1 | grep -v RTPS_TRANSPORT
echo "--- commander log"
grep -E "llm_commander\]" $LOG | cut -c1-200 | tail -12
cleanup
