"""Exactly-once external effect using a frozen payload and stable gateway key."""
from __future__ import annotations

import time
from typing import Any

from .config import settings
from .db import append_event, backoff_seconds, future_from_now
from .tools import (
    GatewayClient,
    ToolError,
    ToolRateLimited,
    ToolTransient,
    WriteConflict,
    WriteRejected,
)
from .util import action_payload_hash, canonical_json, safe_error


class ActionProcessor:
    def __init__(self, conn, action: dict[str, Any], gateway: GatewayClient | None = None):
        self.conn = conn
        self.action = action
        self.gateway = gateway or GatewayClient()
        self.action_id = action["action_id"]
        self.run_id = action["run_id"]
        self.tenant_id = action["tenant_id"]

    def _event(self, event_type: str, data: dict[str, Any] | None = None) -> None:
        append_event(self.conn, self.run_id, self.tenant_id, event_type, data)
        self.conn.commit()

    def process(self) -> None:
        self._event(
            "execution_started",
            {
                "action_id": self.action_id,
                "payload_hash": self.action["payload_hash"],
                "idempotency_key": self.action["idempotency_key"],
                "execute_attempt": self.action["execute_attempts"],
            },
        )
        try:
            self._execute()
        except Exception as exc:
            self._retry_or_fail("execution_error", safe_error(type(exc).__name__))

    def _execute(self) -> None:
        action = self.action
        run = self.conn.execute(
            "SELECT status FROM runs WHERE run_id=%s AND tenant_id=%s",
            (self.run_id, self.tenant_id),
        ).fetchone()
        if not run or run["status"] != "succeeded":
            self._fail("run_not_succeeded", "run is not in a terminal success state")
            return

        frozen = {
            "type": action["type"],
            "tenant_id": self.tenant_id,
            "payment_id": action["payment_id"],
            "reason": action["reason"],
        }
        if action_payload_hash(frozen) != action["payload_hash"]:
            self._fail("payload_hash_mismatch", "frozen arguments do not match stored hash")
            return

        payment = self.conn.execute(
            "SELECT status FROM payments WHERE tenant_id=%s AND payment_id=%s",
            (self.tenant_id, action["payment_id"]),
        ).fetchone()
        if not payment or payment["status"] != "held":
            self._fail("payment_not_held", "application policy refuses non-held payment")
            return

        try:
            receipt = self.gateway.create_followup(
                tenant_id=self.tenant_id,
                payment_id=action["payment_id"],
                reason=action["reason"],
                action_id=self.action_id,
                idempotency_key=action["idempotency_key"],
            )
        except ToolRateLimited as exc:
            self._event("execution_retry", {"reason": "rate_limited", "retry_after": exc.retry_after})
            self._retry_or_fail(
                "rate_limited", "gateway rate limit", delay=exc.retry_after
            )
            return
        except WriteConflict:
            receipt = self._reconcile("write_conflict")
            if receipt is None:
                self._retry_or_fail("write_conflict_unresolved", "receipt not yet visible")
            else:
                self._complete(receipt, reconciled=True)
            return
        except (ToolTransient, WriteRejected, ToolError) as exc:
            receipt = self._reconcile(safe_error(type(exc).__name__))
            if receipt is not None:
                self._complete(receipt, reconciled=True)
            elif isinstance(exc, (WriteRejected, ToolError)):
                self._fail("write_rejected", safe_error(str(exc)))
            else:
                self._retry_or_fail("write_response_lost", "ambiguous external result")
            return
        self._complete(receipt, reconciled=False)

    def _reconcile(self, reason: str) -> dict[str, Any] | None:
        try:
            receipt = self.gateway.get_receipt(
                self.tenant_id, self.action["idempotency_key"]
            )
        except (ToolTransient, ToolError, ToolRateLimited):
            self._event("reconcile_inconclusive", {"reason": reason[:80]})
            return None
        self._event(
            "reconcile_attempt",
            {"reason": reason[:80], "receipt_found": receipt is not None,
             "idempotency_key": self.action["idempotency_key"]},
        )
        return receipt

    def _complete(self, receipt: dict[str, Any], reconciled: bool) -> None:
        self.conn.execute(
            """
            UPDATE actions
               SET status='completed', receipt=%s::jsonb, lease_until=NULL,
                   next_attempt_at=now(), last_error=NULL, updated_at=now()
             WHERE action_id=%s AND status='executing'
            """,
            (canonical_json(receipt), self.action_id),
        )
        append_event(
            self.conn,
            self.run_id,
            self.tenant_id,
            "execution_completed",
            {
                "action_id": self.action_id,
                "idempotency_key": self.action["idempotency_key"],
                "receipt_id": receipt.get("receipt_id"),
                "reconciled": reconciled,
            },
        )
        self.conn.commit()

    def _retry_or_fail(self, code: str, message: str, delay: float | None = None) -> None:
        attempt = int(self.action["execute_attempts"])
        if attempt >= settings.max_execute_attempts:
            self._fail(code, message)
            return
        delay = delay if delay is not None else backoff_seconds(attempt)
        self.conn.execute(
            """
            UPDATE actions
               SET status='executing', lease_until=NULL, next_attempt_at=%s,
                   last_error=%s, updated_at=now()
             WHERE action_id=%s AND status='executing'
            """,
            (future_from_now(delay), safe_error(code + ":" + message), self.action_id),
        )
        self._event(
            "execution_retry_scheduled",
            {"action_id": self.action_id, "attempt": attempt,
             "delay_seconds": delay, "reason": safe_error(code)},
        )

    def _fail(self, code: str, message: str) -> None:
        self.conn.execute(
            """
            UPDATE actions
               SET status='failed', lease_until=NULL, next_attempt_at=now(),
                   last_error=%s, updated_at=now()
             WHERE action_id=%s AND status='executing'
            """,
            (safe_error(code + ":" + message), self.action_id),
        )
        self._event(
            "execution_failed",
            {"action_id": self.action_id, "code": code, "message": safe_error(message)},
        )
