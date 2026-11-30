#!/usr/bin/env bash
# End-to-end check: launch the loopback simulator and the commander, send commands, show feedback.
#   bash scripts/e2e_check.sh "go to the kitchen" "stop"
# Needs Ollama reachable (see OLLAMA_BASE_URL) and the workspace built (scripts/build.sh).
# No `set -o pipefail`: `grep -q` closes a pipe early, which would make a successful match look like a failure.
cd "$(dirname "$0")/.." || exit 1
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export TURTLEBOT3_MODEL=waffle
LOG=${E2E_LOG:-/tmp/llm_commander_e2e.log}

source scripts/lib.sh
cleanup() { stop_stack; }

cleanup; sleep 2

start_stack "$LOG" || { cleanup; exit 1; }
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
