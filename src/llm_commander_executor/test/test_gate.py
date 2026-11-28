import threading

from llm_commander_executor.gate import Admit, CommandGate
from llm_commander_planner import is_stop


def gate():
    return CommandGate(is_stop)


def test_a_command_runs_when_nothing_else_is():
    g = gate()
    assert g.admit("go to the kitchen") is Admit.RUN and g.busy
    g.release()
    assert not g.busy


def test_a_second_command_is_refused_while_one_runs():
    g = gate()
    g.admit("go to the kitchen")
    assert g.admit("go to the dock") is Admit.BUSY
    g.release()
    assert g.admit("go to the dock") is Admit.RUN


def test_a_refused_command_does_not_disturb_the_running_one():
    g = gate()
    g.admit("go to the kitchen")
    g.admit("go to the dock")  # BUSY
    assert g.busy and not g.stop_requested


def test_stop_is_let_through_while_busy_and_raises_the_flag():
    g = gate()
    g.admit("go to the kitchen")
    assert not g.stop_requested
    assert g.admit("STOP!") is Admit.STOP
    assert g.stop_requested


def test_stop_with_nothing_running_does_nothing():
    g = gate()
    assert g.admit("stop") is Admit.NOTHING_TO_STOP
    assert not g.stop_requested and not g.busy


def test_a_stop_flag_from_before_does_not_cancel_the_next_command():
    g = gate()
    g.admit("go to the kitchen")
    g.admit("stop")
    assert g.stop_requested
    g.release()
    assert g.admit("go to the dock") is Admit.RUN
    assert not g.stop_requested


def test_stop_by_the_kitchen_is_a_normal_command_not_a_stop():
    g = gate()
    assert g.admit("stop by the kitchen") is Admit.RUN
    assert g.admit("stop by the dock") is Admit.BUSY


def test_only_one_of_many_simultaneous_commands_runs():
    g = gate()
    results = []
    barrier = threading.Barrier(8)

    def attempt():
        barrier.wait()
        results.append(g.admit("go to the kitchen"))

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(Admit.RUN) == 1 and results.count(Admit.BUSY) == 7
