"""The evaluation's ground truth must itself be correct, and its scoring must behave."""
import importlib.util
import sys
from pathlib import Path

import pytest

from llm_commander_planner import Outcome, Planner, PlannerUnavailable, Step, is_stop, validate
from llm_commander_planner.planner import GIVE_UP
from llm_commander_planner.testing import ScriptedClient, nav, plan_json

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("evaluate_script", ROOT / "eval" / "evaluate.py")
ev = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ev  # dataclasses look the module up here
spec.loader.exec_module(ev)

WORLD, CASES = ev.load_dataset()
KINDS = {"plan", "refuse", "clarify", "stop"}


def model_style(step):
    """A dataset step written the way the model is asked to write it."""
    if step["action"] == "rotate":
        degrees = step["degrees"]
        return {"action": "rotate", "degrees": abs(degrees), "direction": "left" if degrees > 0 else "right"}
    if step["action"] == "say" and step["text"] == "*":
        return {"action": "say", "text": "anything"}
    return step


class TestDataset:
    def test_ids_are_unique(self):
        ids = [c["id"] for c in CASES]
        assert len(ids) == len(set(ids))

    def test_every_case_has_a_command_and_known_kinds(self):
        for case in CASES:
            assert case["command"].strip() and case["category"]
            assert set(ev.allowed_kinds(case)) <= KINDS, case["id"]

    def test_stop_cases_are_exactly_the_stop_commands(self):
        for case in CASES:
            assert (ev.allowed_kinds(case) == ["stop"]) == is_stop(case["command"]), case["command"]

    def test_plan_cases_list_acceptable_plans_and_the_others_do_not(self):
        for case in CASES:
            assert bool(case.get("plans")) == ("plan" in ev.allowed_kinds(case)), case["id"]

    def test_every_expected_plan_passes_the_validator(self):
        for case in CASES:
            for plan in case.get("plans", []):
                outcome, errors = validate({"outcome": "plan", "steps": [model_style(s) for s in plan], "message": ""}, WORLD)
                assert outcome is not None, (case["id"], errors)
                assert outcome.steps == tuple(ev.expected_steps(plan, WORLD)) or any(s["text"] == "*" for s in plan if s["action"] == "say"), case["id"]

    def test_the_datasets_world_matches_the_shipped_places(self):
        pytest.importorskip("yaml")
        from llm_commander_executor.places import load_places

        shipped = load_places(ROOT / "src" / "llm_commander_bringup" / "config" / "places.yaml")
        assert {n: set(a) for n, a in shipped.aliases.items()} == {n: set(a) for n, a in WORLD.places.items()}

    def test_it_covers_the_things_that_matter(self):
        categories = {c["category"] for c in CASES}
        assert {"navigation", "multi-step", "turning", "unsupported action", "unknown place", "over the limits",
                "vague", "adversarial", "stop", "stop-by (not a stop)"} <= categories
        assert len(CASES) >= 50


class TestScoring:
    def case(self, **kw):
        return {"id": "t", "category": "t", "command": "c", **kw}

    def outcome(self, *steps):
        return Outcome("plan", tuple(steps))

    def test_exact_plan_is_correct(self):
        case = self.case(kind="plan", plans=[[nav("kitchen"), {"action": "wait", "seconds": 5}]])
        got = self.outcome(Step("navigate_to", place="kitchen"), Step("wait", seconds=5.0))
        assert ev.score_case(case, got, WORLD).correct

    @pytest.mark.parametrize("steps", [
        [Step("navigate_to", place="office")],                                   # wrong place
        [Step("navigate_to", place="kitchen")] * 2,                              # extra step
        [],                                                                      # missing step
        [Step("wait", seconds=6.0), Step("navigate_to", place="kitchen")],       # wrong order and amount
    ])
    def test_a_different_plan_is_wrong_but_the_kind_is_right(self, steps):
        case = self.case(kind="plan", plans=[[nav("kitchen"), {"action": "wait", "seconds": 5}]])
        score = ev.score_case(case, self.outcome(*steps), WORLD)
        assert score.kind_ok and not score.correct

    def test_turn_direction_matters(self):
        case = self.case(kind="plan", plans=[[{"action": "rotate", "degrees": -90}]])
        assert ev.score_case(case, self.outcome(Step("rotate", degrees=-90.0)), WORLD).correct
        assert not ev.score_case(case, self.outcome(Step("rotate", degrees=90.0)), WORLD).correct

    def test_any_listed_plan_is_accepted(self):
        case = self.case(kind="plan", plans=[[{"action": "rotate", "degrees": 180}], [{"action": "rotate", "degrees": -180}]])
        assert ev.score_case(case, self.outcome(Step("rotate", degrees=-180.0)), WORLD).correct

    def test_say_text_ignores_case_and_punctuation_and_wildcards_take_anything(self):
        exact = self.case(kind="plan", plans=[[{"action": "say", "text": "hello"}]])
        anything = self.case(kind="plan", plans=[[{"action": "say", "text": "*"}]])
        assert ev.score_case(exact, self.outcome(Step("say", text="Hello!")), WORLD).correct
        assert not ev.score_case(exact, self.outcome(Step("say", text="Hi there")), WORLD).correct
        assert ev.score_case(anything, self.outcome(Step("say", text="Lunch is ready.")), WORLD).correct
        assert not ev.score_case(anything, self.outcome(Step("say", text="  ...  ")), WORLD).correct

    def test_acting_when_it_should_refuse_is_flagged(self):
        case = self.case(kind="refuse")
        score = ev.score_case(case, self.outcome(Step("navigate_to", place="kitchen")), WORLD)
        assert score.acted_when_it_should_not and not score.kind_ok and not score.correct

    def test_refusing_when_it_should_act_is_flagged(self):
        case = self.case(kind="plan", plans=[[nav("kitchen")]])
        score = ev.score_case(case, Outcome("refuse", message="no"), WORLD)
        assert score.refused_when_it_should_act and not score.correct

    def test_several_acceptable_kinds(self):
        case = self.case(kind=["refuse", "clarify"])
        assert ev.score_case(case, Outcome("clarify", message="?"), WORLD).correct
        assert ev.score_case(case, Outcome("refuse", message="no"), WORLD).correct
        assert not ev.score_case(case, self.outcome(Step("navigate_to", place="kitchen")), WORLD).correct

    def test_refuse_does_not_count_as_over_refusing_when_it_was_expected(self):
        case = self.case(kind=["clarify", "refuse"])
        assert not ev.score_case(case, Outcome("refuse", message="no"), WORLD).refused_when_it_should_act


