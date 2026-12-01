"""HTTP boundary. No model provider, gateway key or tenant choice is exposed here."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from . import db, service
from .seed import ensure_auth_from_data_dir
from .ui import HTML as UI_HTML


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.migrate()
    try:
        with db.connection() as conn:
            ensure_auth_from_data_dir(conn)
    except Exception:
        # Seed/migrations will retry; healthz reports readiness accurately.
        pass
    yield


app = FastAPI(title="PolicyGuard Ops", version="1.0.0", lifespan=lifespan)


@app.exception_handler(service.HttpError)
async def http_error_handler(_request: Request, exc: service.HttpError):
    return JSONResponse(status_code=exc.status, content=exc.body, headers=exc.headers)


@app.get("/ui", response_class=HTMLResponse)
async def ui() -> HTMLResponse:
    return HTMLResponse(content=UI_HTML)


@app.get("/healthz")
async def healthz() -> JSONResponse:
    if not db.healthcheck():
        return JSONResponse(status_code=503, content={"ready": False})
    return JSONResponse(content={"ready": True})


async def _json_body(request: Request, max_bytes: int | None = None) -> dict[str, Any]:
    limit = max_bytes or 65536
    raw = await request.body()
    if len(raw) > limit:
        raise service.HttpError(413, "body_too_large", "request body exceeds limit")
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise service.HttpError(400, "invalid_json", "body is not valid JSON") from None
    if not isinstance(value, dict):
        raise service.HttpError(400, "invalid_body", "body must be a JSON object")
    return value


def _identity_or_401(request: Request, conn):
    identity = service.authenticate(conn, request.headers.get("authorization"))
    if not identity:
        raise service.HttpError(401, "unauthorized", "valid bearer token required")
    return identity


@app.post("/v1/runs")
async def create_run(request: Request) -> JSONResponse:
    payload = await _json_body(request)
    with db.connection() as conn:
        identity = _identity_or_401(request, conn)
        status, body = service.create_run(conn, identity["tenant_id"], payload)
    return JSONResponse(status_code=status, content=body)


@app.get("/v1/runs/{run_id}")
async def get_run(run_id: str, request: Request) -> JSONResponse:
    with db.connection() as conn:
        identity = _identity_or_401(request, conn)
        body = service.get_run_view(conn, identity["tenant_id"], run_id)
    return JSONResponse(content=body)


@app.post("/v1/runs/{run_id}/approve")
async def approve(run_id: str, request: Request) -> JSONResponse:
    payload = await _json_body(request, max_bytes=8192)
    with db.connection() as conn:
        identity = _identity_or_401(request, conn)
        status, body = service.approve_action(
            conn, identity["tenant_id"], identity, run_id, payload
        )
    return JSONResponse(status_code=status, content=body)


@app.get("/v1/runs/{run_id}/trace")
async def trace(run_id: str, request: Request) -> JSONResponse:
    with db.connection() as conn:
        identity = _identity_or_401(request, conn)
        body = service.get_trace(conn, identity["tenant_id"], run_id)
    return JSONResponse(content=body)
