#!/usr/bin/env bash
# End-to-end check: launch the loopback simulator and the commander, send commands, show feedback.
#   bash scripts/e2e_check.sh "go to the kitchen" "stop"
# Needs Ollama reachable (see OLLAMA_BASE_URL) and the workspace built (scripts/build.sh).
set -o pipefail
cd "$(dirname "$0")/.."
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export TURTLEBOT3_MODEL=waffle
LOG=${E2E_LOG:-/tmp/llm_commander_e2e.log}

cleanup() { pkill -f "ros2 launch llm_commander_bringup" 2>/dev/null; pkill -f commander_node 2>/dev/null; pkill -f loopback_simulator 2>/dev/null; pkill -f component_container 2>/dev/null; pkill -f /opt/ros/jazzy/lib/nav2_ 2>/dev/null; pkill -f map_server 2>/dev/null; true; }
cleanup; sleep 2

ros2 launch llm_commander_bringup sim.launch.py > "$LOG" 2>&1 &
echo "waiting for Nav2 and the commander..."
for _ in $(seq 1 60); do
  if ros2 action list 2>/dev/null | grep -q "^/execute_command$" && ros2 action list 2>/dev/null | grep -q "^/navigate_to_pose$"; then break; fi
  sleep 2
done
sleep 12   # initial pose, costmaps
ros2 action list 2>&1 | head
echo

for command in "$@"; do
  echo "=== command: $command"
  timeout 180 ros2 action send_goal --feedback /execute_command \
    llm_commander_interfaces/action/ExecuteCommand "{command: \"$command\"}" 2>&1 \
    | grep -v -E "^(Waiting for|Sending goal|Goal accepted)" | sed 's/^/    /'
  echo
done

cleanup
echo "--- commander log"
grep -E "llm_commander|Command:|Result:|say:" "$LOG" | tail -20
