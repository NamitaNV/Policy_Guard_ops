from __future__ import annotations

import uuid

from app import db
from app.seed import seed


def fresh_db() -> None:
    db.migrate()
    seed()


def unique(prefix: str = "t") -> str:
    return prefix + uuid.uuid4().hex[:16]


def identity(token: str = "Bearer atlas-reviewer-key") -> dict[str, str]:
    from app.service import authenticate

    with db.connection() as conn:
        result = authenticate(conn, token)
    assert result is not None, "fixture auth tokens missing"
    return result
