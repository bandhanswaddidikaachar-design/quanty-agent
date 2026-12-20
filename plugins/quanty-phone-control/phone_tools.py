"""Agent tools for the Quanty Phone Control plugin (Host 1 command queue).

Every tool enqueues a command for a paired Android device through the durable SQLite store and
waits briefly (0-20s) for the device's result; otherwise it returns a pending request_id.
Destructive tools (phone_type_text, phone_open_url, phone_share) require a server-signed,
single-use HMAC-SHA256 approval ticket; without one they create a pending approval and enqueue
NOTHING.
"""

from __future__ import annotations

import functools
import json
import logging
import math
import threading
import time
from typing import Any, Callable
from urllib.parse import urlsplit

try:  # loaded as a plugin package
    from . import phone_store as store_mod
    from .phone_schemas import TOOL_NAMES, TOOL_SPECS, TOOLSET, tool_schema
except ImportError:  # loaded standalone (tests / dashboard sibling loader)
    import importlib.util
    import sys
    from pathlib import Path

    def _load_sibling(stem: str):
        existing = sys.modules.get(stem)
        if existing is not None:
            return existing
        path = Path(__file__).resolve().with_name(f"{stem}.py")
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

    store_mod = _load_sibling("phone_store")  # type: ignore
    _schemas = _load_sibling("phone_schemas")
    TOOL_NAMES = _schemas.TOOL_NAMES
    TOOL_SPECS = _schemas.TOOL_SPECS
    TOOLSET = _schemas.TOOLSET
    tool_schema = _schemas.tool_schema

logger = logging.getLogger("quanty-phone-control")

_STORE_LOCK = threading.Lock()
_STORES: dict[str, store_mod.Store] = {}

DEFAULT_WAIT_SECONDS = 15.0
MAX_WAIT_SECONDS = 20.0
DESTRUCTIVE_TOOLS = frozenset({"phone_type_text", "phone_open_url", "phone_share"})


def get_store() -> store_mod.Store:
    data_dir = store_mod.resolve_data_dir()
    key = str(data_dir)
    with _STORE_LOCK:
        current = _STORES.get(key)
        if current is None:
            current = store_mod.Store(data_dir)
            _STORES[key] = current
        return current


def reset_store_cache() -> None:
    """Test helper: drop cached stores so env changes take effect."""
    with _STORE_LOCK:
        _STORES.clear()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _safe(handler: Callable[[dict[str, Any]], str]) -> Callable[..., str]:
    @functools.wraps(handler)
    def wrapped(args: dict[str, Any] | None = None, **_: Any) -> str:
        try:
            if args is None:
                args = {}
            if not isinstance(args, dict):
                return _json({"ok": False, "error": "INVALID_ARGUMENT", "message": "arguments must be an object"})
            return handler(args)
        except store_mod.StoreError as exc:
            return _json(
                {
                    "ok": False,
                    "error": exc.code or "STORE_ERROR",
                    "message": str(exc),
                    "status": "error",
                }
            )
        except Exception:  # never leak tracebacks / secrets into tool output
            logger.warning("quanty-phone-control tool failed", exc_info=False)
            return _json(
                {
                    "ok": False,
                    "error": "INTERNAL_ERROR",
                    "message": "The phone-control tool failed; check server logs.",
                    "status": "error",
                }
            )

    return wrapped


# ---------------------------------------------------------------------------
# Argument helpers
# ---------------------------------------------------------------------------

def _text(args: dict[str, Any], *names: str) -> str:
    for name in names:
        value = args.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _number(args: dict[str, Any], name: str, *, required: bool = False) -> float | None:
    value = args.get(name)
    if value is None:
        if required:
            raise store_mod.ValidationError(f"{name} is required", "INVALID_ARGUMENT")
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise store_mod.ValidationError(f"{name} must be a number", "INVALID_ARGUMENT")
    number = float(value)
    if not math.isfinite(number):
        raise store_mod.ValidationError(f"{name} must be finite", "INVALID_ARGUMENT")
    return number


def _int(args: dict[str, Any], name: str, default: int, low: int, high: int) -> int:
    value = args.get(name)
    if value is None:
        return default
    if isinstance(value, bool):
        raise store_mod.ValidationError(f"{name} must be an integer", "INVALID_ARGUMENT")
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise store_mod.ValidationError(f"{name} must be an integer", "INVALID_ARGUMENT") from None
    return max(low, min(parsed, high))


