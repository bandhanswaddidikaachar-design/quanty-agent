"""Dashboard API for quanty-phone-control (mounted at /api/plugins/quanty-phone-control/).

Dashboard auth middleware protects these routes. Device execution routes additionally require
the per-device token in the X-Quanty-Device-Token header (verified against the stored SHA-256
hash). Responses never include device tokens, token hashes, HMAC secrets or signed tickets outside
the device claim payload.
"""

from __future__ import annotations

import importlib.util
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

_PLUGIN_ROOT = Path(__file__).resolve().parents[1]
_PLUGIN_VERSION = "1.0.0"


def _load_sibling(stem: str):
    """Load store/schemas/tools from the plugin root under their plain module names.

    Core imports dashboard/plugin_api.py standalone (no package), so relative imports are not
    available here. Loading store first makes tools.py's fallback import the same module object.
    """
    existing = sys.modules.get(stem)
    if existing is not None and getattr(existing, "__file__", None):
        try:
            if Path(existing.__file__).resolve().parent == _PLUGIN_ROOT:
                return existing
        except OSError:
            pass
    path = _PLUGIN_ROOT / f"{stem}.py"
    spec = importlib.util.spec_from_file_location(stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {stem}.py from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[stem] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(stem, None)
        raise
    return module


_store_mod = _load_sibling("phone_store")
_schemas_mod = _load_sibling("phone_schemas")
_tools_mod = _load_sibling("phone_tools")

router = APIRouter()


@contextmanager
def _errors():
    try:
        yield
    except _store_mod.StoreError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail=f"{exc.code}: {exc}",
        ) from None


async def _json_body(request: Request | None, *, allow_empty: bool = False) -> dict[str, Any]:
    if request is None:
        if allow_empty:
            return {}
        raise HTTPException(status_code=400, detail="The request body must be a JSON object.")
    try:
        data = await request.json()
    except Exception:
        if allow_empty:
            return {}
        raise HTTPException(status_code=400, detail="The request body must be valid JSON.") from None
    if data is None:
        if allow_empty:
            return {}
        raise HTTPException(status_code=400, detail="The request body must be a JSON object.")
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="The request body must be a JSON object.")
    return data


def _int_or_none(value: Any, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise HTTPException(status_code=400, detail=f"{field} must be an integer.")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"{field} must be an integer.") from None


# ---------------------------------------------------------------------------
# Setup / devices / pairing
# ---------------------------------------------------------------------------

@router.get("/setup")
def setup() -> dict[str, Any]:
    store = _tools_mod.get_store()
    return {
        "plugin": _store_mod.PLUGIN_NAME,
        "version": _PLUGIN_VERSION,
        "state": "ready",
        "ticket_ttl": store.ticket_ttl,
        "lease_seconds": store.lease_seconds,
        "tools": list(_schemas_mod.TOOL_NAMES),
    }


@router.get("/devices")
def list_devices() -> dict[str, Any]:
    with _errors():
        return _tools_mod.get_store().list_devices()


@router.post("/pairing-code")
async def create_pairing_code(request: Request) -> dict[str, Any]:
    body = await _json_body(request, allow_empty=True)
    ttl = _int_or_none(body.get("ttl_seconds"), "ttl_seconds")
    with _errors():
        return _tools_mod.get_store().mint_pairing_code(ttl_seconds=ttl)


