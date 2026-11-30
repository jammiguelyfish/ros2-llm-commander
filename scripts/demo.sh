#!/usr/bin/env bash
# A guided demo for screen recording: RViz and the simulator open, then each command waits for Enter
# so you control the timing. Needs a window system (WSLg on Windows 11 works) and Ollama with the model.
#   bash scripts/demo.sh
# Record both the RViz window and this terminal (for example with ScreenToGif).
# DEMO_AUTO=1 runs straight through without waiting for Enter, and exits non-zero if a step goes wrong.
cd "$(dirname "$0")/.." || exit 1
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export TURTLEBOT3_MODEL=waffle

source scripts/lib.sh

cleanup() { stop_stack; }
trap cleanup EXIT

AUTO=${DEMO_AUTO:-0}
FAILED=0
# ask <expected exit code> <command words...>
ask() {
  local want=$1 out rc; shift
  echo
  echo "\$ ask \"$*\""
  out=$(ros2 run llm_commander_executor ask "$@" 2>&1); rc=$?
  grep -v RTPS_TRANSPORT <<<"$out"
  if [ "$rc" -ne "$want" ]; then echo "!! expected exit $want, got $rc"; return 1; fi
}
pause() { echo; if [ "$AUTO" = 1 ]; then echo "-- $1"; sleep 1; else read -r -p "[Enter] $1 " _; fi; }

ros2 launch llm_commander_bringup sim.launch.py use_rviz:=True > /tmp/demo_launch.log 2>&1 &
echo "Starting RViz, Nav2 and the commander (about 30 s)..."
# Wait for the commander's own "Nav2 is active" log line. Polling `ros2 lifecycle get` does not work
# here: with RViz running, each CLI call took 9-10 s in WSL, so a short per-call timeout never succeeded.
READY=0
for _ in $(seq 1 180); do
  if grep -qF "Nav2 is active" /tmp/demo_launch.log 2>/dev/null; then READY=1; break; fi
  sleep 1
done
if [ "$READY" -ne 1 ]; then echo "Nav2 did not become active; see /tmp/demo_launch.log"; exit 1; fi
sleep 5
if pgrep -x rviz2 > /dev/null; then echo "Ready. In RViz, the robot is at the dock."; else echo "RViz is not running (no display?); see /tmp/demo_launch.log"; FAILED=1; fi

pause "a command with three steps"
ask 0 "go to the kitchen, wait 3 seconds, then come back to the dock" || FAILED=1

pause "turn and speak"
ask 0 "turn left 90 degrees and say hello" || FAILED=1

pause "something it cannot do"
ask 1 "open the door" || FAILED=1

pause "a long plan, stopped part-way"
ask 1 "go to the office, then the living room, then the kitchen, then the dock" &
LONG=$!
sleep 12
ask 0 "stop" || FAILED=1
wait $LONG || FAILED=1

echo
if [ "$FAILED" -ne 0 ]; then echo "Demo finished with problems (see above)."; else echo "Demo finished."; fi
if [ "$AUTO" != 1 ]; then read -r -p "[Enter] to shut everything down " _; fi
exit "$FAILED"
