import pytest

from llm_commander_executor.ask import NOT_DONE, SUCCESS, exit_code, format_feedback, format_result


@pytest.mark.parametrize("args,expected", [
    ((0, 0, "planning", "planning"), "planning..."),
    ((2, 3, "go to kitchen", "running"), "[2/3] go to kitchen"),
    ((2, 3, "go to kitchen", "done"), None),
    ((1, 1, "go to dock", "failed"), "[1/1] go to dock: FAILED"),
    ((1, 2, "wait 5 s", "canceled"), "[1/2] wait 5 s: canceled"),
])
def test_feedback_lines(args, expected):
    assert format_feedback(*args) == expected


@pytest.mark.parametrize("args,expected", [
    ((True, "done", "Done.", 3), "ok: Done."),
    ((True, "stop", "Stopping.", 0), "ok: Stopping."),
    ((False, "refused", "I can't open doors.", 0), "refused: I can't open doors."),
    ((False, "clarify", "Which room?", 0), "Question: Which room?"),
    ((False, "failed", "Step 1 (go to kitchen) failed: no path", 0), "failed: Step 1 (go to kitchen) failed: no path"),
    ((False, "canceled", "Stopped.", 1), "canceled: Stopped."),
])
def test_result_lines(args, expected):
    assert format_result(*args) == expected


def test_exit_codes():
    assert exit_code(True) == SUCCESS == 0
    assert exit_code(False) == NOT_DONE == 1