def _bool(args: dict[str, Any], name: str, default: bool = False) -> bool:
    value = args.get(name)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _wait_seconds(args: dict[str, Any]) -> float:
    value = args.get("wait_seconds")
    if value is None:
        return DEFAULT_WAIT_SECONDS
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return DEFAULT_WAIT_SECONDS
    if not math.isfinite(parsed):
        return DEFAULT_WAIT_SECONDS
    return max(0.0, min(parsed, MAX_WAIT_SECONDS))


def _resolve_device_id(store: store_mod.Store, args: dict[str, Any], *, required: bool = True) -> str:
    device_id = _text(args, "device_id", "deviceId")
    if device_id:
        return device_id
    devices = store.list_devices()["devices"]
    if len(devices) == 1:
        return str(devices[0]["device_id"])
    if not required:
        return ""
    if not devices:
        raise store_mod.ValidationError(
            "No paired devices. Pair an Android phone with POST /pairing-code + quanty://pair first.",
            "NO_PAIRED_DEVICE",
        )
    raise store_mod.ValidationError(
        "device_id is required when more than one device is paired (call phone_devices).",
        "DEVICE_ID_REQUIRED",
    )


def _respond(store: store_mod.Store, request_id: str, wait_seconds: float) -> dict[str, Any]:
    deadline = time.monotonic() + wait_seconds
    request = store.get_request(request_id)
    while request["status"] not in ("completed", "failed", "expired") and time.monotonic() < deadline:
        time.sleep(0.1)
        request = store.get_request(request_id)
    status = request["status"]
    if status in ("completed", "failed"):
        result = request.get("result") or {}
        ok = bool(result.get("ok", status == "completed"))
        payload: dict[str, Any] = {
            "ok": ok,
            "status": status,
            "request_id": request["request_id"],
            "device_id": request["device_id"],
            "tool": request["tool"],
            "result": result,
        }
        if not ok:
            error = result.get("error") if isinstance(result, dict) else None
            if error:
                payload["error"] = error
        return payload
    if status == "expired":
        return {
            "ok": False,
            "status": "expired",
            "request_id": request["request_id"],
            "device_id": request["device_id"],
            "tool": request["tool"],
            "error": "REQUEST_EXPIRED",
            "message": "The device did not claim the command in time.",
        }
    return {
        "ok": True,
        "status": "pending",
        "request_id": request["request_id"],
        "device_id": request["device_id"],
        "tool": request["tool"],
        "message": "Command queued for the device. Poll GET /requests/{request_id} for the result.",
    }


def _enqueue_and_wait(
    store: store_mod.Store,
    device_id: str,
    tool: str,
    payload: dict[str, Any],
    args: dict[str, Any],
    *,
    approval_ticket: str | None = None,
    target: str | None = None,
) -> str:
    store.check_tool_policy(device_id, tool, payload)
    request = store.enqueue_command(
        device_id,
        tool,
        payload,
        approval_ticket=approval_ticket,
        target=target,
        policy_checked=True,
    )
    return _json(_respond(store, request["request_id"], _wait_seconds(args)))


def _require_approval_flow(
    store: store_mod.Store,
    device_id: str,
    tool: str,
    action: str,
    target: str,
    payload: dict[str, Any],
    args: dict[str, Any],
    wait_seconds_raw: dict[str, Any],
) -> str:
    """Destructive tool: approval ticket required; otherwise create a pending approval only."""
    ticket = _text(args, "approval_ticket", "approvalTicket")
    if not ticket:
        # Fail closed before creating an approval: the device allowlist must be configured.
        store.check_tool_policy(device_id, tool, payload)
        approval = store.create_approval(device_id, tool, action, target, payload)
        return _json(
            {
                "ok": False,
                "approval_required": True,
                "status": "approval_pending",
                "approval_id": approval["approval_id"],
                "device_id": device_id,
                "tool": tool,
                "action": action,
                "target": approval["target"],
                "expires_in": store.approval_ttl,
                "message": (
                    "User approval required before this destructive action. After approval, the command "
                    "is queued with a fresh signed single-use ticket; nothing was enqueued yet."
                ),
            }
        )
    # Policy is checked before consuming the ticket so a policy failure does not burn the nonce.
    store.check_tool_policy(device_id, tool, payload)
    store.verify_ticket(ticket, action=action, target=target)
    request = store.enqueue_command(
        device_id,
        tool,
        payload,
        approval_ticket=ticket,
        target=target,
        policy_checked=True,
    )
    return _json(_respond(store, request["request_id"], _wait_seconds(wait_seconds_raw)))


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@_safe
def phone_devices(args: dict[str, Any]) -> str:
    store = get_store()
    return _json(store.list_devices())


