"""Hermes tool handlers for quantcode-bridge."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

try:
    from . import bridge_core as core
except ImportError:
    import importlib.util as _importlib_util
    import sys as _sys

    _CORE_NAME = "quantcode_bridge_core"
    if "bridge_core" in _sys.modules:
        core = _sys.modules["bridge_core"]
    elif _CORE_NAME in _sys.modules:
        core = _sys.modules[_CORE_NAME]
    else:
        _spec = _importlib_util.spec_from_file_location(_CORE_NAME, Path(__file__).resolve().with_name("bridge_core.py"))
        if _spec is None or _spec.loader is None:
            raise ImportError("cannot load bridge_core.py")
        core = _importlib_util.module_from_spec(_spec)
        _sys.modules[_CORE_NAME] = core
        _spec.loader.exec_module(core)


def _unauthorized() -> str:
    return json.dumps({
        "ok": False,
        "status": 401,
        "error": "unauthorized",
        "hint": (
            "QuantCode requires a signed-in QuantID/Gitea session or a configured server credential "
            "(QUANTCODE_TOKEN). Raw identity headers are never accepted."
        ),
    }, ensure_ascii=False)


def _tool_auth(kwargs: Dict[str, Any]):
    credential = core.tool_credential(kwargs)
    if credential is None:
        return None, _unauthorized()
    return credential, None


def _clamp(value: Any, default: int, lo: int, hi: int) -> Optional[int]:
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, number))


def _respond(result: Dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False)


def quantcode_list_repos(args: Dict[str, Any], **kwargs: Any) -> str:
    credential, error = _tool_auth(kwargs)
    if error:
        return error
    limit = _clamp(args.get("limit"), 20, 1, 100)
    if limit is None:
        return _respond({"ok": False, "status": 400, "error": "limit must be an integer between 1 and 100"})
    query = str(args.get("query") or args.get("q") or "").strip()[:120]
    result = core.op_list_repos(query, limit, credential)
    return _respond(result)


def quantcode_dispatch_task(args: Dict[str, Any], **kwargs: Any) -> str:
    credential, error = _tool_auth(kwargs)
    if error:
        return error
    actor = str(credential.get("actor") or "quanty-agent")
    result = core.op_dispatch_task(
        args.get("repo"),
        args.get("task"),
        args.get("issue_number", args.get("issueNumber")),
        credential,
        actor,
    )
    return _respond(result)


def quantcode_run_status(args: Dict[str, Any], **kwargs: Any) -> str:
    credential, error = _tool_auth(kwargs)
    if error:
        return error
    run_id = str(args.get("run_id") or args.get("id") or "").strip()
    if not core.re.fullmatch(r"[A-Za-z0-9._-]{1,128}", run_id):
        return _respond({"ok": False, "status": 400, "error": "run_id is required"})
    result = core.op_get_run(run_id, credential, refresh=True)
    return _respond(result)


def quantcode_request_pr_review(args: Dict[str, Any], **kwargs: Any) -> str:
    credential, error = _tool_auth(kwargs)
    if error:
        return error
    actor = str(credential.get("actor") or "quanty-agent")
    approval_id = str(args.get("approval_id") or "").strip()
    if approval_id:
        store = core.get_store()
        result = store.approve_and_execute(approval_id, actor=actor, credential=credential)
        return _respond(result)
    run_id = str(args.get("run_id") or "").strip()
    if not core.re.fullmatch(r"[A-Za-z0-9._-]{1,128}", run_id):
        return _respond({"ok": False, "status": 400, "error": "run_id is required"})
    result = core.op_create_pr_review(
        run_id,
        {
            "files": args.get("files"),
            "pr_url": args.get("pr_url"),
            "pr_number": args.get("pr_number"),
            "merge_requested": args.get("merge_requested"),
        },
        credential,
        actor,
    )
    return _respond(result)
