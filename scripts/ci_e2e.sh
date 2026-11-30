#!/usr/bin/env bash
# End-to-end check with no language model: a fake Ollama, the Nav2 loopback simulator, the commander
# and the `ask` tool, all running together. Used by CI, and works locally after scripts/build.sh:
#   bash scripts/ci_e2e.sh
# Inside the Docker image the workspace lives elsewhere; point at it with WS_SETUP:
#   docker run --rm -v "$PWD:/repo" -w /repo -e WS_SETUP=/ws/install/setup.bash ros2-llm-commander bash scripts/ci_e2e.sh
# Exits 0 only if every check passes.
# No `set -o pipefail`: `grep -q` closes a pipe early, which would make a successful match look like a failure.
cd "$(dirname "$0")/.."
source /opt/ros/jazzy/setup.bash
source "${WS_SETUP:-install/setup.bash}"
export TURTLEBOT3_MODEL=waffle
OUT=${CI_E2E_DIR:-/tmp/ci_e2e}
mkdir -p "$OUT"
FAILED=0
LONG="go to the office, then the living room, then the kitchen, then the dock"

pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; FAILED=1; }

cleanup() {
  [ -n "$FAKE" ] && kill "$FAKE" 2>/dev/null
  pkill -f "ros2 launch llm_commander_bringup" 2>/dev/null
  pkill -f commander_node 2>/dev/null
  pkill -f loopback_simulator 2>/dev/null
  pkill -f component_container 2>/dev/null; pkill -f /opt/ros/jazzy/lib/nav2_ 2>/dev/null
  pkill -f map_server 2>/dev/null
  true
}
trap cleanup EXIT

# t_ask <name> <expected exit code> <expected text> <command words...>
t_ask() {
  local name=$1 code=$2 text=$3; shift 3
  local out rc
  out=$(ros2 run llm_commander_executor ask "$@" 2>&1); rc=$?
  echo "--- $name (exit $rc)"; echo "$out"
  if [ "$rc" -eq "$code" ] && grep -qF "$text" <<<"$out"; then pass "$name"; else fail "$name (wanted exit $code and '$text')"; fi
}

# wait_for <file> <text> <seconds>: wait until the text shows up in the file
wait_for() {
  for _ in $(seq 1 "$3"); do grep -qF "$2" "$1" 2>/dev/null && return 0; sleep 1; done
  return 1
}

PORT=${FAKE_OLLAMA_PORT:-11434}   # change it if a real Ollama already uses 11434
export OLLAMA_BASE_URL=http://127.0.0.1:$PORT
python3 scripts/fake_ollama.py --port "$PORT" > "$OUT/fake_ollama.log" 2>&1 &
FAKE=$!

# Start the simulator and wait for Nav2. If it has not come up after about two minutes, start over:
# a slow or stuck start on a busy CI machine should not fail the build by itself.
READY=0
for attempt in 1 2 3; do
  echo "starting the simulator (attempt $attempt)..."
  ros2 launch llm_commander_bringup sim.launch.py > "$OUT/launch.log" 2>&1 &
  for _ in $(seq 1 60); do
    state=$(timeout 5 ros2 lifecycle get /bt_navigator 2>/dev/null)
    actions=$(timeout 10 ros2 action list 2>/dev/null)
    if [[ $state == active* && $actions == *"/execute_command"* ]]; then READY=1; break; fi
    sleep 2
  done
  [ "$READY" -eq 1 ] && break
  echo "Nav2 did not become active; log tail:"; tail -15 "$OUT/launch.log"
  pkill -f "ros2 launch llm_commander_bringup" 2>/dev/null; pkill -f commander_node 2>/dev/null
  pkill -f loopback_simulator 2>/dev/null; pkill -f /opt/ros/jazzy/lib/nav2_ 2>/dev/null; pkill -f map_server 2>/dev/null
  sleep 5
done
if [ "$READY" -ne 1 ]; then echo "FAIL: Nav2 did not become active after 3 attempts"; exit 1; fi
sleep 3

# The ros2 CLI is occasionally slow to discover a node on a loaded machine, so try a few times.
timeout_param=""
for _ in 1 2 3; do
  timeout_param=$(timeout 20 ros2 param get /bt_navigator default_server_timeout 2>/dev/null)
  [[ $timeout_param == *"value is:"* ]] && break
  sleep 3
done
if [[ $timeout_param == *"value is: 500"* ]]; then pass "Nav2 server timeout raised by the launch file"; else fail "Nav2 server timeout not applied (got: '${timeout_param:-no answer}')"; fi

t_ask "drive to one place"        0 "ok: Done."           go to the kitchen
t_ask "plan with a wait"          0 "[2/3] wait 2 s"      go to the office, wait 2 seconds, then go to the dock
t_ask "speak"                     0 "ok: Done."           say hello
t_ask "turn and drive"            0 "ok: Done."           turn left 90 degrees and go to the dock
t_ask "refuse what it cannot do"  1 "refused:"            open the door
t_ask "stop with nothing running" 0 "Nothing is running." stop

echo "=== stop while moving"
ros2 run llm_commander_executor ask $LONG > "$OUT/long.txt" 2>&1 &
LONG_PID=$!
if wait_for "$OUT/long.txt" "[1/4]" 90; then
  sleep 3
  t_ask "stop is accepted mid-plan" 0 "Stopping." stop
  wait $LONG_PID; rc=$?
  cat "$OUT/long.txt"
  if [ "$rc" -eq 1 ] && grep -qF "canceled: Stopped." "$OUT/long.txt"; then pass "the running command was canceled"; else fail "the running command was not canceled (exit $rc)"; fi
else
  kill $LONG_PID 2>/dev/null; fail "the long command never started"; cat "$OUT/long.txt"
fi

echo "=== a second command while one runs"
ros2 run llm_commander_executor ask $LONG > "$OUT/long2.txt" 2>&1 &
LONG_PID=$!
if wait_for "$OUT/long2.txt" "[1/4]" 90; then
  t_ask "second command is refused" 1 "busy" go to the dock
  ros2 run llm_commander_executor ask stop > /dev/null 2>&1
  wait $LONG_PID
else
  kill $LONG_PID 2>/dev/null; fail "the long command never started"; cat "$OUT/long2.txt"
fi

echo
if [ "$FAILED" -eq 0 ]; then echo "ALL CHECKS PASSED"; else echo "SOME CHECKS FAILED"; echo "--- launch log (tail)"; tail -30 "$OUT/launch.log"; fi
exit $FAILED
