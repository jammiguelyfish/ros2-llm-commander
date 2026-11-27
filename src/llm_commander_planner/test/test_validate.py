import math

import pytest

from llm_commander_planner import CLARIFY, PLAN, REFUSE, Limits, Step, World, validate


def nav(place):
    return {"action": "navigate_to", "place": place}


def plan(*steps, message=""):
    return {"outcome": "plan", "steps": list(steps), "message": message}


def ok(data, world):
    outcome, errors = validate(data, world)
    assert errors == [] and outcome is not None
    return outcome


def bad(data, world):
    outcome, errors = validate(data, world)
    assert outcome is None and errors
    return " | ".join(errors)


class TestPlans:
    def test_valid_plan_is_normalised(self, world):
        out = ok(plan(nav("The Kitchen"), {"action": "wait", "seconds": 5}, nav("charging station")), world)
        assert out.kind == PLAN and out.ok
        assert out.steps == (Step("navigate_to", place="kitchen"), Step("wait", seconds=5.0), Step("navigate_to", place="dock"))

    def test_all_step_types(self, world):
        out = ok(plan({"action": "rotate", "degrees": 90, "direction": "right"}, {"action": "say", "text": "  hi  "}), world)
        assert out.steps == (Step("rotate", degrees=-90.0), Step("say", text="hi"))

    def test_left_is_positive_and_right_is_negative(self, world):
        out = ok(plan({"action": "rotate", "degrees": 45, "direction": "left"}, {"action": "rotate", "degrees": 45, "direction": "right"}), world)
        assert [s.degrees for s in out.steps] == [45.0, -45.0]

    def test_null_in_unused_fields_is_tolerated(self, world):
        step = {"action": "wait", "seconds": 2, "place": None, "degrees": None, "text": None}
        assert ok(plan(step), world).steps == (Step("wait", seconds=2.0),)

    def test_a_plan_may_carry_a_message(self, world):
        assert ok(plan(nav("kitchen"), message="On my way"), world).message == "On my way"

    def test_empty_plan_is_rejected(self, world):
        assert "at least one step" in bad(plan(), world)

    def test_too_many_steps(self, world):
        assert "at most 10 steps" in bad(plan(*[nav("kitchen")] * 11), world)

    def test_the_step_limit_is_configurable(self):
        small = World.of("kitchen", limits=Limits(max_steps=2))
        assert ok(plan(nav("kitchen"), nav("kitchen")), small)
        assert "at most 2 steps" in bad(plan(nav("kitchen"), nav("kitchen"), nav("kitchen")), small)

    def test_errors_name_the_step_and_list_the_known_places(self, world):
        text = bad(plan(nav("kitchen"), nav("bathroom")), world)
        assert text.startswith("step 2:") and "bathroom" in text
        assert "kitchen, dock, office" in text

    def test_all_errors_are_reported_together(self, world):
        text = bad(plan(nav("moon"), {"action": "wait", "seconds": 999}), world)
        assert "step 1" in text and "step 2" in text


class TestSteps:
    @pytest.mark.parametrize("seconds", [0, -1, 61, "5", None, True, math.inf, math.nan])
    def test_bad_wait_values(self, world, seconds):
        bad(plan({"action": "wait", "seconds": seconds}), world)

    @pytest.mark.parametrize("seconds", [0.5, 1, 60])
    def test_good_wait_values(self, world, seconds):
        ok(plan({"action": "wait", "seconds": seconds}), world)

    @pytest.mark.parametrize("degrees", [0, -90, 361, "90", None, False, math.nan])
    def test_bad_rotations(self, world, degrees):
        bad(plan({"action": "rotate", "degrees": degrees, "direction": "left"}), world)

    @pytest.mark.parametrize("degrees", [1, 360, 45.5])
    def test_good_rotations(self, world, degrees):
        ok(plan({"action": "rotate", "degrees": degrees, "direction": "right"}), world)

    @pytest.mark.parametrize("direction", [None, "", "up", "clockwise", "LEFT", 1])
    def test_rotation_needs_a_known_direction(self, world, direction):
        assert "direction" in bad(plan({"action": "rotate", "degrees": 90, "direction": direction}), world)

    def test_negative_degrees_point_the_model_at_direction(self, world):
        assert 'use "direction"' in bad(plan({"action": "rotate", "degrees": -90, "direction": "left"}), world)

    def test_direction_does_not_belong_to_other_steps(self, world):
        assert "does not belong" in bad(plan({"action": "wait", "seconds": 5, "direction": "left"}), world)

    @pytest.mark.parametrize("text", ["", "   ", None, 5, "x" * 201])
    def test_bad_say_text(self, world, text):
        bad(plan({"action": "say", "text": text}), world)

    def test_total_waiting_is_capped(self, world):
        waits = [{"action": "wait", "seconds": 50}] * 3
        assert "total waiting" in bad(plan(*waits), world)
        ok(plan(*waits[:2]), world)

    def test_unknown_action(self, world):
        assert "action" in bad(plan({"action": "open_door"}), world)

    def test_missing_action(self, world):
        bad(plan({"place": "kitchen"}), world)

    def test_the_model_cannot_smuggle_in_coordinates(self, world):
        assert "unknown field" in bad(plan({"action": "navigate_to", "place": "kitchen", "x": 3.0, "y": 1.0}), world)

    def test_a_field_from_another_action_is_rejected(self, world):
        assert "does not belong" in bad(plan({"action": "navigate_to", "place": "kitchen", "seconds": 5}), world)

    def test_steps_must_be_objects(self, world):
        bad(plan("go to the kitchen"), world)

    def test_unknown_place_types(self, world):
        for value in (None, 3, ["kitchen"], ""):
            bad(plan({"action": "navigate_to", "place": value}), world)


class TestRefuseAndClarify:
    def test_refuse(self, world):
        out = ok({"outcome": "refuse", "steps": [], "message": "I can't open doors."}, world)
        assert out.kind == REFUSE and not out.ok and out.steps == () and out.message == "I can't open doors."

    def test_clarify(self, world):
        out = ok({"outcome": "clarify", "message": "Which room?"}, world)
        assert out.kind == CLARIFY and out.message == "Which room?"

    @pytest.mark.parametrize("kind", ["refuse", "clarify"])
    def test_message_is_required(self, world, kind):
        assert "message" in bad({"outcome": kind, "steps": [], "message": "  "}, world)

    @pytest.mark.parametrize("kind", ["refuse", "clarify"])
    def test_steps_must_be_empty(self, world, kind):
        assert "empty" in bad({"outcome": kind, "steps": [nav("kitchen")], "message": "no"}, world)

    def test_message_length_is_capped(self, world):
        assert "longer than" in bad({"outcome": "refuse", "steps": [], "message": "x" * 301}, world)


class TestShape:
    @pytest.mark.parametrize("data", [None, [], "plan", 3, [{"outcome": "plan"}]])
    def test_must_be_an_object(self, world, data):
        assert "JSON object" in bad(data, world)

    @pytest.mark.parametrize("outcome", [None, "", "stop", "PLAN", 1])
    def test_outcome_must_be_known(self, world, outcome):
        assert "outcome" in bad({"outcome": outcome, "steps": []}, world)

    def test_steps_must_be_a_list(self, world):
        assert "list" in bad({"outcome": "plan", "steps": "go"}, world)

    def test_message_must_be_text(self, world):
        assert "message" in bad({"outcome": "refuse", "steps": [], "message": 5}, world)
