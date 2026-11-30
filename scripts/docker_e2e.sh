#!/usr/bin/env bash
# End-to-end check of the docker compose stack with the REAL model (Ollama in its own container):
# builds and starts everything, waits for the robot to report healthy, then talks to it through the
# web panel (from this machine, like a browser would) and through `ask`.
#   bash scripts/docker_e2e.sh            # leaves the stack running
#   DOWN=1 bash scripts/docker_e2e.sh     # stops it afterwards (the model volume is kept)
# The model answers on CPU inside Docker, so expect a few seconds per command.
# PYTHON picks the interpreter for the panel check (default python3; on Windows use PYTHON=python).
# Only commands the default model reliably gets right are used; the evaluation covers model quality.
cd "$(dirname "$0")/.." || exit 1
# Git Bash on Windows rewrites arguments that look like paths (/entrypoint.sh); turn that off.
export MSYS_NO_PATHCONV=1
FAILED=0
LONG="go to the office, then the living room, then the kitchen, then the dock"

pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; FAILED=1; }

# t_ask <name> <expected exit code> <expected text> <command>
t_ask() {
  local name=$1 code=$2 text=$3 command=$4 out rc
  out=$(docker compose exec -T robot /entrypoint.sh ros2 run llm_commander_executor ask "$command" 2>&1); rc=$?
  echo "--- $name (exit $rc)"; grep -v RTPS_TRANSPORT <<<"$out"
  if [ "$rc" -eq "$code" ] && grep -qF "$text" <<<"$out"; then pass "$name"; else fail "$name (wanted exit $code and '$text')"; fi
}

docker compose up --build -d || { echo "FAIL: docker compose up"; exit 1; }

echo "waiting for the model download and for the robot to report healthy..."
STATUS=""
for _ in $(seq 1 120); do
  ID=$(docker compose ps -q robot)
  [ -n "$ID" ] && STATUS=$(docker inspect --format '{{.State.Health.Status}}' "$ID" 2>/dev/null)
  [ "$STATUS" = "healthy" ] && break
  sleep 5
done
docker compose ps -a
if [ "$STATUS" != "healthy" ]; then
  echo "FAIL: robot never became healthy (status: ${STATUS:-none})"; docker compose logs --tail 40 robot; exit 1
fi

if docker compose exec -T ollama ollama list | grep -q "qwen2.5:1.5b-instruct"; then pass "model downloaded into the ollama volume"; else fail "model missing"; fi

echo "=== the web panel, from this machine"
BOUND=$(docker compose port robot 8080 | tr -d '\r')
if [ "$BOUND" = "127.0.0.1:8080" ]; then pass "panel published on localhost only"; else fail "panel published on '$BOUND'"; fi
"${PYTHON:-python3}" scripts/web_check.py --port 8080 --place office || FAILED=1

t_ask "drive with the real model"   0 "ok: Done."           "go to the kitchen"
t_ask "a plan with a wait"          0 "ok: Done."           "go to the office, wait 2 seconds, then go to the dock"
t_ask "stop with nothing running"   0 "Nothing is running." "stop"

echo "=== stop while moving"
docker compose exec -T robot /entrypoint.sh ros2 run llm_commander_executor ask "$LONG" > /tmp/docker_e2e_long.txt 2>&1 &
LONG_PID=$!
for _ in $(seq 1 90); do grep -q '\[1/4\]' /tmp/docker_e2e_long.txt && break; sleep 1; done
sleep 3
t_ask "stop is accepted mid-plan" 0 "Stopping." "stop"
wait $LONG_PID
grep -v RTPS_TRANSPORT /tmp/docker_e2e_long.txt
if grep -qF "canceled: Stopped." /tmp/docker_e2e_long.txt; then pass "the running command was canceled"; else fail "the running command was not canceled"; fi

echo "=== the robot runs as a non-root user"
USER_IN=$(docker compose exec -T robot id -un 2>/dev/null | tr -d '\r')
if [ "$USER_IN" = "robot" ]; then pass "non-root user ($USER_IN)"; else fail "runs as '$USER_IN'"; fi

[ -n "$DOWN" ] && docker compose down
echo
if [ "$FAILED" -eq 0 ]; then echo "ALL CHECKS PASSED"; else echo "SOME CHECKS FAILED"; fi
exit $FAILED
