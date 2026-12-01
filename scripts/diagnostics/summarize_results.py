"""Temporary summarizer for evaluation JSONL files."""
from __future__ import annotations

import json
from pathlib import Path

for name in ("dev.jsonl", "audit.jsonl"):
    path = Path("results") / name
    print(f"=== {name} ===")
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        run = row.get("run") or {}
        result = run.get("result") or {}
        error = run.get("error")
        problems = row.get("problems")
        cites = ",".join(
            f"{c.get('document_id', '?')}:{c.get('version')}"
            for c in result.get("citations") or []
        )
        print(
            row["case_id"],
            "PASS" if row.get("passed") else "FAIL",
            problems,
            f"{row.get('seconds')}s",
            f"status={run.get('status')}",
            f"error={json.dumps(error)[:260]}" if error else "",
            f"route={result.get('route')}",
            f"pay={result.get('payment_status')}",
            f"human={result.get('needs_human')}",
            f"act={bool(result.get('proposed_action'))}",
            f"cites={cites}",
        )
