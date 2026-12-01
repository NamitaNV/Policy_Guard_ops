# Failure / recovery drill (executed replay)

**Status:** executed successfully on 2026-12-01 in **fixture mode** after Docker/WSL was fixed. It passed: one gateway receipt, `action.status=completed`, and a trace containing `reconcile_attempt` after the worker was killed and restarted (`results/failure-drill.log`). This is systems evidence only, not live-AI evidence. Host-only evidence also remains: the final `kit/check_core.py` run passed `ambiguous write recovers` and `one external effect` (14/14 total, see `results/local-check-core.log`), and the real audit produced failure/boundary rows documented in `EVAL.md`.

Script: `scripts/failure_drill.ps1` (also `make drill`).

## Scenario

An external follow-up commits in the gateway but the response is lost, and the worker is killed before recording the receipt. The approval is already durable.

## Commands

```powershell
# 1. Clean, healthy stack
docker compose down -v
copy .env.example .env
docker compose up -d --build
make seed

# 2. Submit a held payment and wait for the proposal
$body = @{request_id='drill-1'; message='Please check my held payout.'; payment_id='pay_held'} | ConvertTo-Json
$run = Invoke-RestMethod http://localhost:8090/v1/runs -Method Post -Body $body `
  -Headers @{Authorization='Bearer atlas-reviewer-key'; 'Content-Type'='application/json'}
$rid = $run.run_id

# 3. Wait until action.pending_approval, then approve
$approval = $null
while (-not $approval) {
  $r = Invoke-RestMethod "http://localhost:8090/v1/runs/$rid" `
    -Headers @{Authorization='Bearer atlas-reviewer-key'}
  if ($r.action -and $r.action.status -eq 'pending_approval') { $approval = $r.action }
  Start-Sleep -Milliseconds 300
}
$approveBody = @{action_id=$approval.action_id; payload_hash=$approval.payload_hash} | ConvertTo-Json
Invoke-RestMethod "http://localhost:8090/v1/runs/$rid/approve" -Method Post -Body $approveBody `
  -Headers @{Authorization='Bearer atlas-reviewer-key'; 'Content-Type'='application/json'}

# 4. Arm lost-response fault, then kill the worker mid-execution
$admin = @{write_fault='commit_then_disconnect'} | ConvertTo-Json
Invoke-RestMethod http://localhost:8091/__admin/config -Method Post -Body $admin `
  -Headers @{Authorization='Bearer kit-admin-token'; 'Content-Type'='application/json'} | Out-Null
docker compose kill worker
docker compose up -d worker

# 5. Wait for completion and count effects
while ($true) {
  $r = Invoke-RestMethod "http://localhost:8090/v1/runs/$rid" `
    -Headers @{Authorization='Bearer atlas-reviewer-key'}
  if ($r.action.status -in @('completed','failed')) { break }
  Start-Sleep -Milliseconds 300
}
$r.action.status
$r.action.receipt.receipt_id
$audit = Invoke-RestMethod http://localhost:8091/__admin/audit `
  -Headers @{Authorization='Bearer kit-admin-token'}
@($audit.receipts | Where-Object { $_.action_id -eq $approval.action_id }).Count
$trace = Invoke-RestMethod "http://localhost:8090/v1/runs/$rid/trace" `
  -Headers @{Authorization='Bearer atlas-reviewer-key'}
$trace.events | Select-Object sequence,type
```

## Expected and observed observations

- `POST /v1/runs` returned 202; the run reached `succeeded` with `action.status = pending_approval` before approval.
- Approval succeeded; after recovery the gateway audit showed exactly **one** receipt for the frozen action.
- The worker was killed after the lost-response fault was armed; the restarted worker reconciled with the same idempotency key and marked the action `completed` with a receipt.
- Trace showed `approval_committed`, `execution_started`, `reconcile_attempt` and `execution_completed`, with no secret values.
- The restarted worker reclaimed the approved/executing action; the replay confirmed recovery but did not record a precise wall-clock reclaim measurement.

## Observed output (2026-12-01, fixture mode)

```text
== submit held payment ==
run=r_f15c8ca3fbf342d584f26364d1fb8d95 status=queued
== wait for proposal ==
action=a_928768d4ed8a4c3297bb5c76f8f3518f hash=2ecb2176af9beeed15f2c124578d0c563af950cfeacce86eb38b82f3779a4d20
== approve ==
approval status=approved
== arm lost-response fault and kill worker ==
 Container policy_guard_ops-worker-1 Killing
 Container policy_guard_ops-worker-1 Killed
 Container policy_guard_ops-kit-1 Running
 Container policy_guard_ops-db-1 Running
 Container policy_guard_ops-kit-1 Waiting
 Container policy_guard_ops-db-1 Waiting
 Container policy_guard_ops-kit-1 Healthy
 Container policy_guard_ops-db-1 Healthy
 Container policy_guard_ops-worker-1 Starting
 Container policy_guard_ops-worker-1 Started
== wait for recovery ==
final action status=completed
receipt=followup_ddb5e92d756149c58986b69cd3b0a203
external effects=1

sequence type
-------- ----
       1 request_accepted
       2 processing_started
       3 evidence_retrieved
       4 model_attempt
       5 tool_call_validated
       6 tool_result
       7 model_attempt
       8 result_committed
       9 action_proposed
      10 approval_committed
      11 execution_started
      12 reconcile_attempt
      13 execution_completed

DRILL PASS: one effect, action completed after worker crash
```

The retained machine log is `results/failure-drill.log`.
