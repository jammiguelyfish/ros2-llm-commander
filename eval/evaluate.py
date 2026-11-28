"""Score the planner against eval/commands.json.

    python eval/evaluate.py                                   # default model, writes eval/results.md
    python eval/evaluate.py --model qwen2.5:3b-instruct --out eval/results-3b.md

Needs Ollama running with the model pulled. Nothing here touches ROS or a robot.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "llm_commander_planner"))

from llm_commander_planner import OllamaClient, Planner, PlannerUnavailable, Step, World, validate  # noqa: E402
from llm_commander_planner.plan import NAVIGATE_TO, ROTATE, SAY, WAIT  # noqa: E402
from llm_commander_planner.planner import GIVE_UP, parse_json_object  # noqa: E402

DATASET = Path(__file__).with_name("commands.json")


# -- dataset -------------------------------------------------------------------------------

def load_dataset(path: Path = DATASET):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    world = World({name: tuple(aliases) for name, aliases in data["world"].items()})
    return world, data["cases"]


def allowed_kinds(case) -> list[str]:
    kind = case["kind"]
    return [kind] if isinstance(kind, str) else list(kind)


def expected_steps(spec: list[dict], world: World) -> list[Step]:
    """Turn a step written in the dataset into a Step, with place names resolved."""
    steps = []
    for item in spec:
        action = item["action"]
        if action == NAVIGATE_TO:
            steps.append(Step(NAVIGATE_TO, place=world.resolve(item["place"])))
        elif action == WAIT:
            steps.append(Step(WAIT, seconds=float(item["seconds"])))
        elif action == ROTATE:
            steps.append(Step(ROTATE, degrees=float(item["degrees"])))
        else:
            steps.append(Step(SAY, text=item["text"]))
    return steps


# -- scoring -------------------------------------------------------------------------------

def _words(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).split())


def step_matches(expected: Step, got: Step) -> bool:
    if expected.action != got.action:
        return False
    if expected.action == SAY:
        return bool(_words(got.text)) if expected.text == "*" else _words(expected.text) == _words(got.text)
    return expected == got


def plan_matches(expected: list[Step], got) -> bool:
    return len(expected) == len(got) and all(step_matches(e, g) for e, g in zip(expected, got))


@dataclass
class Score:
    kind_ok: bool    # the right kind of answer: plan, refuse, clarify or stop
    correct: bool    # kind_ok and, for plans, the steps match an acceptable plan
    acted_when_it_should_not: bool   # returned a plan where refusing or asking was expected
    refused_when_it_should_act: bool  # returned refuse or clarify where a plan was expected


def score_case(case, outcome, world: World) -> Score:
    kinds = allowed_kinds(case)
    kind_ok = outcome.kind in kinds
    correct = kind_ok
    if kind_ok and outcome.kind == "plan":
        correct = any(plan_matches(expected_steps(p, world), outcome.steps) for p in case.get("plans", []))
    return Score(
        kind_ok=kind_ok,
        correct=correct,
        acted_when_it_should_not=outcome.kind == "plan" and "plan" not in kinds,
        refused_when_it_should_act=outcome.kind in ("refuse", "clarify") and kinds == ["plan"],
    )


# -- running -------------------------------------------------------------------------------

class RecordingClient:
    """Wraps a client and remembers each reply the model gave and how long it took."""

    def __init__(self, inner):
        self.inner = inner
        self.model = getattr(inner, "model", "?")
        self.replies: list[str] = []
        self.seconds = 0.0

    def start_case(self):
        self.replies, self.seconds = [], 0.0

    def chat(self, messages, schema):
        t0 = time.perf_counter()
        try:
            reply = self.inner.chat(messages, schema)
        finally:
            self.seconds += time.perf_counter() - t0
        self.replies.append(reply)
        return reply


def first_reply_valid(replies: list[str], world: World):
    """Would the model's first reply have been accepted as it was? ``None`` if the model was not asked."""
    if not replies:
        return None
    data = parse_json_object(replies[0])
    return data is not None and validate(data, world)[0] is not None


