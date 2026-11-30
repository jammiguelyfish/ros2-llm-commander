#!/usr/bin/env bash
# Run a short, real demo (real model, simulated robot) and record it for scripts/make_replay_gif.py:
# the robot's pose over time, and what `ask` printed, with timestamps.
#   bash scripts/record_demo.sh [output_dir]        default: docs/demo_run
# Needs the built workspace and Ollama with the model. No GUI and no screen capture.
cd "$(dirname "$0")/.."
OUT=${1:-docs/demo_run}
mkdir -p "$OUT"
EV="$OUT/events.tsv"
: > "$EV"
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export TURTLEBOT3_MODEL=waffle
LONG="go to the office, then the living room, then the kitchen, then the dock"

cleanup() {
  [ -n "$REC" ] && kill -INT "$REC" 2>/dev/null
  pkill -f "ros2 launch llm_commander_bringup" 2>/dev/null
  pkill -f commander_node 2>/dev/null
  pkill -f loopback_simulator 2>/dev/null
  pkill -f component_container 2>/dev/null; pkill -f /opt/ros/jazzy/lib/nav2_ 2>/dev/null
  pkill -f map_server 2>/dev/null
  true
}
trap cleanup EXIT

log_cmd() { printf '%s\tcmd\t%s\n' "$(date +%s.%N)" "$1" >> "$EV"; }
log_out() { while IFS= read -r line; do printf '%s\tout\t%s\n' "$(date +%s.%N)" "$line" >> "$EV"; done; }
ask_logged() {
  log_cmd "$1"
  ros2 run llm_commander_executor ask "$1" 2>&1 | grep --line-buffered -v -e RTPS_TRANSPORT -e '\[ros2run\]' | log_out
}

ros2 launch llm_commander_bringup sim.launch.py > /tmp/record_demo_launch.log 2>&1 &   # not in OUT: it names the user and host
echo "waiting for Nav2..."
for _ in $(seq 1 90); do
  state=$(timeout 5 ros2 lifecycle get /bt_navigator 2>/dev/null)
  [[ $state == *active* ]] && break
  sleep 2
done
sleep 4

python3 scripts/record_run.py --out "$OUT/poses.csv" &
REC=$!
sleep 3

ask_logged "go to the kitchen, wait 3 seconds, then come back to the dock"
sleep 2
ask_logged "turn left 90 degrees and say hello"
sleep 2
ask_logged "open the door"
sleep 2

log_cmd "$LONG"
( ros2 run llm_commander_executor ask "$LONG" 2>&1 | grep --line-buffered -v -e RTPS_TRANSPORT -e '\[ros2run\]' | log_out ) &
LONG_PID=$!
for _ in $(seq 1 120); do grep -q '\[2/4\]' "$EV" && break; sleep 1; done
sleep 3
ask_logged "stop"
wait $LONG_PID
sleep 3
echo "recorded $(wc -l < "$OUT/poses.csv") poses and $(wc -l < "$EV") events in $OUT"
