"""Idempotent import of the selected fixture folder; safe to repeat after fact changes."""
from __future__ import annotations

import json
from pathlib import Path

from . import db
from .config import settings


def data_directory() -> Path:
    primary = Path(settings.data_dir)
    if (primary / "documents.json").exists():
        return primary
    fallback = Path(__file__).resolve().parent.parent / "kit" / "data"
    return fallback


def _sync_auth(conn, tokens: dict[str, dict[str, str]]) -> int:
    from .util import token_hash

    keys = list(tokens)
    for token, meta in tokens.items():
        conn.execute(
            """
            INSERT INTO auth_tokens (token_hash, tenant_id, role) VALUES (%s,%s,%s)
            ON CONFLICT (token_hash) DO UPDATE SET tenant_id=EXCLUDED.tenant_id,
                                                   role=EXCLUDED.role
            """,
            (token_hash(token), meta["tenant_id"], meta["role"]),
        )
    hashes = [token_hash(k) for k in keys]
    if hashes:
        conn.execute("DELETE FROM auth_tokens WHERE NOT (token_hash = ANY(%s))", (hashes,))
    else:
        conn.execute("DELETE FROM auth_tokens")
    return len(tokens)


def ensure_auth_from_data_dir(conn) -> int:
    """API startup fallback so auth works even before an explicit seed."""
    row = conn.execute("SELECT COUNT(*) AS n FROM auth_tokens").fetchone()
    if row and int(row["n"]) > 0:
        return 0
    path = data_directory() / "auth.json"
    if not path.exists():
        return 0
    count = _sync_auth(conn, json.loads(path.read_text(encoding="utf-8")))
    conn.commit()
    return count


def seed(conn=None, directory: Path | None = None) -> dict[str, int]:
    """Upsert all fixture facts and remove stale facts from the same tenants."""
    path = directory or data_directory()
    documents = json.loads((path / "documents.json").read_text(encoding="utf-8"))
    payments = json.loads((path / "payments.json").read_text(encoding="utf-8"))
    tokens = json.loads((path / "auth.json").read_text(encoding="utf-8"))
    counts = {"documents": len(documents), "payments": len(payments), "auth": 0}

    if conn is None:
        with db.connection() as own:
            return seed(own, path)

    db.migrate(conn)
    doc_tenants = sorted({d["tenant_id"] for d in documents})
    pay_tenants = sorted({p["tenant_id"] for p in payments})

    for doc in documents:
        conn.execute(
            """
            INSERT INTO documents (tenant_id,document_id,version,status,authority,title,text)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (tenant_id,document_id,version) DO UPDATE SET
                status=EXCLUDED.status, authority=EXCLUDED.authority,
                title=EXCLUDED.title, text=EXCLUDED.text
            """,
            (
                doc["tenant_id"], doc["document_id"], int(doc["version"]),
                doc["status"], doc["authority"], doc["title"], doc["text"],
            ),
        )
    for payment in payments:
        conn.execute(
            """
            INSERT INTO payments (tenant_id,payment_id,status) VALUES (%s,%s,%s)
            ON CONFLICT (tenant_id,payment_id) DO UPDATE SET status=EXCLUDED.status
            """,
            (payment["tenant_id"], payment["payment_id"], payment["status"]),
        )

    for tenant in doc_tenants:
        keys = json.dumps([[d["document_id"], int(d["version"])]
                           for d in documents if d["tenant_id"] == tenant])
        conn.execute(
            """
            DELETE FROM documents d WHERE d.tenant_id=%s AND NOT EXISTS (
                SELECT 1 FROM jsonb_array_elements(%s::jsonb) x
                WHERE x->>0 = d.document_id AND (x->>1)::int = d.version
            )
            """,
            (tenant, keys),
        )
    for tenant in pay_tenants:
        keys = json.dumps([p["payment_id"] for p in payments if p["tenant_id"] == tenant])
        conn.execute(
            """
            DELETE FROM payments p WHERE p.tenant_id=%s AND NOT (
                p.payment_id = ANY(SELECT jsonb_array_elements_text(%s::jsonb))
            )
            """,
            (tenant, keys),
        )

    counts["auth"] = _sync_auth(conn, tokens)
    return counts


def main() -> None:
    counts = seed()
    print(json.dumps({"seeded": counts, "data_dir": str(data_directory())}))


if __name__ == "__main__":
    main()