@_safe
def phone_list_apps(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    payload = {"includeSystem": _bool(args, "include_system", False)}
    return _enqueue_and_wait(store, device_id, "phone_list_apps", payload, args)


@_safe
def phone_open_app(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    package_name = _text(args, "package_name", "packageName", "package")
    if not package_name:
        raise store_mod.ValidationError("package_name is required", "INVALID_ARGUMENT")
    payload = {"packageName": package_name}
    return _enqueue_and_wait(store, device_id, "phone_open_app", payload, args, target=package_name)


@_safe
def phone_read_screen(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    payload = {"maxNodes": _int(args, "max_nodes", 120, 1, 200)}
    return _enqueue_and_wait(store, device_id, "phone_read_screen", payload, args)


@_safe
def phone_click_node(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    node_id = _text(args, "node_id", "nodeId")
    if not node_id:
        raise store_mod.ValidationError("node_id is required", "INVALID_ARGUMENT")
    payload = {"nodeId": node_id}
    return _enqueue_and_wait(store, device_id, "phone_click_node", payload, args)


@_safe
def phone_type_text(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    node_id = _text(args, "node_id", "nodeId")
    if not node_id:
        raise store_mod.ValidationError("node_id is required", "INVALID_ARGUMENT")
    text = args.get("text")
    if not isinstance(text, str):
        raise store_mod.ValidationError("text must be a string", "INVALID_ARGUMENT")
    if len(text) > 4000:
        raise store_mod.ValidationError("text is too long (max 4000 characters)", "INVALID_ARGUMENT")
    action = "phone_type_text"
    target = store_mod.compute_target(action, node_id=node_id, text=text)
    payload = {"nodeId": node_id, "text": text}
    return _require_approval_flow(store, device_id, "phone_type_text", action, target, payload, args, args)


@_safe
def phone_open_url(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    url = _text(args, "url")
    if not url:
        raise store_mod.ValidationError("url is required", "INVALID_ARGUMENT")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise store_mod.ValidationError("Only http/https URLs are allowed", "INVALID_URL")
    action = "phone_open_url"
    target = store_mod.compute_target(action, url=url)
    payload = {"url": url}
    return _require_approval_flow(store, device_id, "phone_open_url", action, target, payload, args, args)


@_safe
def phone_share(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    text = args.get("text")
    if not isinstance(text, str) or not text.strip():
        raise store_mod.ValidationError("text is required", "INVALID_ARGUMENT")
    if len(text) > 4000:
        raise store_mod.ValidationError("text is too long (max 4000 characters)", "INVALID_ARGUMENT")
    title = _text(args, "title")
    action = "phone_share"
    target = store_mod.compute_target(action, text=text)
    payload: dict[str, Any] = {"text": text}
    if title:
        payload["title"] = title[:120]
    return _require_approval_flow(store, device_id, "phone_share", action, target, payload, args, args)


@_safe
def phone_tap(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    x = _number(args, "x", required=True)
    y = _number(args, "y", required=True)
    payload = {"x": x, "y": y}
    return _enqueue_and_wait(store, device_id, "phone_tap", payload, args)


@_safe
def phone_swipe(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    x1 = _number(args, "x1", required=True)
    y1 = _number(args, "y1", required=True)
    x2 = _number(args, "x2", required=True)
    y2 = _number(args, "y2", required=True)
    duration = _int(args, "duration_ms", 250, 50, 3000)
    payload = {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "durationMs": duration}
    return _enqueue_and_wait(store, device_id, "phone_swipe", payload, args)


@_safe
def phone_screenshot(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    max_dim = _int(args, "max_dim", 1024, 256, 1600)
    payload = {"maxDim": max_dim}
    return _enqueue_and_wait(store, device_id, "phone_screenshot", payload, args)


def _sanitize_guide_steps(raw_steps: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_steps, list) or not raw_steps:
        raise store_mod.ValidationError("steps must be a non-empty array", "INVALID_ARGUMENT")
    if len(raw_steps) > 40:
        raise store_mod.ValidationError("steps accepts at most 40 items", "INVALID_ARGUMENT")
    cleaned: list[dict[str, Any]] = []
    for index, item in enumerate(raw_steps):
        if not isinstance(item, dict):
            raise store_mod.ValidationError(f"steps[{index}] must be an object", "INVALID_ARGUMENT")
        kind = item.get("type")
        if kind not in ("arrow", "ring", "callout"):
            raise store_mod.ValidationError(
                f"steps[{index}].type must be arrow, ring or callout", "INVALID_ARGUMENT"
            )
        step: dict[str, Any] = {"type": kind}
        if kind == "arrow":
            for key in ("x1", "y1", "x2", "y2"):
                step[key] = _number(item, key, required=True)
        elif kind == "ring":
            for key in ("x", "y"):
                step[key] = _number(item, key, required=True)
        else:
            for key in ("x", "y"):
                step[key] = _number(item, key, required=True)
            text = item.get("text") if isinstance(item.get("text"), str) else ""
            label = item.get("label") if isinstance(item.get("label"), str) else ""
            combined = (text or label).strip()[:160]
            if not combined:
                raise store_mod.ValidationError(
                    f"steps[{index}] callout needs text or label", "INVALID_ARGUMENT"
                )
            step["text"] = combined
            if text:
                step["label"] = label[:160]
        # Optional coordinates for callout anchors are ignored by the renderer; keep schema tight.
        cleaned.append(step)
    return cleaned


@_safe
def phone_draw_guide_ink(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    raw_steps = args.get("steps")
    if raw_steps is None:
        raise store_mod.ValidationError("steps is required", "INVALID_ARGUMENT")
    steps = _sanitize_guide_steps(raw_steps)
    return _enqueue_and_wait(store, device_id, "phone_draw_guide_ink", {"steps": steps}, args)


@_safe
def phone_clear_guide_ink(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    return _enqueue_and_wait(store, device_id, "phone_clear_guide_ink", {}, args)


@_safe
def phone_press_back(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    return _enqueue_and_wait(store, device_id, "phone_press_back", {}, args)


@_safe
def phone_press_home(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    return _enqueue_and_wait(store, device_id, "phone_press_home", {}, args)


@_safe
def phone_press_recents(args: dict[str, Any]) -> str:
    store = get_store()
    device_id = _resolve_device_id(store, args)
    return _enqueue_and_wait(store, device_id, "phone_press_recents", {}, args)


TOOL_HANDLERS: dict[str, Callable[..., str]] = {
    "phone_devices": phone_devices,
    "phone_list_apps": phone_list_apps,
    "phone_open_app": phone_open_app,
    "phone_read_screen": phone_read_screen,
    "phone_click_node": phone_click_node,
    "phone_type_text": phone_type_text,
    "phone_open_url": phone_open_url,
    "phone_share": phone_share,
    "phone_tap": phone_tap,
    "phone_swipe": phone_swipe,
    "phone_screenshot": phone_screenshot,
    "phone_draw_guide_ink": phone_draw_guide_ink,
    "phone_clear_guide_ink": phone_clear_guide_ink,
    "phone_press_back": phone_press_back,
    "phone_press_home": phone_press_home,
    "phone_press_recents": phone_press_recents,
}


def call_tool(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Convenience for tests/routes: invoke a tool and parse its JSON response."""
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return {"ok": False, "error": "UNKNOWN_TOOL", "message": f"Unknown tool {name!r}"}
    return json.loads(handler(args or {}))


def register_tools(ctx: Any) -> None:
    """Register all Quanty Phone Control tools in the quanty_phone toolset."""
    for name in TOOL_NAMES:
        handler = TOOL_HANDLERS[name]
        schema = tool_schema(name)
        ctx.register_tool(
            name=name,
            toolset=TOOLSET,
            schema=schema,
            handler=handler,
            description=TOOL_SPECS[name]["description"],
            emoji="📱",
        )
