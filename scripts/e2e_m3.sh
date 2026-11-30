#!/usr/bin/env bash
# Live check of M3 against the loopback simulator and a real model:
#   places, stop while moving, Ctrl+C cancel, busy refusal, blocked path.
# Needs Ollama reachable and the workspace built.   bash scripts/e2e_m3.sh
set -o pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export TURTLEBOT3_MODEL=waffle
OUT=/tmp/m3_out; mkdir -p $OUT

cleanup() { pkill -f "ros2 launch llm_commander_bringup" 2>/dev/null; pkill -f commander_node 2>/dev/null; pkill -f loopback_simulator 2>/dev/null; pkill -f component_container 2>/dev/null; pkill -f /opt/ros/jazzy/lib/nav2_ 2>/dev/null; pkill -f map_server 2>/dev/null; pkill -f "llm_commander_executor/ask" 2>/dev/null; true; }

start() {  # start [places_file]
  cleanup; sleep 2
  if [ -n "$1" ]; then ros2 launch llm_commander_bringup sim.launch.py places_file:="$1" > $OUT/launch.log 2>&1 &
  else ros2 launch llm_commander_bringup sim.launch.py > $OUT/launch.log 2>&1 & fi
  for _ in $(seq 1 60); do
    ros2 action list 2>/dev/null | grep -q "^/execute_command$" && ros2 action list 2>/dev/null | grep -q "^/navigate_to_pose$" && break
    sleep 2
  done
  sleep 14
}

where() { python3 "$ROOT/scripts/odom_probe.py" 2>/dev/null; }
ask() { ros2 run llm_commander_executor ask "$@"; echo "   (exit code $?)"; }

echo "################ A. every place"
start
for place in "the office" "the living room" "the kitchen" "the dock"; do
  echo "=== go to $place"; ask "go to $place"
done

echo; echo "################ B. stop while moving"
ros2 run llm_commander_executor ask "go to the kitchen, then the office, then the living room, then the dock" > $OUT/long.txt 2>&1 &
LONG=$!
sleep 14
echo "robot before stop: $(where)"
echo "=== stop"; ask "stop"
wait $LONG
echo "--- the long command ended with:"; cat $OUT/long.txt
echo "robot after stop: $(where)"

echo; echo "################ C. Ctrl+C cancels"
ros2 run llm_commander_executor ask "go to the office, then the living room, then the kitchen, then the dock" > $OUT/ctrlc.txt 2>&1 &
PID=$!
sleep 12
pkill -INT -f "llm_commander_executor/ask"
wait $PID
echo "--- output:"; cat $OUT/ctrlc.txt
echo "robot after cancel: $(where)"

echo; echo "################ D. a second command while one is running"
ros2 run llm_commander_executor ask "go to the office, then the living room, then the kitchen, then the dock" > $OUT/busy.txt 2>&1 &
BUSY=$!
sleep 12
echo "=== go to the office (should be refused)"; ask "go to the office"
echo "=== stop"; ask "stop"
wait $BUSY
echo "--- first command ended with:"; cat $OUT/busy.txt

echo; echo "################ E. places that cannot be reached"
cat > /tmp/blocked_places.yaml <<'EOF'
places:
  dock: {x: -2.0, y: -0.5}
  faraway: {x: 40.0, y: 40.0}
EOF
start /tmp/blocked_places.yaml
echo "=== go to faraway"; ask "go to faraway"
echo "=== still usable afterwards: go to the dock"; ask "go to the dock"

cleanup
echo; echo "--- commander log (last lines)"
grep -E "Command:|Result:|Rejected|say:" $OUT/launch.log | tail -12
