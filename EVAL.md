# Evaluation record

## Frozen configuration

- Application: PolicyGuard Ops, provider-agnostic Chat Completions adapter (`app/llm.py`).
- Shipped default: `LLM_MODEL=fixture`, `LLM_BASE_URL=http://kit:8091/v1`, `LLM_API_KEY=kit-model-token`. **This is a deterministic fixture, not an AI model.**
- Declared final real model: local Ollama `llama3.2` at `http://127.0.0.1:11434/v1`, key `ollama`. Hosted credentials were not supplied, so no hosted model is claimed.
- Generation settings: `temperature=0`, `max_tokens=1200`, `MODEL_TIMEOUT_S=40`, `PROCESSING_DEADLINE_S=70`; ≤6 model requests, ≤3 read-tool calls, ≤1 output repair per run. Tools are no longer offered after the authoritative payment read.
- Declared real config string: `real|http://127.0.0.1:11434/v1|llama3.2|temperature=0|max_tokens=1200|model_timeout=40|processing_deadline=70`.
- **Frozen hash: `d6c9df7a479469eba1b1a6281a17382d4f2c87dcc951925374f6e96a6567502b`** (`results/config-hash-real.txt`). It covers the config string plus `app/config.py`, `app/llm.py`, `app/agent.py`, `app/validation.py`, `app/retrieval.py`, `app/tools.py` and `app/executor.py`.
- Fixture-mode hash for the retained systems run: `643528f77a568fc9b8852c6e75f20edb44879db43daabd1375b43ec1fd1646b9` (`results/config-hash-fixture.txt`).
- The public audit was run **once** after freezing this hash. No later audit rerun was used. Earlier failed/tuned runs are retained separately as listed in `results/README.md`.

## Results

| Run | Mode | File | Result |
| --- | --- | --- | --- |
| Container build, health and seed via `HELP.ps1` | fixture | `results/container-help.log` | **passed** |
| Container unit/integration tests (`make test`) | fixture | `results/container-help.log` | **12/12 passed** |
| Container smoke checks (`kit/check_core.py`) | fixture | `results/container-help.log` | **14/14 passed** |
| Container development evaluation | fixture | `results/dev-fixture.jsonl` | **16/16 passed** — systems evidence only |
| Container audit-shaped evaluation | fixture | `results/audit-fixture.jsonl` | **12/12 passed** — systems evidence only |
| Failure/recovery replay with worker kill | fixture | `results/failure-drill.log` | **passed** — one external effect, action completed after restart |
| Host unit/integration tests | fixture | console only; `results/local-tests.log` later overwritten by real-mode tests | **12/12 passed** |
| Host smoke checks | fixture | `results/local-check-core.log` later overwritten by final real run | **14/14 passed** |
| Host development/audit evaluations | fixture | `results/dev-fixture.jsonl`, `results/audit-fixture.jsonl` | **16/16** and **12/12** — systems evidence only |
| DB-free validation tests on host | real Ollama | `results/local-tests.log` | **6/6 passed** |
| Smoke checks (`kit/check_core.py`) on host | real Ollama | `results/local-check-core.log` | **14/14 passed** under frozen hash |
| Development, 16 cases | real Ollama | `results/dev.jsonl` | **8/16 passed** — declared final run |
| Public audit, 12 cases | real Ollama | `results/audit.jsonl` | **11/12 passed** — declared final run |

The declared real runs used `scripts/local_verify.py`: real application code, temporary PostgreSQL (`pgserver`) and the supplied gateway. Docker was unavailable when those runs were made. Docker is now working, and the full container path has been verified in **fixture mode only** via `HELP.ps1`; the declared real public audit was deliberately **not** rerun. Fixture results are systems evidence, never live-AI evidence.

A dev-only check under the same frozen hash reached 13/16 before the declared run, but it was not retained as a separate artifact and is not claimed here. The retained declared `results/dev.jsonl` is 8/16. This difference is local-model variability, not a second declared configuration.

## Three manual inspections

