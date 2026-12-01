# Design: one million requests/day

**Peak assumption.** 1M/day is ~11.6 req/s average. I assume a 4× daily peak of ~46 req/s, with short bursts to 100 req/s. Each run issues at most 6 model requests and 3 read-tool calls; assume 2 model calls and 1 tool read typical.

**Model concurrency and tokens.** Cap model concurrency at 20 in-flight calls with a semaphore, leaving headroom for the gateway. At 46 req/s × 2 calls × ~1,200 prompt + 300 completion tokens ≈ 138k input and 34.5k output tokens/s. At $1/M input and $4/M output (illustrative, not a supplied rate) that is ~$0.17/s or ~$15k/day, so token budget and caching matter more than framework choice. Only retrieved active-policy chunks (≤4 items) enter the prompt; no cross-tenant corpus.

**Queue and DB bottleneck.** PostgreSQL is the queue: `claim_run`/`claim_action` use `FOR UPDATE SKIP LOCKED`, so Workers scale horizontally without a broker. The likely bottleneck is connection count and index maintenance on `runs(status,next_attempt_at,created_at)` and `actions(status,next_attempt_at,approved_at)`, not the HTTP API. At this rate I would cap pool size (e.g. 20 per process), batch trace inserts, and partition `trace_events` by month. Admission is bounded: return 429/503 with `Retry-After` when the pending queue exceeds a threshold rather than accepting unbounded work. Model calls are the slowest resource; per-tenant fairness queues would be the next guard against one tenant monopolising workers.

**Metrics watched.** Ack latency (p50/p95), run completion latency and queue wait, claims/sec and reclaim count, model requests and retries per run, 429 rate, tool errors and reconciliations, terminal failure codes, external effect count per action (must equal 1), DB connections and lock wait, trace write latency, and token/cost per successful run. Alerts on lease reclaims, action `failed`, and effect-count deviations.

**Next change.** Add a bounded admission controller backed by a DB-visible counter and a per-tenant token bucket, then move trace events to batched writes. This protects the model pool and DB during bursts without changing the state machine or approval guarantees.