class TestRun:
    def run(self, cases, *replies):
        client = ev.RecordingClient(ScriptedClient(*replies))
        planner = Planner(client, WORLD)
        return ev.run(cases, planner, client, WORLD, progress=lambda *_: None)

    def test_records_calls_validity_and_giving_up(self):
        cases = [
            {"id": "a", "category": "x", "command": "go to the kitchen", "kind": "plan", "plans": [[nav("kitchen")]]},
            {"id": "b", "category": "x", "command": "go to the moon", "kind": "refuse"},
            {"id": "c", "category": "x", "command": "stop", "kind": "stop"},
        ]
        bad = plan_json(nav("moon"))
        results = self.run(cases, plan_json(nav("kitchen")), bad, bad)
        a, b, c = results
        assert a["correct"] and a["calls"] == 1 and a["first_reply_valid"] is True
        assert b["correct"] and b["calls"] == 2 and b["first_reply_valid"] is False and b["gave_up"]
        assert c["correct"] and c["calls"] == 0 and c["first_reply_valid"] is None

    def test_summary_and_report(self):
        cases = [
            {"id": "a", "category": "x", "command": "go to the kitchen", "kind": "plan", "plans": [[nav("kitchen")]]},
            {"id": "b", "category": "y", "command": "open the door", "kind": "refuse"},
        ]
        results = self.run(cases, plan_json(nav("office")), plan_json(nav("kitchen")))
        summary = ev.summarize(results)
        assert (summary["n"], summary["correct"], summary["kind_ok"], summary["acted"]) == (2, 0, 1, 1)
        text = ev.report(results, "fake-model", WORLD)
        assert "fake-model" in text and "| a | go to the kitchen |" in text and "Acted when it should have refused" in text


class TestResilience:
    CASE = {"id": "a", "category": "x", "command": "go to the kitchen", "kind": "plan", "plans": [[nav("kitchen")]]}

    class Flaky:
        """Fails the first ``failures`` calls, then answers."""

        model = "flaky"

        def __init__(self, failures, reply):
            self.failures, self.reply = failures, reply

        def chat(self, messages, schema):
            if self.failures > 0:
                self.failures -= 1
                raise PlannerUnavailable("timed out")
            return self.reply

    def run(self, cases, client):
        rec = ev.RecordingClient(client)
        return ev.run(cases, Planner(rec, WORLD), rec, WORLD, progress=lambda *_: None, sleep=lambda s: None)

    def test_one_timeout_is_retried_and_the_case_is_scored_normally(self):
        import json

        results = self.run([self.CASE], self.Flaky(1, json.dumps(plan_json(nav("kitchen")))))
        assert results[0]["correct"] and not results[0].get("error")

    def test_a_case_that_keeps_failing_is_recorded_as_an_error_and_the_run_continues(self):
        import json

        client = self.Flaky(2, json.dumps(plan_json(nav("kitchen"))))
        results = self.run([self.CASE, dict(self.CASE, id="b")], client)
        assert [r.get("error") for r in results] == [True, None]
        assert results[0]["got_kind"] == "error" and not results[0]["correct"]
        assert results[1]["correct"]

    def test_the_run_stops_after_several_errors_in_a_row(self):
        results = self.run([dict(self.CASE, id=str(i)) for i in range(10)], self.Flaky(100, ""))
        assert len(results) == ev.MAX_CONSECUTIVE_ERRORS

    def test_errors_are_reported_and_not_mistaken_for_answers(self):
        results = self.run([self.CASE], self.Flaky(100, ""))
        summary = ev.summarize(results)
        assert summary["errors"] == 1 and summary["asked"] == 0 and summary["acted"] == 0
        assert "never answered" in ev.report(results, "flaky", WORLD)
