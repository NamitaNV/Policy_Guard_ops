"""Small, dependency-free helpers used by every layer."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def canonical_json(value: Any) -> str:
    """Deterministic canonicalization: sorted keys, compact separators, UTF-8 safe."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(value: str | bytes) -> str:
    data = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(data).hexdigest()


def token_hash(token: str) -> str:
    return sha256_hex("auth:" + token)


def request_fingerprint(message: str, payment_id: str | None, payment_present: bool) -> str:
    """Absent payment_id is distinct from an explicit value; canonical and stable."""
    payload = {
        "message": message,
        "payment_id": payment_id if payment_present else None,
        "payment_id_present": payment_present,
        "schema": "policyguard-request-v1",
    }
    return sha256_hex(canonical_json(payload))


def action_payload_hash(payload: dict[str, str]) -> str:
    """Hash the exact immutable arguments frozen at proposal time."""
    frozen = {
        "type": payload["type"],
        "tenant_id": payload["tenant_id"],
        "payment_id": payload["payment_id"],
        "reason": payload["reason"],
        "schema": "policyguard-action-v1",
    }
    return sha256_hex(canonical_json(frozen))


def stable_idempotency_key(action_id: str, tenant_id: str, payment_id: str) -> str:
    """One stable external key per action; safe characters and length <= 128."""
    return "pg-" + sha256_hex(f"{tenant_id}|{action_id}|{payment_id}")[:40]


def parse_retry_after(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        return max(0.0, min(30.0, float(value.strip())))
    except (ValueError, AttributeError):
        from email.utils import parsedate_to_datetime

        try:
            when = parsedate_to_datetime(value)
            delta = when - utcnow()
            return max(0.0, min(30.0, delta.total_seconds()))
        except Exception:
            return 0.0


def safe_error(message: str, limit: int = 300) -> str:
    """Trace/error text must never carry credentials or model chain-of-thought."""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", str(message))
    return text[:limit]


def new_id(prefix: str) -> str:
    import uuid

    return prefix + uuid.uuid4().hex
