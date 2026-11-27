# ros2-llm-commander

Tell a ROS 2 robot what to do in plain English. A local language model (Ollama) turns the sentence into a small plan, a validator checks every step, and the robot carries it out with Nav2.

> **Status: work in progress.** The planner (sentence → validated plan) is done and tested. The ROS 2 executor, simulation launch files, evaluation and CI are still to come. See [Roadmap](#roadmap).

```
"go to the kitchen, wait 5 seconds, then come back to the dock"
        │
        ▼
  planner (pure Python)           local LLM through Ollama, JSON output, temperature 0
  sentence ──▶ model ──▶ JSON ──▶ validator ──▶ plan / refuse / ask a question
        │
        ▼
  executor (ROS 2 action server)  Nav2 on a simulated TurtleBot3        [not built yet]
```

## Design rules

- **The model never gives coordinates.** It can only name places from a list you provide (`World`). Unknown places are refused, and a step that carries extra fields such as `x` or `y` is rejected.
- **A fixed set of steps:** `navigate_to`, `wait`, `rotate`, `say`. Limits are enforced in code, not by the prompt: at most 10 steps, each wait up to 60 s (120 s in total), each turn up to 360°, short `say` text.
- **Three outcomes besides a plan:** the model can refuse ("I can't open doors"), ask one clarifying question ("Which room?"), and the user can stop the robot.
- **"Stop" never goes through the model.** A message that is exactly a stop command ("stop", "halt", "emergency stop"...) is matched directly, so it works instantly and while the model is down. "Stop by the kitchen" is a normal command.
- **Bad model output is handled.** A reply that is not valid JSON, or fails validation, is sent back to the model once with the list of errors. If it fails again, the user gets a plain refusal. Nothing unvalidated ever reaches the robot.
- **Small models get easy choices.** Turns are given as positive degrees plus `left` or `right`, because a 1.5B model got the sign of a negative angle wrong in testing.

## The planner

`src/llm_commander_planner` has no ROS imports and only uses the standard library, so it is tested without a ROS install.

```python
from llm_commander_planner import OllamaClient, Planner, World

world = World.of("kitchen", "office", dock=("charging station", "home"))
planner = Planner(OllamaClient(model="qwen2.5:1.5b-instruct"), world)

outcome = planner.plan("go to the kitchen, wait 5 seconds, then come back to the dock")
outcome.kind    # "plan"
outcome.steps   # (Step(navigate_to, kitchen), Step(wait, 5.0), Step(navigate_to, dock))
```

`outcome.kind` is `plan`, `refuse`, `clarify` or `stop`. If Ollama cannot be reached, `PlannerUnavailable` is raised.

Settings: `LLM_COMMANDER_MODEL` (default `qwen2.5:1.5b-instruct`) and `OLLAMA_BASE_URL` (default `http://localhost:11434`).

## Tests

```bash
pip install pytest
python -m pytest        # 121 tests, no model and no ROS needed
```

The planner tests use a scripted stand-in for the model. The Ollama client is tested against a throwaway local HTTP server.

## What a small model gets right and wrong

A spot check with `qwen2.5:1.5b-instruct` (12 commands, not a benchmark):

- Correct: multi-step plans, place aliases ("home" → dock), refusing actions the robot cannot do, refusing unknown places, asking which room, and refusing "wait 10 minutes" because of the 60 s limit.
- Wrong: it once turned the wrong way for a negative angle (fixed by the left/right design), and it answered "turn around" with two opposite 180° turns. The validator cannot tell that this plan is silly. A proper evaluation is planned (M4).

## Roadmap

- [x] **M1: planner.** Schema, validator, prompt, Ollama client, stop handling, tests.
- [ ] **M2: executor.** ROS 2 action server that runs plans through Nav2 on a simulated TurtleBot3.
- [ ] **M3: stop, failures, CLI.** Cancel mid-plan, report blocked paths, `ask` command.
- [ ] **M4: evaluation.** About 40 commands scored for plan accuracy and refusals.
- [ ] **M5: packaging.** Docker, CI, demo GIF.

Developed with ROS 2 Jazzy on Ubuntu 24.04 (WSL). Simulation uses Nav2's loopback simulator.

## License

[MIT](LICENSE)
