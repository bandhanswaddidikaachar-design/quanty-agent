"""Dashboard API for quantos-ecosystem (loaded standalone by the dashboard server).

Every route fails closed (401) without a verified dashboard session. Raw client headers
(x-quant-tenant / x-quant-owner / x-quant-user / Authorization) are never trusted as identity.

Engine proxy routes (/notebooks*, /freefall/*, /council/deliberate) mint a short-lived HS256
session token server-side from the verified dashboard caller (tenant `quanty`, owner = email or
user_id) and forward to the loopback quant-ai engine on 127.0.0.1:9130. Tokens are never echoed
in responses, logs or errors.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import urllib.parse
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse


def _load_core():
    mod_name = "quantos_ecosystem_core"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    path = Path(__file__).resolve().parents[1] / "ecosystem_core.py"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load ecosystem_core.py from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(mod_name, None)
        raise
    return module


core = _load_core()
router = APIRouter()


def _unauthorized() -> JSONResponse:
    return JSONResponse(status_code=401, content={"error": "unauthorized"})


def _actor(caller: dict) -> str:
    return str(caller.get("email") or caller.get("user_id") or caller.get("provider") or "dashboard")


async def _json_body(request: Request) -> dict:
    try:
        raw = await request.body()
    except Exception:
        return {}
    if not raw:
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


async def _raw_body(request: Request) -> bytes:
    try:
        raw = await request.body()
    except Exception:
        return b""
    return bytes(raw or b"")


# ---------------------------------------------------------------------------
# Engine auth + proxy helpers
# ---------------------------------------------------------------------------

def _engine_auth(request: Request):
    """Verify the dashboard caller and mint a quant-ai session token, or return an error response."""
    caller = core.dashboard_caller(request)
    if caller is None:
        return None, _unauthorized()
    owner = core.caller_owner(caller)
    if not owner:
        return None, _unauthorized()
    token = core.mint_engine_token(owner)
    if not token:
        return None, JSONResponse(status_code=503, content={"ok": False, "error": "engine not configured"})
    return token, None


def _query_pairs(request: Request) -> list:
    qp = getattr(request, "query_params", None)
    pairs = []
    if qp is not None:
        try:
            pairs = [(str(k), str(v)) for k, v in qp.multi_items()]
        except Exception:
            try:
                pairs = [(str(k), str(v)) for k, v in qp.items()]
            except Exception:
                pairs = []
    return [(k, v) for k, v in pairs if k.lower() != "token"]


def _query_string(request: Request) -> str:
    return urllib.parse.urlencode(_query_pairs(request))


def _engine_response(result: dict, token: str = "") -> JSONResponse:
    status = result.get("status")
    if status is None:
        return JSONResponse(status_code=502, content={"ok": False, "error": "engine_unavailable"})
    raw = result.get("raw") or b""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    extra = [token] if token else None
    try:
        parsed = json.loads(text) if text.strip() else {}
    except ValueError:
        return JSONResponse(
            status_code=int(status),
            content={
                "ok": False,
                "error": "engine_invalid_response",
                "detail": core.redact_text(text[:500], extra_secrets=extra),
            },
        )
    return JSONResponse(status_code=int(status), content=core.redact_obj(parsed, extra_secrets=extra))


async def _proxy(request: Request, method: str, path: str, *, forward_query: bool = True) -> JSONResponse:
    token, error = _engine_auth(request)
    if error is not None:
        return error
    query = _query_string(request) if forward_query else ""
    body = None
    if method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
        raw = await _raw_body(request)
        body = raw if raw else None
    result = core.engine_forward(method, path, token, query=query, body=body)
    return _engine_response(result, token)


def _notebook_upstream(path: str):
    raw = str(path or "").strip("/")
    if not raw:
        return "/v1/knowledge/notebooks"
    if len(raw) > 200:
        return None
    segments = raw.split("/")
    if len(segments) > 8:
        return None
    encoded = []
    for segment in segments:
        if not segment or segment in (".", "..") or "\\" in segment or "\x00" in segment:
            return None
        encoded.append(urllib.parse.quote(segment, safe=""))
    return "/v1/knowledge/notebooks/" + "/".join(encoded)


async def _notebooks_proxy(request: Request, method: str, path: str) -> JSONResponse:
    token, error = _engine_auth(request)
    if error is not None:
        return error
    upstream = _notebook_upstream(path)
    if upstream is None:
        return JSONResponse(status_code=400, content={"ok": False, "error": "invalid_notebook_path"})
    body = None
    if method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
        raw = await _raw_body(request)
        body = raw if raw else None
    result = core.engine_forward(method, upstream, token, query=_query_string(request), body=body)
    return _engine_response(result, token)


def _seg(value: str) -> str:
    return urllib.parse.quote(str(value), safe="")


# ---------------------------------------------------------------------------
# Connections + approvals
# ---------------------------------------------------------------------------

@router.get("/connections")
def connections(request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    try:
        return JSONResponse(content=core.probe_connections(caller))
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": core.redact_text(f"connections probe failed: {type(exc).__name__}")},
        )


@router.get("/approvals")
def approvals(request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    query = getattr(request, "query_params", {}) or {}
    raw_all = str(query.get("all", "") or "").strip().lower()
    include_all = raw_all in ("1", "true", "yes", "all")
    kind = str(query.get("kind", "") or "").strip() or None
    store = core.get_store()
    items = store.list(include_all=include_all, kind=kind)
    return JSONResponse(content={"ok": True, "approvals": items, "count": len(items)})


@router.post("/approvals/{approval_id}/approve")
async def approve(approval_id: str, request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    await _json_body(request)
    actor = _actor(caller)
    store = core.get_store()
    result = store.approve_and_execute(approval_id, actor=actor)
    status_code = int(result.get("http_status") or (200 if result.get("ok") else 400))
    return JSONResponse(status_code=status_code, content=result)


@router.post("/approvals/{approval_id}/reject")
async def reject(approval_id: str, request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    await _json_body(request)
    actor = _actor(caller)
    store = core.get_store()
    result = store.reject(approval_id, actor=actor)
    status_code = int(result.get("http_status") or (200 if result.get("ok") else 400))
    return JSONResponse(status_code=status_code, content=result)


@router.post("/approvals/{approval_id}/steer")
async def steer(approval_id: str, request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    body = await _json_body(request)
    actor = _actor(caller)
    store = core.get_store()
    result = store.steer(approval_id, body.get("instruction"), actor=actor)
    status_code = int(result.get("http_status") or (200 if result.get("ok") else 400))
    return JSONResponse(status_code=status_code, content=result)


# ---------------------------------------------------------------------------
# Notebooks proxy -> {engine}/v1/knowledge/notebooks
# ---------------------------------------------------------------------------

@router.get("/notebooks")
async def notebooks_list(request: Request):
    return await _proxy(request, "GET", "/v1/knowledge/notebooks")


@router.post("/notebooks")
async def notebooks_create(request: Request):
    return await _proxy(request, "POST", "/v1/knowledge/notebooks")


@router.get("/notebooks/{path:path}")
async def notebooks_get(path: str, request: Request):
    return await _notebooks_proxy(request, "GET", path)


@router.post("/notebooks/{path:path}")
async def notebooks_post(path: str, request: Request):
    return await _notebooks_proxy(request, "POST", path)


@router.put("/notebooks/{path:path}")
async def notebooks_put(path: str, request: Request):
    return await _notebooks_proxy(request, "PUT", path)


@router.delete("/notebooks/{path:path}")
async def notebooks_delete(path: str, request: Request):
    return await _notebooks_proxy(request, "DELETE", path)


# ---------------------------------------------------------------------------
# FreeFall proxy -> {engine}/v1/freefall/*
# ---------------------------------------------------------------------------

@router.get("/freefall/runs")
async def freefall_runs_list(request: Request):
    return await _proxy(request, "GET", "/v1/freefall/runs")


@router.post("/freefall/runs")
async def freefall_runs_create(request: Request):
    return await _proxy(request, "POST", "/v1/freefall/runs")


@router.get("/freefall/runs/{run_id}/events")
async def freefall_run_events(run_id: str, request: Request):
    token, error = _engine_auth(request)
    if error is not None:
        return error
    pairs = _query_pairs(request)
    opened = core.engine_open_stream(f"/v1/freefall/runs/{_seg(run_id)}/events", token, query_pairs=pairs)
    status = opened.get("status")
    if status is None:
        return JSONResponse(status_code=502, content={"ok": False, "error": "engine_unavailable"})
    upstream = opened.get("response")
    if int(status) != 200 or upstream is None:
        return _engine_response({"status": status, "raw": opened.get("raw") or b""}, token)

    def event_stream():
        try:
            while True:
                chunk = upstream.read(4096)
                if not chunk:
                    break
                yield chunk
        except GeneratorExit:
            raise
        except Exception:
            pass
        finally:
            try:
                upstream.close()
            except Exception:
                pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        status_code=200,
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/freefall/runs/{run_id}/blackbox")
async def freefall_run_blackbox(run_id: str, request: Request):
    return await _proxy(request, "GET", f"/v1/freefall/runs/{_seg(run_id)}/blackbox")


@router.post("/freefall/runs/{run_id}/pause")
async def freefall_run_pause(run_id: str, request: Request):
    return await _proxy(request, "POST", f"/v1/freefall/runs/{_seg(run_id)}/pause")


@router.post("/freefall/runs/{run_id}/resume")
async def freefall_run_resume(run_id: str, request: Request):
    return await _proxy(request, "POST", f"/v1/freefall/runs/{_seg(run_id)}/resume")


@router.post("/freefall/runs/{run_id}/steer")
async def freefall_run_steer(run_id: str, request: Request):
    return await _proxy(request, "POST", f"/v1/freefall/runs/{_seg(run_id)}/steer")


@router.post("/freefall/runs/{run_id}/ripcord")
async def freefall_run_ripcord(run_id: str, request: Request):
    return await _proxy(request, "POST", f"/v1/freefall/runs/{_seg(run_id)}/ripcord")


@router.post("/freefall/tickets/issue")
async def freefall_ticket_issue(request: Request):
    return await _proxy(request, "POST", "/v1/freefall/tickets/issue")


@router.post("/freefall/tickets/consume")
async def freefall_ticket_consume(request: Request):
    return await _proxy(request, "POST", "/v1/freefall/tickets/consume")


@router.get("/freefall/health")
async def freefall_health(request: Request):
    token, error = _engine_auth(request)
    if error is not None:
        return error
    result = core.engine_forward("GET", "/health", token, timeout=5.0)
    return _engine_response(result, token)


@router.get("/freefall/runs/{run_id}")
async def freefall_run_get(run_id: str, request: Request):
    return await _proxy(request, "GET", f"/v1/freefall/runs/{_seg(run_id)}")


# ---------------------------------------------------------------------------
# Model Council proxy -> {engine}/v1/council/deliberate
# ---------------------------------------------------------------------------

@router.post("/council/deliberate")
async def council_deliberate(request: Request):
    return await _proxy(request, "POST", "/v1/council/deliberate")
