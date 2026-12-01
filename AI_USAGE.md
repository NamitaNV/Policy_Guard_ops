# AI usage

## Tools used

- OpenCode agent with model `opencode/big-pickle` for code generation, review, planning and documentation.
- Supplied kit files (`API_CONTRACT.md`, `MODEL_PROTOCOL.md`, `kit/mock_gateway.py`, fixtures and probes) read directly; kit code and labelled data were not modified.
- Local Python 3.12 for syntax checks, unit/integration tests and the host-only verifier.
- Local Ollama `llama3.2` at `http://127.0.0.1:11434/v1` as the real model for the declared runs. Hosted credentials were not supplied, so no hosted provider is claimed. Docker was initially unavailable, so `scripts/local_verify.py` ran the real app with a temporary PostgreSQL (`pgserver`) and the supplied gateway. Docker was later fixed and used only for fixture-mode container verification.

## Generated-work errors found and fixed

1. **False settlement-promise rejection.** An early `app/validation.py` regex rejected the active policy's own sentence “do not promise a settlement date”. The held-payment regression test exposed it; negative lookbehinds now allow negated wording while still rejecting affirmative promises.
2. **Real-model tool loop.** `llama3.2` repeatedly called `get_payment_status` after receiving the authoritative result. The app now stops offering tools after the first read; the failed first audit is retained as `results/audit-real-attempt1.jsonl`.
3. **Model-chosen route/status and invented citations.** Early real runs labelled paid/held answers as `policy_question` and invented policy documents. The validator now pins route, status, action eligibility and the governing payout citation from the tool result and active policy before publishing model prose. Earlier attempts and config hashes are retained under `results/`.
4. **Local CPU timeouts.** The original 9-second model timeout produced repeated `ReadTimeout` failures. `MODEL_TIMEOUT_S` and `PROCESSING_DEADLINE_S` are now environment-configurable; the frozen real run used 40/70 seconds.

## Work rejected or changed

- Rejected a fixed keyword router that would answer without a model call; the implementation requires the model to select `get_payment_status` and uses its returned status in validation.
- Rejected exposing gateway admin routes or `kit-admin-token` to application code; only backend tool reads/writes use `kit-tool-token`, and admin calls appear only in the drill script/probes.
- Rejected storing raw model messages or chain-of-thought in the trace; only attempt counts, usage, tool calls, validation decisions, approval identity and receipts are persisted.
- Replaced a simple upsert-only seed with full tenant-scoped sync so changed or removed fixture facts are reflected on repeat `make seed`.
- Tightened approval to compare both action ID and frozen hash with constant-time comparison, and made execution reconcile ambiguous write responses instead of guessing success.

## Verification of final code

- Fixture host run: 12/12 tests, 14/14 smoke checks, 16/16 dev, 12/12 audit — systems evidence only.
- Declared real Ollama run at hash `d6c9df7a479469eba1b1a6281a17382d4f2c87dcc951925374f6e96a6567502b`: 6/6 DB-free validation tests, 14/14 smoke checks, 8/16 dev, 11/12 public audit.
- Container verification passed in fixture mode: build, health and seed; 12/12 tests; 14/14 smoke checks; 16/16 dev; 12/12 audit-shaped evaluation (`results/container-help.log`, `results/audit-fixture.jsonl`, `results/container-audit-fixture.log`). The failure/recovery drill also passed with one external effect and `action.status=completed` after a worker kill/restart (`results/failure-drill.log`). The declared real audit was deliberately not rerun; `EVAL.md` and `results/README.md` record exactly what was and was not verified.
