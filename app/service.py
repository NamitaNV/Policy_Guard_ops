"""Application boundary used by both HTTP routes and tests."""
from __future__ import annotations

import hmac
from typing import Any

from pydantic import ValidationError

from .config import settings
from .db import append_event
from .schemas import ApprovalCreate, RunCreate
from .util import canonical_json, iso, new_id, request_fingerprint, token_hash


class HttpError(Exception):
    def __init__(
        self, status: int, code: str, message: str, headers: dict[str, str] | None = None
    ):
        self.status = status
        self.body = {"error": code, "message": message}
        self.headers = headers or {}
        super().__init__(message)


def authenticate(conn, authorization: str | None) -> dict[str, str] | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization[7:]
    if not token or len(token) > 256:
        return None
    row = conn.execute(
        "SELECT tenant_id, role FROM auth_tokens WHERE token_hash=%s",
        (token_hash(token),),
    ).fetchone()
    if not row:
        return None
    return {"tenant_id": row["tenant_id"], "role": row["role"], "token_hash": token_hash(token)}


def require_role(identity: dict[str, str], role: str) -> None:
    if identity["role"] != role:
        raise HttpError(403, "forbidden", f"role {role} required")


def create_run(conn, tenant_id: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if not isinstance(payload, dict):
        raise HttpError(400, "invalid_body", "body must be a JSON object")
    if len(canonical_json(payload).encode("utf-8")) > settings.max_body_bytes:
        raise HttpError(413, "body_too_large", "request body exceeds limit")
    if "payment_id" in payload and payload["payment_id"] is None:
        raise HttpError(400, "invalid_payment_id", "payment_id must be omitted or a string")
    try:
        body = RunCreate.model_validate(payload)
    except ValidationError as exc:
        raise HttpError(400, "invalid_request", "invalid request fields") from exc

    pending = conn.execute(
        "SELECT COUNT(*) AS n FROM runs WHERE status IN ('queued','running')"
    ).fetchone()
    if pending and int(pending["n"]) >= settings.max_pending_runs:
        raise HttpError(
            429, "queue_full", "work queue is full", {"Retry-After": "2"}
        )

    present = "payment_id" in payload
    fingerprint = request_fingerprint(body.message, body.payment_id, present)
    row = conn.execute(
        """
        INSERT INTO runs (run_id, tenant_id, request_id, fingerprint, message, payment_id,
                          status, budget, next_attempt_at)
        VALUES (%s,%s,%s,%s,%s,%s,'queued',%s::jsonb,now())
        ON CONFLICT (tenant_id, request_id) DO NOTHING
        RETURNING run_id, status
        """,
        (
            new_id("r_"),
            tenant_id,
            body.request_id,
            fingerprint,
            body.message,
            body.payment_id,
            canonical_json({"model_requests": 0, "read_calls": 0, "repairs": 0}),
        ),
    ).fetchone()
    if row:
        append_event(
            conn,
            row["run_id"],
            tenant_id,
            "request_accepted",
            {"request_id": body.request_id, "fingerprint": fingerprint,
             "payment_id_present": present, "status": "queued"},
        )
        return 202, {"run_id": row["run_id"], "status": row["status"]}

    existing = conn.execute(
        "SELECT run_id, fingerprint, status FROM runs WHERE tenant_id=%s AND request_id=%s",
        (tenant_id, body.request_id),
    ).fetchone()
    if not existing or not hmac.compare_digest(existing["fingerprint"], fingerprint):
        raise HttpError(409, "idempotency_conflict", "request_id reused with different inputs")
    append_event(
        conn,
        existing["run_id"],
        tenant_id,
        "request_replayed",
        {"request_id": body.request_id, "fingerprint": fingerprint},
    )
    return 200, {"run_id": existing["run_id"], "status": existing["status"]}


def _action_view(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    view = {
        "action_id": row["action_id"],
        "payload_hash": row["payload_hash"],
        "status": row["status"],
    }
    if row["status"] == "completed" and row["receipt"]:
        view["receipt"] = row["receipt"]
    return view


def get_run_view(conn, tenant_id: str, run_id: str) -> dict[str, Any]:
    run = conn.execute(
        "SELECT * FROM runs WHERE run_id=%s AND tenant_id=%s", (run_id, tenant_id)
    ).fetchone()
    if not run:
        raise HttpError(404, "not_found", "run not found")
    action = conn.execute(
        "SELECT * FROM actions WHERE run_id=%s AND tenant_id=%s", (run_id, tenant_id)
    ).fetchone()
    return {
        "run_id": run["run_id"],
        "status": run["status"],
        "result": run["result"],
        "action": _action_view(action),
        "error": run["error"],
    }


def approve_action(
    conn, tenant_id: str, identity: dict[str, str], run_id: str, payload: dict[str, Any]
) -> tuple[int, dict[str, Any]]:
    require_role(identity, "reviewer")
    try:
        body = ApprovalCreate.model_validate(payload)
    except ValidationError as exc:
        raise HttpError(400, "invalid_approval", "invalid approval fields") from exc
    run = conn.execute(
        "SELECT run_id FROM runs WHERE run_id=%s AND tenant_id=%s", (run_id, tenant_id)
    ).fetchone()
    if not run:
        raise HttpError(404, "not_found", "run not found")
    action = conn.execute(
        "SELECT * FROM actions WHERE run_id=%s AND tenant_id=%s", (run_id, tenant_id)
    ).fetchone()
    if not action:
        raise HttpError(409, "no_action", "no approvable proposal")
    if not hmac.compare_digest(action["action_id"], body.action_id):
        raise HttpError(409, "action_mismatch", "action identity mismatch")
    if not hmac.compare_digest(action["payload_hash"], body.payload_hash):
        raise HttpError(409, "hash_mismatch", "payload hash mismatch")
    if action["status"] != "pending_approval":
        if action["status"] in ("approved", "executing", "completed"):
            return 200, _action_view(action) or {}
        raise HttpError(409, "not_approvable", "action is not approvable")

    updated = conn.execute(
        """
        UPDATE actions
           SET status='approved', approver_hash=%s, approver_role='reviewer',
               approved_at=now(), lease_until=NULL, next_attempt_at=now(), updated_at=now()
         WHERE action_id=%s AND status='pending_approval'
        RETURNING *
        """,
        (identity["token_hash"], action["action_id"]),
    ).fetchone()
    if not updated:
        current = conn.execute(
            "SELECT * FROM actions WHERE action_id=%s", (action["action_id"],)
        ).fetchone()
        return 200, _action_view(current) or {}
    append_event(
        conn,
        run_id,
        tenant_id,
        "approval_committed",
        {
            "action_id": action["action_id"],
            "payload_hash": action["payload_hash"],
            "approver_role": "reviewer",
            "approver_hash_prefix": identity["token_hash"][:12],
            "idempotency_key": action["idempotency_key"],
        },
    )
    return 202, _action_view(updated) or {}


def get_trace(conn, tenant_id: str, run_id: str) -> dict[str, Any]:
    run = conn.execute(
        "SELECT run_id FROM runs WHERE run_id=%s AND tenant_id=%s", (run_id, tenant_id)
    ).fetchone()
    if not run:
        raise HttpError(404, "not_found", "run not found")
    rows = conn.execute(
        """
        SELECT seq, at, type, data FROM trace_events
         WHERE run_id=%s AND tenant_id=%s ORDER BY seq
        """,
        (run_id, tenant_id),
    ).fetchall()
    return {
        "run_id": run_id,
        "events": [
            {"sequence": r["seq"], "type": r["type"], "at": iso(r["at"]), "data": r["data"]}
            for r in rows
        ],
    }
