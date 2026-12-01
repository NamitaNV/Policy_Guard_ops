# Reproducible failure/recovery drill: lost write response + worker crash.
$ErrorActionPreference = 'Stop'
$api = 'http://localhost:8090'
$kit = 'http://localhost:8091'
$auth = @{Authorization = 'Bearer atlas-reviewer-key'; 'Content-Type' = 'application/json'}

function Get-Run($rid) {
    Invoke-RestMethod "$api/v1/runs/$rid" -Headers $auth
}

Write-Host '== submit held payment =='
$body = @{request_id = 'drill-' + [guid]::NewGuid().ToString('N'); message = 'Please check my held payout.'; payment_id = 'pay_held'} | ConvertTo-Json
$created = Invoke-RestMethod "$api/v1/runs" -Method Post -Body $body -Headers $auth
$rid = $created.run_id
Write-Host "run=$rid status=$($created.status)"

Write-Host '== wait for proposal =='
$proposal = $null
for ($i = 0; $i -lt 150; $i++) {
    $run = Get-Run $rid
    if ($run.action -and $run.action.status -eq 'pending_approval') { $proposal = $run.action; break }
    Start-Sleep -Milliseconds 300
}
if (-not $proposal) { throw 'No pending action appeared' }
Write-Host "action=$($proposal.action_id) hash=$($proposal.payload_hash)"

Write-Host '== approve =='
$approval = @{action_id = $proposal.action_id; payload_hash = $proposal.payload_hash} | ConvertTo-Json
$approved = Invoke-RestMethod "$api/v1/runs/$rid/approve" -Method Post -Body $approval -Headers $auth
Write-Host "approval status=$($approved.status)"

Write-Host '== arm lost-response fault and kill worker =='
$fault = @{write_fault = 'commit_then_disconnect'} | ConvertTo-Json
Invoke-RestMethod "$kit/__admin/config" -Method Post -Body $fault `
    -Headers @{Authorization = 'Bearer kit-admin-token'; 'Content-Type' = 'application/json'} | Out-Null
docker compose kill worker
docker compose up -d worker

Write-Host '== wait for recovery =='
for ($i = 0; $i -lt 250; $i++) {
    $run = Get-Run $rid
    if ($run.action.status -in @('completed', 'failed')) { break }
    Start-Sleep -Milliseconds 300
}
Write-Host "final action status=$($run.action.status)"
Write-Host "receipt=$($run.action.receipt.receipt_id)"

$audit = Invoke-RestMethod "$kit/__admin/audit" -Headers @{Authorization = 'Bearer kit-admin-token'}
$effects = @($audit.receipts | Where-Object { $_.action_id -eq $proposal.action_id }).Count
Write-Host "external effects=$effects"

$trace = Invoke-RestMethod "$api/v1/runs/$rid/trace" -Headers $auth
$trace.events | Select-Object sequence, type | Format-Table -AutoSize

if ($run.action.status -ne 'completed' -or $effects -ne 1) {
    throw "Drill failed: status=$($run.action.status) effects=$effects"
}
Write-Host 'DRILL PASS: one effect, action completed after worker crash' -ForegroundColor Green