@router.post("/pair")
async def pair_device(request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    code = body.get("code")
    if not isinstance(code, str) or not code.strip():
        raise HTTPException(status_code=400, detail="code is required.")
    info: dict[str, Any] = {}
    for key in ("name", "platform", "model", "manufacturer", "capabilities"):
        if body.get(key) is not None:
            info[key] = body.get(key)
    device_id = body.get("device_id")
    if device_id is not None and not isinstance(device_id, str):
        raise HTTPException(status_code=400, detail="device_id must be a string.")
    with _errors():
        return _tools_mod.get_store().complete_pairing(
            code.strip(),
            device_info=info,
            device_id=device_id,
        )


@router.put("/devices/{device_id}")
async def register_device(device_id: str, request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    with _errors():
        device = _tools_mod.get_store().register_device(device_id, body)
    return {"status": "registered", "device": device}


@router.put("/devices/{device_id}/policy")
async def set_device_policy(device_id: str, request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    if "allowed_packages" in body:
        allowed = body.get("allowed_packages")
    else:
        allowed = body.get("allowedPackages")
    options = body.get("options")
    with _errors():
        device = _tools_mod.get_store().set_policy(device_id, allowed_packages=allowed, options=options)
    return {"status": "updated", "device": device}


@router.get("/devices/{device_id}")
def get_device(device_id: str) -> dict[str, Any]:
    with _errors():
        return {"device": _tools_mod.get_store().get_device(device_id)}


# ---------------------------------------------------------------------------
# Device execution routes (also require X-Quanty-Device-Token)
# ---------------------------------------------------------------------------

@router.post("/devices/{device_id}/pending")
def claim_pending(
    device_id: str,
    x_quanty_device_token: str = Header(default="", alias="X-Quanty-Device-Token"),
) -> dict[str, Any]:
    with _errors():
        return _tools_mod.get_store().claim_pending(device_id, x_quanty_device_token)


@router.post("/devices/{device_id}/results/{request_id}")
async def submit_result(
    device_id: str,
    request_id: str,
    request: Request,
    x_quanty_device_token: str = Header(default="", alias="X-Quanty-Device-Token"),
) -> dict[str, Any]:
    body = await _json_body(request)
    if "result" not in body:
        raise HTTPException(status_code=400, detail="result is required.")
    result = body.get("result")
    if not isinstance(result, dict):
        raise HTTPException(status_code=400, detail="result must be a JSON object.")
    lease = body.get("lease")
    with _errors():
        updated = _tools_mod.get_store().complete_request(
            device_id,
            x_quanty_device_token,
            request_id,
            result,
            lease=lease if isinstance(lease, str) else None,
        )
    return {"status": "recorded", "request": updated}


@router.get("/requests/{request_id}")
def get_request(request_id: str) -> dict[str, Any]:
    with _errors():
        return {"request": _tools_mod.get_store().get_request(request_id)}


@router.get("/audit")
def get_audit(limit: int = 100) -> dict[str, Any]:
    with _errors():
        return _tools_mod.get_store().list_audit(limit=limit)


@router.get("/approvals")
def list_approvals(status: str | None = None, limit: int = 100) -> dict[str, Any]:
    with _errors():
        return _tools_mod.get_store().list_approvals(status=status, limit=limit)


@router.post("/approvals/{approval_id}/approve")
async def approve_approval(approval_id: str, request: Request) -> dict[str, Any]:
    body = await _json_body(request, allow_empty=True)
    actor = body.get("actor") if isinstance(body.get("actor"), str) else "dashboard"
    note = body.get("note") if isinstance(body.get("note"), str) else None
    ttl = _int_or_none(body.get("ttl_seconds"), "ttl_seconds")
    with _errors():
        return _tools_mod.get_store().decide_approval(
            approval_id,
            approve=True,
            actor=actor,
            note=note,
            ttl_seconds=ttl,
        )


@router.post("/approvals/{approval_id}/deny")
async def deny_approval(approval_id: str, request: Request) -> dict[str, Any]:
    body = await _json_body(request, allow_empty=True)
    actor = body.get("actor") if isinstance(body.get("actor"), str) else "dashboard"
    note = body.get("note") if isinstance(body.get("note"), str) else None
    with _errors():
        return _tools_mod.get_store().decide_approval(
            approval_id,
            approve=False,
            actor=actor,
            note=note,
        )


def _verified_caller(request: Request | None) -> dict[str, Any] | None:
    state = getattr(request, "state", None)
    if state is None:
        return None
    session = getattr(state, "session", None)
    if session is not None:
        user_id = getattr(session, "user_id", "") or ""
        email = getattr(session, "email", "") or ""
        access_token = getattr(session, "access_token", "") or ""
        if user_id or email or access_token:
            return {
                "verified": True,
                "user_id": str(user_id),
                "email": str(email),
                "provider": str(getattr(session, "provider", "") or ""),
            }
    if getattr(state, "token_authenticated", False):
        principal = getattr(state, "token_principal", None)
        principal_id = getattr(principal, "principal", "") if principal is not None else ""
        return {"verified": True, "user_id": str(principal_id or "service"), "email": "", "provider": "token"}
    if getattr(state, "hosted_http_authenticated", False):
        return {"verified": True, "user_id": "dashboard", "email": "", "provider": "dashboard"}
    return None


@router.post("/approvals/{approval_id}/steer")
async def steer_approval(approval_id: str, request: Request) -> dict[str, Any]:
    caller = _verified_caller(request)
    if caller is None:
        raise HTTPException(status_code=401, detail="unauthorized")
    body = await _json_body(request, allow_empty=True)
    actor = str(caller.get("email") or caller.get("user_id") or "dashboard")
    with _errors():
        return _tools_mod.get_store().steer_approval(approval_id, body.get("instruction"), actor=actor)
