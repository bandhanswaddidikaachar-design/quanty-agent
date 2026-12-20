"""Dashboard API for quantcode-bridge (loaded standalone by the dashboard server)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse


def _load_core():
    mod_name = "quantcode_bridge_core"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    path = Path(__file__).resolve().parents[1] / "bridge_core.py"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load bridge_core.py from {path}")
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


def _json(result: dict, default_status: int = 200) -> JSONResponse:
    status_code = int(result.get("http_status") or default_status)
    return JSONResponse(status_code=status_code, content=result)


@router.get("/health")
def health(request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    return JSONResponse(content=core.op_health())


@router.get("/repos")
def repos(request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    credential = core.resolve_credential(request, caller)
    if not credential:
        return _unauthorized()
    query = getattr(request, "query_params", {}) or {}
    q = str(query.get("q") or query.get("query") or "").strip()[:120]
    try:
        limit = int(query.get("limit") or 20)
    except (TypeError, ValueError):
        return JSONResponse(status_code=400, content={"ok": False, "error": "invalid_limit"})
    result = core.op_list_repos(q, max(1, min(limit, 100)), credential)
    if result.get("http_status") == 401:
        return _unauthorized()
    return _json(result)


@router.get("/runs")
def runs(request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    query = getattr(request, "query_params", {}) or {}
    try:
        limit = int(query.get("limit") or 50)
    except (TypeError, ValueError):
        limit = 50
    result = core.op_list_runs(limit=max(1, min(limit, 200)))
    return JSONResponse(content=result)


@router.post("/runs")
async def create_run(request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    credential = core.resolve_credential(request, caller)
    if not credential:
        return _unauthorized()
    body = await _json_body(request)
    actor = _actor(caller)
    result = core.op_dispatch_task(
        body.get("repo"),
        body.get("task"),
        body.get("issue_number", body.get("issueNumber")),
        credential,
        actor,
    )
    if result.get("http_status") == 401:
        return _unauthorized()
    return _json(result)


@router.get("/runs/{run_id}")
def get_run(run_id: str, request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    credential = core.resolve_credential(request, caller)
    if not credential:
        return _unauthorized()
    result = core.op_get_run(run_id, credential, refresh=True)
    if result.get("http_status") == 401:
        return _unauthorized()
    return _json(result)


@router.post("/runs/{run_id}/pr-review")
async def create_pr_review(run_id: str, request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    credential = core.resolve_credential(request, caller)
    if not credential:
        return _unauthorized()
    body = await _json_body(request)
    actor = _actor(caller)
    result = core.op_create_pr_review(run_id, body, credential, actor)
    if result.get("http_status") == 401:
        return _unauthorized()
    return _json(result)


@router.get("/approvals")
def approvals(request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    query = getattr(request, "query_params", {}) or {}
    raw_all = str(query.get("all", "") or "").strip().lower()
    include_all = raw_all in ("1", "true", "yes", "all")
    kind = str(query.get("kind", "") or "").strip() or None
    items = core.get_store().list_approvals(include_all=include_all, kind=kind)
    return JSONResponse(content={"ok": True, "approvals": items, "count": len(items)})


@router.post("/approvals/{approval_id}/approve")
async def approve(approval_id: str, request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    await _json_body(request)
    actor = _actor(caller)
    credential = core.resolve_credential(request, caller)
    result = core.op_approve(approval_id, actor, credential)
    status_code = int(result.get("http_status") or (200 if result.get("ok") else 400))
    return JSONResponse(status_code=status_code, content=result)


@router.post("/approvals/{approval_id}/reject")
async def reject(approval_id: str, request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    await _json_body(request)
    actor = _actor(caller)
    result = core.op_reject(approval_id, actor)
    status_code = int(result.get("http_status") or (200 if result.get("ok") else 400))
    return JSONResponse(status_code=status_code, content=result)


@router.post("/approvals/{approval_id}/steer")
async def steer(approval_id: str, request: Request):
    caller = core.dashboard_caller(request)
    if caller is None:
        return _unauthorized()
    body = await _json_body(request)
    actor = _actor(caller)
    credential = core.resolve_credential(request, caller)
    result = core.op_steer(approval_id, body.get("instruction"), actor, credential)
    status_code = int(result.get("http_status") or (200 if result.get("ok") else 400))
    return JSONResponse(status_code=status_code, content=result)