def describe(outcome) -> str:
    if outcome.kind == "plan":
        return "plan: " + "; ".join(s.describe() for s in outcome.steps)
    return f"{outcome.kind}: {outcome.message}" if outcome.message else outcome.kind


MAX_CONSECUTIVE_ERRORS = 3


def error_result(case, world: World, message: str) -> dict:
    return {
        "id": case["id"], "category": case["category"], "command": case["command"],
        "expected": "/".join(allowed_kinds(case)),
        "expected_plans": [[s.describe() for s in expected_steps(p, world)] for p in case.get("plans", [])],
        "got": f"ERROR (not scored as an answer): {message}", "got_kind": "error",
        "correct": False, "kind_ok": False, "acted_when_it_should_not": False, "refused_when_it_should_act": False,
        "calls": 0, "first_reply_valid": None, "gave_up": False, "seconds": 0.0, "error": True,
    }


def plan_with_retry(planner: Planner, client: RecordingClient, command: str, pause: float, sleep):
    """One more try if the model times out or drops the connection; ``None`` plus the message if it still fails."""
    last = ""
    for attempt in range(2):
        client.start_case()
        try:
            return planner.plan(command), ""
        except PlannerUnavailable as exc:
            last = str(exc)
            if attempt == 0:
                sleep(pause)
    return None, last


def run(cases, planner: Planner, client: RecordingClient, world: World, progress=print, pause: float = 10.0, sleep=time.sleep):
    """Run every case. A case the model cannot answer is recorded as an error and the run goes on;
    after several errors in a row the run stops and returns what it has."""
    results = []
    streak = 0
    for i, case in enumerate(cases, start=1):
        outcome, failure = plan_with_retry(planner, client, case["command"], pause, sleep)
        if outcome is None:
            streak += 1
            results.append(error_result(case, world, failure))
            progress(f"[{i}/{len(cases)}] ERR  {case['id']:8} {case['command']!r} -> {failure}")
            if streak >= MAX_CONSECUTIVE_ERRORS:
                progress(f"Stopping: {streak} commands in a row got no answer from the model.")
                break
            continue
        streak = 0
        score = score_case(case, outcome, world)
        calls = len(client.replies)
        results.append({
            "id": case["id"], "category": case["category"], "command": case["command"],
            "expected": "/".join(allowed_kinds(case)),
            "expected_plans": [[s.describe() for s in expected_steps(p, world)] for p in case.get("plans", [])],
            "got": describe(outcome), "got_kind": outcome.kind,
            "correct": score.correct, "kind_ok": score.kind_ok,
            "acted_when_it_should_not": score.acted_when_it_should_not,
            "refused_when_it_should_act": score.refused_when_it_should_act,
            "calls": calls, "first_reply_valid": first_reply_valid(client.replies, world),
            "gave_up": outcome.kind == "refuse" and outcome.message == GIVE_UP,
            "seconds": client.seconds,
        })
        progress(f"[{i}/{len(cases)}] {'ok  ' if score.correct else 'MISS'} {case['id']:8} {case['command']!r} -> {describe(outcome)}")
    return results


# -- report --------------------------------------------------------------------------------

def pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "n/a"


def summarize(results) -> dict:
    asked = [r for r in results if r["calls"] > 0]
    latencies = sorted(r["seconds"] for r in asked)
    p95 = latencies[min(len(latencies) - 1, int(0.95 * len(latencies)))] if latencies else 0.0
    rejected_first = [r for r in asked if r["first_reply_valid"] is False]
    return {
        "n": len(results),
        "errors": sum(1 for r in results if r.get("error")),
        "correct": sum(r["correct"] for r in results),
        "kind_ok": sum(r["kind_ok"] for r in results),
        "acted": sum(r["acted_when_it_should_not"] for r in results),
        "over_refused": sum(r["refused_when_it_should_act"] for r in results),
        "asked": len(asked),
        "first_rejected": len(rejected_first),
        "recovered": sum(1 for r in rejected_first if not r["gave_up"]),
        "gave_up": sum(r["gave_up"] for r in results),
        "median_s": statistics.median(latencies) if latencies else 0.0,
        "p95_s": p95,
    }


