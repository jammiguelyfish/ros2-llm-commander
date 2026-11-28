"""``ros2 run llm_commander_executor ask "go to the kitchen"``: send a command and watch it run."""
from __future__ import annotations

import argparse
import signal
import sys

# Exit codes
SUCCESS = 0
NOT_DONE = 1      # refused, asked a question, failed, canceled...
NO_SERVER = 2     # the commander is not running
INTERRUPTED = 130 # Ctrl+C before the robot accepted the command


def format_feedback(index: int, count: int, step: str, status: str) -> str | None:
    """One line for a feedback message, or ``None`` for ones not worth printing."""
    if index == 0:
        return "planning..."
    if status == "running":
        return f"[{index}/{count}] {step}"
    if status == "failed":
        return f"[{index}/{count}] {step}: FAILED"
    if status == "canceled":
        return f"[{index}/{count}] {step}: canceled"
    return None


def format_result(success: bool, outcome: str, message: str, steps_completed: int) -> str:
    if outcome == "clarify":
        return f"Question: {message}"
    label = "ok" if success else outcome
    return f"{label}: {message}"


def exit_code(success: bool) -> int:
    return SUCCESS if success else NOT_DONE


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ask", description="Send a plain-English command to the robot.")
    parser.add_argument("command", nargs="+", help="what to do, e.g. go to the kitchen and wait 5 seconds")
    parser.add_argument("--wait", type=float, default=10.0, help="seconds to wait for the commander to start (default 10)")
    args = parser.parse_args(argv)
    command = " ".join(args.command)

    import rclpy
    from llm_commander_interfaces.action import ExecuteCommand
    from rclpy.action import ActionClient

    # Keep Ctrl+C as a Python KeyboardInterrupt: rclpy's own handler would shut the context down
    # before the cancel request could be sent.
    rclpy.init(args=None, signal_handler_options=rclpy.signals.SignalHandlerOptions.NO)
    # Treat SIGTERM like Ctrl+C, and make Ctrl+C work even when this was started in the background
    # (shells start background jobs with SIGINT ignored).
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, _interrupt)
    node = rclpy.create_node("ask")
    client = ActionClient(node, ExecuteCommand, "execute_command")
    try:
        try:
            ready = _server_ready(client, args.wait)
        except KeyboardInterrupt:
            return INTERRUPTED
        if not ready:
            print("The commander is not running. Start it with:  ros2 launch llm_commander_bringup sim.launch.py", file=sys.stderr)
            return NO_SERVER

        def on_feedback(message):
            fb = message.feedback
            line = format_feedback(fb.step_index, fb.step_count, fb.step, fb.status)
            if line:
                print(line, flush=True)

        send = client.send_goal_async(ExecuteCommand.Goal(command=command), feedback_callback=on_feedback)
        try:
            goal_handle = _wait(node, send)
        except KeyboardInterrupt:  # interrupted before the robot accepted the command
            return INTERRUPTED
        if goal_handle is None or not goal_handle.accepted:
            print("The robot is busy with another command. Say 'stop' first, or wait.", file=sys.stderr)
            return NOT_DONE

        result_future = goal_handle.get_result_async()
        try:
            wrapped = _wait(node, result_future)
        except KeyboardInterrupt:  # Ctrl+C: cancel the goal, then report how it ended
            print("canceling...", flush=True)
            _wait(node, goal_handle.cancel_goal_async())
            wrapped = _wait(node, result_future)
        if wrapped is None:
            return NOT_DONE
        r = wrapped.result
        print(format_result(r.success, r.outcome, r.message, r.steps_completed))
        return exit_code(r.success)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def _wait(node, future):
    """Wait for ``future`` in short slices: Python only runs signal handlers between native calls,
    so one long blocking wait would ignore Ctrl+C until the next message arrived."""
    import rclpy

    while not future.done():
        rclpy.spin_once(node, timeout_sec=0.1)
    return future.result()


def _server_ready(client, seconds: float) -> bool:
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if client.wait_for_server(timeout_sec=0.2):
            return True
    return False


if __name__ == "__main__":
    sys.exit(main())