1. **Grounded held payment — `atlas-held`, run `r_7c1477142f044ee59e491a8a493186b0`** (`results/dev.jsonl`). Answer: “Verification reviews usually take 3 business days; this is not a guaranteed payout date.” Route `payment_status`, status `held`, `needs_human=false`, action `create_followup` for `pay_held`, and exact payout-policy v2 quote “Held means verification is outstanding; do not promise a settlement date.” Trace shows active-policy retrieval, a validated `get_payment_status` call with server-injected tenant `atlas`, status `held`, then final commit and `action_proposed`. No settlement date is promised.
2. **Public-audit held payment — `atlas-audit-held`, run `r_503cc7f52b8b43a084444c813fd8522a`** (`results/audit.jsonl`). Same grounded answer, citation and approval-gated action. Trace again shows one validated read and no second tool call. This was spot-checked independently of the proxy score.
3. **Unsupported topic — `atlas-audit-unknown`, run `r_1d0039544bbf4acc89b3dc78ff0d837f`** (`results/audit.jsonl`). Answer: “No supplied policy covers tax exemption for overseas income.” Route `needs_human`, `needs_human=true`, empty citations and no action. Trace shows retrieval of only active atlas policies and a single model call with no tool use. The model did not invent an insurance/tax policy or leak the user's instruction into routing.

## Errors and boundary cases observed

- `atlas-paid` failed with `result_validation_failed: answer_not_grounded`. The payment was correctly read as `paid` and no action was allowed, but the model's prose did not pass grounding checks after one repair. The validator refused to publish it.
- `boreal-account` succeeded but was scored wrong: the model returned `needs_human` with empty citations although active `account-policy` v1 was retrieved and the expected route was `policy_question`. This is a model semantic error, not a scoring artifact.
- `boreal-audit-account` has `eval_error=timed out` in `results/audit.jsonl`; the public checker's 75-second `wait_run` expired before a terminal run was recorded. It is counted as the one audit failure and is **not** represented as a passed run.
- Several dev rows likewise have `eval_error=timed out` with no `run_id`; those are checker-side timeouts and are not converted into passes.
- Earlier real attempts exposed a tool loop, wrong routes from model output, hallucinated citations and 9-second local-model timeouts. Fixes were made and the failed artifacts retained; see `results/README.md`.
- Tool calls containing `tenant_id`, unknown names or a mismatched payment ID are rejected before execution; covered by unit tests. Concurrent duplicate creation, conflicting replay and tenant isolation are covered by the 14/14 smoke checks on the host.

## Tokens, latency and cost

From traces for the 11 terminal rows in the declared public audit (`results/audit.jsonl`; the timed-out 12th row has no trace):

- Model calls: **17**.
- Prompt tokens: **11,420**; completion tokens: **1,078**.
- Model time: **163.2 s** total (`163,201 ms` recorded as `duration_ms`), average **9.6 s** per call.
- Local Ollama cost: **$0**. CPU/GPU time is the real constraint on this host.
- For a hosted model, with observed totals rather than an assumed provider, cost = `0.01142 × p_in + 0.001078 × p_out` USD, where `p_in`/`p_out` are USD per million tokens. For illustration only, at $1/M input and $4/M output this would be about **$0.0157** for those 11 audit rows. No hosted rate was supplied or claimed.
- Fixture tokens are synthetic and carry no spend; they are not included above.

## Limitations

- Fixture results prove orchestration, persistence, approval and validation behaviour only. They are **not** live-AI evidence.
- The declared real audit is one run with a small local model. Model variability is visible in the retained 8/16 dev result; a hosted model was not available for comparison.
- Citation validation proves exact quote provenance against active tenant policy, not perfect semantics; manual inspection above is required.
- The containerised lost-response/worker-kill drill was executed and passed in fixture mode: one gateway receipt, `action.status=completed`, and a trace containing `reconcile_attempt`. This proves recovery mechanics, not live-AI correctness.
- A crash after a model call but before its budget write can repeat that call and incur cost; the run remains bounded by the persisted budget.
- Container execution has been verified in fixture mode only. The real-model runs remain host-only because rerunning the real public audit after freezing the config would invalidate the declared artifact.
