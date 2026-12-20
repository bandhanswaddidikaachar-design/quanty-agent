"""Dashboard API for quantos-ecosystem (loaded standalone by the dashboard server)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse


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
