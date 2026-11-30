# shellcheck shell=bash
# Shared helpers for the scripts in this folder. Source it from the repository root:
#   source scripts/lib.sh
# No `set -o pipefail` anywhere here: `grep -q` closes a pipe early, which makes a match look like a failure.

# Everything the simulator launch can leave behind, matched against full command lines.
STACK_PATTERNS=(
  "ros2 launch llm_commander_bringup"
  "llm_commander_executor/ask"
  commander_node
  loopback_simulator
  component_container
  /opt/ros/jazzy/lib/nav2_
  map_server
  rviz2
)

_stack_running() {
  local p
  for p in "${STACK_PATTERNS[@]}"; do pgrep -f "$p" > /dev/null && return 0; done
  return 1
}

# stop_stack: stop the simulator, Nav2, the commander and RViz. Asks politely first, waits up to
# 5 s, then force-kills what is left. A leftover simulator would publish a second robot pose into
# the next run (seen in practice: loopback_simulator sometimes ignores the first SIGTERM).
stop_stack() {
  local p
  for p in "${STACK_PATTERNS[@]}"; do pkill -f "$p" 2> /dev/null; done
  for _ in $(seq 1 10); do
    _stack_running || return 0
    sleep 0.5
  done
  for p in "${STACK_PATTERNS[@]}"; do pkill -9 -f "$p" 2> /dev/null; done
  sleep 0.5
  ! _stack_running || echo "warning: some simulator processes did not stop" >&2
  return 0
}

# wait_ready <launch log> [tries]: wait until Nav2's navigator is active and the commander's action
# exists (default 60 tries). Returns 1 at once if the log shows that Nav2's bringup failed.
# Output is captured in variables, never piped into grep -q. Each ros2 CLI call gets 15 s: on a
# loaded WSL machine one call took 9-10 s, so a shorter limit could never succeed.
wait_ready() {
  local log=$1 tries=${2:-60} state actions
  for _ in $(seq 1 "$tries"); do
    if grep -qF "Failed to change state for node" "$log" 2> /dev/null; then return 1; fi
    state=$(timeout 15 ros2 lifecycle get /bt_navigator 2> /dev/null)
    actions=$(timeout 15 ros2 action list 2> /dev/null)
    if [[ $state == active* && $actions == *"/execute_command"* ]]; then return 0; fi
    sleep 2
  done
  return 1
}

# start_stack <launch log> [launch arguments...]: start the simulator, Nav2, the commander and the
# web panel, and wait until they are ready. Tries up to 3 times: on a loaded machine Nav2's bringup
# sometimes stops because the local costmap gave up waiting for the robot's transform ("Failed to
# change state for node: controller_server"), and a fresh start has always worked.
start_stack() {
  local log=$1 attempt
  shift
  for attempt in 1 2 3; do
    echo "starting the simulator (attempt $attempt)..."
    ros2 launch llm_commander_bringup sim.launch.py "$@" > "$log" 2>&1 &
    if wait_ready "$log"; then
      sleep 3
      return 0
    fi
    echo "Nav2 did not become active; log tail:"
    grep -v RTPS_TRANSPORT "$log" | tail -8
    stop_stack
    sleep 2
  done
  echo "Nav2 did not become active after 3 attempts" >&2
  return 1
}
