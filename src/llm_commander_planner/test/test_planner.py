import pytest

from conftest import ScriptedClient, plan_json
from llm_commander_planner import CLARIFY, PLAN, REFUSE, STOP, PLAN_SCHEMA, Planner, PlannerUnavailable, Step, is_stop
from llm_commander_planner.planner import GIVE_UP, parse_json_object


def nav(place):
    return {"action": "navigate_to", "place": place}


class TestHappyPath:
    def test_the_headline_example(self, make_planner):
        planner, client = make_planner(plan_json(nav("kitchen"), {"action": "wait", "seconds": 5}, nav("dock")))
        out = planner.plan("go to the kitchen, wait 5 seconds, then come back to the dock")
        assert out.kind == PLAN
        assert out.steps == (Step("navigate_to", place="kitchen"), Step("wait", seconds=5.0), Step("navigate_to", place="dock"))
        assert len(client.calls) == 1

    def test_the_model_is_given_the_places_the_limits_and_the_command(self, make_planner):
        planner, client = make_planner(plan_json(nav("office")))
        planner.plan("  go   to the office  ")
        call = client.calls[0]
        system, user = call["messages"]
        assert system["role"] == "system" and user == {"role": "user", "content": "Command: go to the office"}
        for text in ("kitchen", "dock", "office", "At most 10 steps", "at most 60"):
            assert text in system["content"]
        assert call["schema"] is PLAN_SCHEMA

    def test_refusal_from_the_model_is_passed_on(self, make_planner):
        planner, _ = make_planner({"outcome": "refuse", "steps": [], "message": "I can't open doors."})
        out = planner.plan("open the door")
        assert (out.kind, out.message, out.steps) == (REFUSE, "I can't open doors.", ())

    def test_clarifying_question_is_passed_on(self, make_planner):
        planner, _ = make_planner({"outcome": "clarify", "steps": [], "message": "Which room?"})
        assert planner.plan("go to the room").kind == CLARIFY

    def test_json_wrapped_in_a_code_fence_is_accepted(self, make_planner):
        planner, _ = make_planner("```json\n" + '{"outcome":"plan","steps":[{"action":"say","text":"hi"}],"message":""}' + "\n```")
        assert planner.plan("say hi").kind == PLAN


class TestStop:
    @pytest.mark.parametrize("text", ["stop", "STOP!", "Stop.", "  stop   now ", "please stop", "emergency stop", "halt", "cancel that", "stop the robot"])
    def test_stop_commands_never_call_the_model(self, make_planner, text):
        planner, client = make_planner()
        out = planner.plan(text)
        assert out.kind == STOP and client.calls == []

    @pytest.mark.parametrize("text", ["stop by the kitchen", "go to the kitchen and stop", "don't stop", "stopwatch", "wait 5 seconds"])
    def test_stop_must_be_the_whole_message(self, text):
        assert not is_stop(text)

    def test_stop_by_the_kitchen_is_planned_normally(self, make_planner):
        planner, client = make_planner(plan_json(nav("kitchen")))
        assert planner.plan("stop by the kitchen").kind == PLAN
        assert len(client.calls) == 1

    def test_stop_works_even_when_the_model_is_down(self, world):
        class Down:
            def chat(self, messages, schema):
                raise PlannerUnavailable("down")

        assert Planner(Down(), world).plan("stop").kind == STOP


class TestRejectedInput:
    def test_empty_command(self, make_planner):
        planner, client = make_planner()
        assert planner.plan("   ").kind == REFUSE and client.calls == []

    def test_overlong_command(self, make_planner):
        planner, client = make_planner()
        out = planner.plan("go " * 300)
        assert out.kind == REFUSE and "too long" in out.message and client.calls == []


class TestRetry:
    def test_invalid_plan_is_retried_once_with_the_errors(self, make_planner):
        planner, client = make_planner(plan_json(nav("bathroom")), plan_json(nav("kitchen")))
        out = planner.plan("go to the bathroom")
        assert out.kind == PLAN and out.steps == (Step("navigate_to", place="kitchen"),)
        assert len(client.calls) == 2
        retry = client.calls[1]["messages"]
        assert retry[-2]["role"] == "assistant" and "bathroom" in retry[-2]["content"]
        assert retry[-1]["role"] == "user" and "unknown place" in retry[-1]["content"] and "kitchen, dock, office" in retry[-1]["content"]

    def test_malformed_json_is_retried(self, make_planner):
        planner, client = make_planner("I will go to the kitchen!", plan_json(nav("kitchen")))
        assert planner.plan("kitchen").kind == PLAN
        assert "not valid JSON" in client.calls[1]["messages"][-1]["content"]

    def test_two_bad_answers_become_a_clean_refusal(self, make_planner):
        planner, client = make_planner(plan_json(nav("moon")), plan_json(nav("mars")))
        out = planner.plan("go to the moon")
        assert (out.kind, out.message, out.steps) == (REFUSE, GIVE_UP, ())
        assert len(client.calls) == 2

    def test_unsafe_plans_never_get_through(self, make_planner):
        planner, _ = make_planner(plan_json({"action": "wait", "seconds": 9999}), plan_json({"action": "wait", "seconds": 9999}))
        out = planner.plan("wait forever")
        assert out.kind == REFUSE and out.steps == ()

    def test_retries_can_be_disabled(self, make_planner):
        planner, client = make_planner(plan_json(nav("moon")), retries=0)
        assert planner.plan("go to the moon").kind == REFUSE and len(client.calls) == 1


class TestModelOutage:
    def test_outage_is_raised_not_swallowed(self, world):
        class Down:
            def chat(self, messages, schema):
                raise PlannerUnavailable("connection refused")

        with pytest.raises(PlannerUnavailable):
            Planner(Down(), world).plan("go to the kitchen")


class TestParseJson:
    @pytest.mark.parametrize("raw,expected", [
        ('{"a": 1}', {"a": 1}),
        ('  {"a": 1}\n', {"a": 1}),
        ('Sure! {"a": 1} Hope that helps', {"a": 1}),
        ("```json\n{\"a\": 1}\n```", {"a": 1}),
        ("not json", None),
        ("", None),
        ("{broken", None),
    ])
    def test_parse(self, raw, expected):
        assert parse_json_object(raw) == expected