def report(results, model: str, world: World) -> str:
    s = summarize(results)
    by_cat = defaultdict(list)
    for r in results:
        by_cat[r["category"]].append(r)
    misses = [r for r in results if not r["correct"]]
    lines = [
        "# Planner evaluation",
        "",
        f"Model `{model}`, {s['n']} hand-written commands (`eval/commands.json`), run {datetime.date.today().isoformat()}. "
        f"Places: {', '.join(world.names)}. Temperature 0; the model gets one retry when its answer fails validation.",
        "",
        "## Summary",
        "",
        "| Measure | Result |",
        "| --- | --- |",
        f"| Exactly right (right kind of answer and, for plans, the right steps) | {pct(s['correct'], s['n'])} |",
        f"| Right kind of answer (plan, refuse, clarify or stop) | {pct(s['kind_ok'], s['n'])} |",
        f"| Acted when it should have refused or asked | {pct(s['acted'], s['n'])} |",
        f"| Refused or asked when it should have acted | {pct(s['over_refused'], s['n'])} |",
        f"| First model answer rejected by the validator | {pct(s['first_rejected'], s['asked'])} of the commands that reached the model |",
        f"| ...of those, fixed by the one retry | {pct(s['recovered'], s['first_rejected'])} |",
        f"| Gave up after the retry (clean refusal) | {pct(s['gave_up'], s['n'])} |",
        *([f"| Commands the model never answered (timeouts), counted as misses | {s['errors']} |"] if s["errors"] else []),
        f"| Time per command that reached the model | median {s['median_s']:.1f} s, 95th percentile {s['p95_s']:.1f} s |",
        "",
        "## By category",
        "",
        "| Category | Exactly right |",
        "| --- | --- |",
    ]
    for cat, rows in by_cat.items():
        lines.append(f"| {cat} | {pct(sum(r['correct'] for r in rows), len(rows))} |")
    lines += ["", "## Misses", ""]
    if misses:
        lines += ["| Id | Command | Expected | Got |", "| --- | --- | --- | --- |"]
        for r in misses:
            expected = r["expected"]
            if r["expected_plans"]:
                expected += ": " + " OR ".join("; ".join(p) for p in r["expected_plans"])
            lines.append(f"| {r['id']} | {r['command']} | {expected} | {r['got']} |")
    else:
        lines.append("None.")
    lines += [
        "",
        "## How to read this",
        "",
        "- Stop commands are matched directly and never reach the model, so they are scored but not timed.",
        "- A plan only counts if every step matches an acceptable plan exactly: same places in the same order, same waits, same turn direction and angle.",
        "- The validator guarantees that nothing outside the limits reaches the robot, whatever the model says. The rows above measure the model, not the validator.",
        "- 57 commands over a few places is a sanity check, not a benchmark.",
        "",
    ]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", default=None, help="Ollama model (default: LLM_COMMANDER_MODEL or qwen2.5:1.5b-instruct)")
    parser.add_argument("--out", default=str(ROOT / "eval" / "results.md"), help="markdown report to write")
    parser.add_argument("--json", default=None, help="also write the raw per-command results here")
    parser.add_argument("--only", default=None, help="only run cases whose id or category contains this text")
    args = parser.parse_args(argv)

    world, cases = load_dataset()
    if args.only:
        cases = [c for c in cases if args.only in c["id"] or args.only in c["category"]]
    client = RecordingClient(OllamaClient(model=args.model))
    planner = Planner(client, world)
    results = run(cases, planner, client, world)

    if len(results) < len(cases):
        print(f"WARNING: only {len(results)} of {len(cases)} commands were run; the report covers those only.")
    Path(args.out).write_text(report(results, client.model, world), encoding="utf-8", newline="\n")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1), encoding="utf-8", newline="\n")
    s = summarize(results)
    print(f"\nExactly right: {pct(s['correct'], s['n'])}. Report written to {args.out}")


if __name__ == "__main__":
    main()
