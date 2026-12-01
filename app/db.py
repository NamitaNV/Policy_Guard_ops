"""PostgreSQL is the single source of truth for runs, jobs, approvals and traces."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row

from .config import settings
from .util import iso, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS auth_tokens (
    token_hash TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('reader','reviewer')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documents (
    tenant_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    authority TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    PRIMARY KEY (tenant_id, document_id, version)
);
CREATE INDEX IF NOT EXISTS documents_active_idx
    ON documents (tenant_id, status, authority);

CREATE TABLE IF NOT EXISTS payments (
    tenant_id TEXT NOT NULL,
    payment_id TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (tenant_id, payment_id)
);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    message TEXT NOT NULL,
    payment_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('queued','running','succeeded','failed')),
    result JSONB,
    error JSONB,
    budget JSONB NOT NULL DEFAULT '{}'::jsonb,
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_until TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    processing_deadline TIMESTAMPTZ,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, request_id)
);
CREATE INDEX IF NOT EXISTS runs_claim_idx
    ON runs (status, next_attempt_at, created_at);
CREATE INDEX IF NOT EXISTS runs_tenant_idx ON runs (tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS actions (
    action_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL UNIQUE REFERENCES runs(run_id),
    tenant_id TEXT NOT NULL,
    type TEXT NOT NULL,
    payment_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    payload_hash TEXT NOT NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    status TEXT NOT NULL CHECK (status IN
        ('pending_approval','approved','executing','completed','failed')),
    approver_hash TEXT,
    approver_role TEXT,
    approved_at TIMESTAMPTZ,
    idempotency_key TEXT NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 128),
    receipt JSONB,
    execute_attempts INTEGER NOT NULL DEFAULT 0,
    lease_until TIMESTAMPTZ,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS actions_claim_idx
    ON actions (status, next_attempt_at, approved_at);

CREATE TABLE IF NOT EXISTS trace_events (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    tenant_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    at TIMESTAMPTZ NOT NULL,
    type TEXT NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY (run_id, seq)
);
CREATE INDEX IF NOT EXISTS trace_tenant_idx ON trace_events (tenant_id, run_id, seq);
"""

DEFAULT_BUDGET: dict[str, Any] = {
    "model_requests": 0,
    "read_calls": 0,
    "repairs": 0,
    "tool_called": False,
    "tool_status": None,
    "tool_payment_id": None,
    "repair_note": None,
    "last_validation_errors": [],
    "queue_wait_ms": None,
    "provider": None,
    "usage": [],
}


def connect() -> psycopg.Connection:
    return psycopg.connect(settings.database_url, row_factory=dict_row, autocommit=False)


@contextmanager
def connection() -> Iterator[psycopg.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def migrate(conn: psycopg.Connection | None = None) -> None:
    if conn is not None:
        conn.execute(SCHEMA)
        conn.commit()
        return
    with connection() as own:
        own.execute(SCHEMA)


def healthcheck() -> bool:
    try:
        with connection() as conn:
            row = conn.execute("SELECT 1 AS ok").fetchone()
            return bool(row and row["ok"])
    except Exception:
        return False


def append_event(
    conn: psycopg.Connection,
    run_id: str,
    tenant_id: str,
    event_type: str,
    data: dict[str, Any] | None = None,
) -> int:
    """Append a persisted, ordered, tenant-scoped trace event (whitelisted data only)."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (run_id,))
    row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM trace_events WHERE run_id = %s",
        (run_id,),
    ).fetchone()
    seq = int(row["next_seq"])
    payload = dict(data or {})
    payload.setdefault("tenant_id", tenant_id)
    conn.execute(
        "INSERT INTO trace_events (run_id, tenant_id, seq, at, type, data) "
        "VALUES (%s,%s,%s,%s,%s,%s::jsonb)",
        (run_id, tenant_id, seq, utcnow(), event_type, _dumps(payload)),
    )
    return seq


def _dumps(value: Any) -> str:
    from .util import canonical_json

    return canonical_json(value)


def default_budget() -> dict[str, Any]:
    import copy

    return copy.deepcopy(DEFAULT_BUDGET)


def save_budget(conn: psycopg.Connection, run_id: str, budget: dict[str, Any]) -> None:
    with connection() as own:
        own.execute(
            "UPDATE runs SET budget=%s::jsonb, updated_at=now() WHERE run_id=%s",
            (_dumps(budget), run_id),
        )


def claim_run(conn: psycopg.Connection, limit: int = 1) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        WITH picked AS (
            SELECT run_id FROM runs
            WHERE status IN ('queued','running')
              AND (lease_until IS NULL OR lease_until <= now())
              AND next_attempt_at <= now()
            ORDER BY created_at
            FOR UPDATE SKIP LOCKED
            LIMIT %s
        )
        UPDATE runs r
           SET status='running',
               attempts=r.attempts+1,
               lease_until=now() + %s * interval '1 second',
               started_at=COALESCE(r.started_at, now()),
               processing_deadline=COALESCE(r.processing_deadline,
                                            now() + %s * interval '1 second'),
               updated_at=now()
          FROM picked p
         WHERE r.run_id=p.run_id
        RETURNING r.*
        """,
        (limit, settings.lease_seconds, settings.processing_deadline_s),
    ).fetchall()
    conn.commit()
    return [dict(r) for r in rows]


def renew_run_lease(run_id: str) -> None:
    with connection() as conn:
        conn.execute(
            "UPDATE runs SET lease_until=now() + %s * interval '1 second' "
            "WHERE run_id=%s AND status='running'",
            (settings.lease_seconds, run_id),
        )


def claim_action(conn: psycopg.Connection, limit: int = 1) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        WITH picked AS (
            SELECT action_id FROM actions
            WHERE status IN ('approved','executing')
              AND (lease_until IS NULL OR lease_until <= now())
              AND next_attempt_at <= now()
            ORDER BY approved_at, created_at
            FOR UPDATE SKIP LOCKED
            LIMIT %s
        )
        UPDATE actions a
           SET status='executing',
               execute_attempts=a.execute_attempts+1,
               lease_until=now() + %s * interval '1 second',
               updated_at=now()
          FROM picked p
         WHERE a.action_id=p.action_id
        RETURNING a.*
        """,
        (limit, settings.lease_seconds),
    ).fetchall()
    conn.commit()
    return [dict(r) for r in rows]


def renew_action_lease(action_id: str) -> None:
    with connection() as conn:
        conn.execute(
            "UPDATE actions SET lease_until=now() + %s * interval '1 second' "
            "WHERE action_id=%s AND status='executing'",
            (settings.lease_seconds, action_id),
        )


def run_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "tenant_id": row["tenant_id"],
        "status": row["status"],
        "result": row["result"],
        "error": row["error"],
        "budget": row["budget"],
        "attempts": row["attempts"],
        "payment_id": row["payment_id"],
        "created_at": iso(row["created_at"]),
        "updated_at": iso(row["updated_at"]),
        "processing_deadline": iso(row["processing_deadline"]),
    }


def backoff_seconds(attempt: int) -> float:
    return float(min(10, 2 ** max(0, attempt - 1)))


def future_from_now(seconds: float):
    return utcnow() + timedelta(seconds=seconds)
