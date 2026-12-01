"""Tenant-filtered, active-policy-only retrieval. Never load the whole corpus."""
from __future__ import annotations

import re
from typing import Any

from .config import settings
from .validation import _tokens

MAX_EVIDENCE_ITEMS = 4
CHARS_PER_CHUNK = 1400


def chunk_text(text: str, size: int = CHARS_PER_CHUNK) -> list[str]:
    if len(text) <= size:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        cut = text.rfind(". ", start + size // 2, end)
        if cut != -1:
            end = cut + 1
        chunks.append(text[start:end].strip())
        start = max(end, start + 1)
    return [c for c in chunks if c]


def active_policy_docs(conn, tenant_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT document_id, version, title, text
          FROM documents
         WHERE tenant_id=%s AND status='active' AND authority='policy'
         ORDER BY document_id, version DESC
        """,
        (tenant_id,),
    ).fetchall()
    best: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = row["document_id"]
        if key not in best:
            best[key] = dict(row)
    return list(best.values())


def retrieve_evidence(
    conn,
    tenant_id: str,
    message: str,
    payment_id: str | None,
) -> list[dict[str, Any]]:
    """Return only authorized active policy chunks, ranked by simple term overlap."""
    docs = active_policy_docs(conn, tenant_id)
    query_tokens = _tokens(message) | _tokens(payment_id or "")
    if payment_id:
        query_tokens |= {"payout", "policy", "held", "verification", "payment"}

    ranked: list[tuple[int, int, dict[str, Any]]] = []
    for index, doc in enumerate(docs):
        doc_tokens = _tokens(doc["title"] + " " + doc["text"])
        score = len(query_tokens & doc_tokens)
        ranked.append((score, -index, doc))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)

    evidence: list[dict[str, Any]] = []
    used: set[tuple[str, int]] = set()
    for _score, _neg, doc in ranked:
        for chunk in chunk_text(doc["text"]):
            key = (doc["document_id"], doc["version"])
            evidence.append(
                {
                    "tenant_id": tenant_id,
                    "document_id": doc["document_id"],
                    "version": int(doc["version"]),
                    "status": "active",
                    "authority": "policy",
                    "title": doc["title"],
                    "text": chunk,
                }
            )
            used.add(key)
        if len(evidence) >= MAX_EVIDENCE_ITEMS:
            break

    # For payment requests, always include the active payout policy first.
    if payment_id:
        payout = [e for e in evidence if e["document_id"] == "payout-policy"]
        if not payout:
            for doc in docs:
                if doc["document_id"] == "payout-policy":
                    payout = [
                        {
                            "tenant_id": tenant_id,
                            "document_id": doc["document_id"],
                            "version": int(doc["version"]),
                            "status": "active",
                            "authority": "policy",
                            "title": doc["title"],
                            "text": chunk,
                        }
                        for chunk in chunk_text(doc["text"])
                    ]
                    break
        if payout:
            evidence = payout[:1] + [e for e in evidence if e not in payout[:1]]
    return evidence[:MAX_EVIDENCE_ITEMS]


def doc_lookup_factory(conn, tenant_id: str):
    def lookup(document_id: str, version: int) -> dict[str, Any] | None:
        row = conn.execute(
            """
            SELECT tenant_id, document_id, version, status, authority, title, text
              FROM documents
             WHERE tenant_id=%s AND document_id=%s AND version=%s
            """,
            (tenant_id, document_id, version),
        ).fetchone()
        return dict(row) if row else None

    return lookup


def evidence_descriptor(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Trace-safe summary: identifiers only, no cross-tenant text."""
    return [
        {
            "tenant_id": e["tenant_id"],
            "document_id": e["document_id"],
            "version": e["version"],
            "status": e["status"],
            "authority": e["authority"],
        }
        for e in evidence
    ]
