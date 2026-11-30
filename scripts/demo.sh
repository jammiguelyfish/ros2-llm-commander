#!/usr/bin/env bash
# A guided demo for screen recording: RViz and the simulator open, then each command waits for Enter
# so you control the timing. Needs a window system (WSLg on Windows 11 works) and Ollama with the model.
#   bash scripts/demo.sh
# Record both the RViz window and this terminal (for example with ScreenToGif).
cd "$(dirname "$0")/.."
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export TURTLEBOT3_MODEL=waffle

cleanup() {
  pkill -f "ros2 launch llm_commander_bringup" 2>/dev/null
  pkill -f commander_node 2>/dev/null
  pkill -f loopback_simulator 2>/dev/null
  pkill -f component_container 2>/dev/null; pkill -f /opt/ros/jazzy/lib/nav2_ 2>/dev/null
  pkill -f map_server 2>/dev/null
  pkill -f rviz2 2>/dev/null
  true
}
trap cleanup EXIT

ask() {
  echo
  echo "\$ ask \"$*\""
  ros2 run llm_commander_executor ask "$@" 2>&1 | grep -v RTPS_TRANSPORT
}
pause() { echo; read -r -p "[Enter] $1 " _; }

ros2 launch llm_commander_bringup sim.launch.py use_rviz:=True > /tmp/demo_launch.log 2>&1 &
echo "Starting RViz, Nav2 and the commander (about 30 s)..."
for _ in $(seq 1 90); do
  timeout 5 ros2 lifecycle get /bt_navigator 2>/dev/null | grep -q '^active' && break
  sleep 2
done
sleep 5
echo "Ready. In RViz, the robot is at the dock."

pause "a command with three steps"
ask "go to the kitchen, wait 3 seconds, then come back to the dock"

pause "turn and speak"
ask "turn left 90 degrees and say hello"

pause "something it cannot do"
ask "open the door"

pause "a long plan, stopped part-way"
ros2 run llm_commander_executor ask "go to the office, then the living room, then the kitchen, then the dock" 2>&1 \
  | grep -v RTPS_TRANSPORT &
LONG=$!
sleep 12
ask "stop"
wait $LONG

echo
echo "Demo finished. Close RViz or press Ctrl+C to exit."
read -r -p "[Enter] to shut everything down " _
