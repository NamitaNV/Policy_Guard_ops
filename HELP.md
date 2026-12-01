# HELP automation

Typing **HELP** in the agent session means: *run every check that is runnable here, then explain what happened and what remains*.

- Agent behaviour: run `powershell -NoProfile -ExecutionPolicy Bypass -File .\HELP.ps1` (or `make help`), paste a concise report, and flag any step that could not run.
- The script starts the stack, waits for health, seeds idempotently, runs container tests, runs `kit/check_core.py`, then runs the evaluation. In fixture mode the evaluation output is written to `results/dev-fixture.jsonl` and **explicitly labelled as a systems test, not an AI result**.
- On Windows, `make.cmd` in the project root provides the same target names when GNU make is not installed. `make help` invokes the same script.
- If Docker is missing, the script stops with install instructions instead of pretending to pass.
