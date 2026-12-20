"""Quanty adapters for axstream.

Two integration seams:

1. Agent 6 `quanty-phone-control` HTTP device queue
   (pending/results queue compatible with the Hermes mobile-app-connector
   layout: POST /devices/{device_id}/pending, POST
   /devices/{device_id}/results/{request_id}, GET /requests/{request_id}).
   `PhoneQueueComputer` implements the axstream computer interface so the
   upstream replay ladder and mandatory assert verifier run against a paired
   phone.

2. Desktop FreeFall actions: `FreeFallDesktopExecutor` compiles axstream ops
   into FreeFall protocol v1 `computer.commands` envelopes and enforces the
   four execution modes (dry-run posts nothing, guide never acts, background
   and drive post through an injected sink).

Also provides the JSONL streaming action parser from SPEC.md and a macro
compiler that refuses to emit a macro without a terminal assert.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from axstream.driver import WindowSnapshot
from axstream.gate import terminal_assert
from axstream.macrofile import MacroFile, MacroFileError, dumps, parse, save
from axstream.spec import validate_op

# ── streaming JSONL action engine (SPEC.md §2) ─────────────────────────────

FENCE_PREFIXES = ("```",)


@dataclass
class StreamEvent:
    index: int
    op: dict
    raw: str


class StreamingActionParser:
    """Incremental JSONL parser. The newline is the commit signal.

    Lines outside a fenced block are narration. A line inside the fence that
    fails JSON parsing or op validation is dropped and parsing continues.
    A partial final line stays buffered until its newline arrives.
    """

    def __init__(self, on_action: Optional[Callable[[StreamEvent], None]] = None):
        self._buffer = ""
        self._in_fence = False
        self._index = 0
        self._on_action = on_action
        self.dropped: list[tuple[str, str]] = []
        self.actions: list[StreamEvent] = []

    @property
    def in_fence(self) -> bool:
        return self._in_fence

    def feed(self, chunk: str) -> list[StreamEvent]:
        events: list[StreamEvent] = []
        self._buffer += chunk
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            ev = self._process_line(line.rstrip("\r"))
            if ev is not None:
                events.append(ev)
        return events

    def close(self) -> list[StreamEvent]:
        events: list[StreamEvent] = []
        if self._buffer:
            ev = self._process_line(self._buffer.rstrip("\r"))
            self._buffer = ""
            if ev is not None:
                events.append(ev)
        self._in_fence = False
        return events

    def _process_line(self, line: str) -> Optional[StreamEvent]:
        stripped = line.strip()
        if stripped.startswith(FENCE_PREFIXES):
            if not self._in_fence:
                self._in_fence = True
            elif stripped == "```":
                self._in_fence = False
            return None
        if not self._in_fence or not stripped:
            return None
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            self.dropped.append((stripped, f"json: {exc.msg}"))
            return None
        ok, err = validate_op(obj)
        if not ok:
            self.dropped.append((stripped, err))
            return None
        ev = StreamEvent(index=self._index, op=obj, raw=stripped)
        self._index += 1
        self.actions.append(ev)
        if self._on_action is not None:
            self._on_action(ev)
        return ev


# ── macro compiler (compile a repeated flow into a verified macro) ─────────


def compile_flow(
    name: str,
    ops: list[dict],
    *,
    assert_target: Optional[dict] = None,
    description: str = "",
    when_to_use: str = "",
    slots: Optional[dict] = None,
    device: Optional[str] = None,
    timeout_ms: int = 2500,
    extra: Optional[dict] = None,
) -> MacroFile:
    """Validate and compile a flow into an axstream MacroFile.

    A terminal `assert` is mandatory: if `assert_target` is given it is
    appended after the flow; otherwise the last action must already be an
    assert following the last act. Raises MacroFileError otherwise.
    """
    actions: list[dict] = []
    for i, raw in enumerate(ops):
        op = json.loads(json.dumps(raw))
        ok, err = validate_op(op)
        if not ok:
            raise MacroFileError(f"action {i}: {err}")
        actions.append(op)
    if assert_target is not None:
        op = {"op": "assert", "target": assert_target}
        if timeout_ms != 2500:
            op["timeout_ms"] = timeout_ms
        ok, err = validate_op(op)
        if not ok:
            raise MacroFileError(f"assert: {err}")
        actions.append(op)
    if not actions:
        raise MacroFileError("a macro needs at least one action and a terminal assert")
    macro = MacroFile(
        name=name,
        actions=actions,
        description=description,
        when_to_use=when_to_use,
        slots=dict(slots or {}),
        provenance={"source": "quanty-compiled", "created": datetime.now(timezone.utc).date().isoformat()},
        extra=dict(extra or {}),
    )
    if not terminal_assert(macro):
        raise MacroFileError(
            "macro has no terminal assert after its last action — the verify gate "
            "refuses to trust a macro that cannot prove its outcome"
        )
    if device:
        macro.extra["device"] = device
    return macro


def compile_from_jsonl(text: str, name: str, **kwargs: Any) -> MacroFile:
    """Compile a fenced or raw JSONL action stream into a verified macro."""
    parser = StreamingActionParser()
    parser.feed(text)
    parser.close()
    ops = [ev.op for ev in parser.actions]
    return compile_flow(name, ops, **kwargs)


# ── Agent 6 quanty-phone-control queue client ──────────────────────────────

DEFAULT_PHONE_CONTROL_URL = "http://127.0.0.1:8790/api/plugins/quanty-phone-control"

DESTRUCTIVE_PHONE_ACTIONS = frozenset({"phone_type_text", "phone_open_url", "phone_share"})


class PhoneQueueError(RuntimeError):
    pass


class ApprovalRequired(PhoneQueueError):
    pass


class PhoneQueueClient:
    """HTTP client for the quanty-phone-control device queue.

    The base URL includes the plugin route prefix and is overridable with
    QUANTY_PHONE_CONTROL_URL. Requests carry JSON bodies; optional bearer auth
    comes from QUANTY_PHONE_CONTROL_TOKEN.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        timeout_s: float = 15.0,
        opener: Optional[Callable[[urllib.request.Request, float], Any]] = None,
    ):
        self.base_url = (base_url or os.environ.get("QUANTY_PHONE_CONTROL_URL") or DEFAULT_PHONE_CONTROL_URL).rstrip("/")
        self.token = token if token is not None else os.environ.get("QUANTY_PHONE_CONTROL_TOKEN")
        self.timeout_s = timeout_s
        self._opener = opener or self._default_open

    @staticmethod
    def _default_open(req: urllib.request.Request, timeout: float) -> tuple[int, Any]:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8") or "{}"
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                payload = {"error": body}
            return exc.code, payload

    def _request(self, method: str, path: str, body: Optional[dict] = None) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"accept": "application/json"}
        if data is not None:
            headers["content-type"] = "application/json"
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        return self._opener(req, self.timeout_s)

    def register_device(self, device_id: str, payload: Optional[dict] = None) -> Any:
        code, data = self._request("PUT", f"/devices/{device_id}", payload or {"device_id": device_id})
        if code not in (200, 201):
            raise PhoneQueueError(f"register_device failed: HTTP {code} {data}")
        return data

    def list_devices(self) -> Any:
        code, data = self._request("GET", "/devices")
        if code != 200:
            raise PhoneQueueError(f"list_devices failed: HTTP {code} {data}")
        return data

    def enqueue(
        self,
        action: str,
        args: Optional[dict] = None,
        *,
        device_id: str,
        approval_ticket: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> dict:
        rid = request_id or f"axreq_{uuid.uuid4().hex[:16]}"
        payload = {
            "id": rid,
            "request_id": rid,
            "device_id": device_id,
            "action": action,
            "args": dict(args or {}),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if approval_ticket:
            payload["approval_ticket"] = approval_ticket
        code, data = self._request("POST", f"/devices/{device_id}/pending", payload)
        if code not in (200, 201, 202):
            raise PhoneQueueError(f"enqueue {action} failed: HTTP {code} {data}")
        if isinstance(data, dict):
            data.setdefault("request_id", rid)
            return data
        return {"request_id": rid}

    def report_result(self, device_id: str, request_id: str, result: dict) -> Any:
        code, data = self._request("POST", f"/devices/{device_id}/results/{request_id}", result)
        if code not in (200, 201, 204):
            raise PhoneQueueError(f"report_result failed: HTTP {code} {data}")
        return data

    def get_request(self, request_id: str) -> dict:
        code, data = self._request("GET", f"/requests/{request_id}")
        if code == 404:
            return {"request_id": request_id, "status": "pending"}
        if code != 200:
            raise PhoneQueueError(f"get_request failed: HTTP {code} {data}")
        return data if isinstance(data, dict) else {"request_id": request_id, "status": "done", "result": data}


class InMemoryPhoneQueue:
    """Local device queue with the same pending/results contract (tests/offline)."""

    def __init__(self, responder: Optional[Callable[[str, dict], dict]] = None):
        self.pending: list[dict] = []
        self.results: dict[str, dict] = {}
        self.responder = responder

    def enqueue(self, action: str, args: Optional[dict] = None, *, device_id: str, approval_ticket: Optional[str] = None, request_id: Optional[str] = None) -> dict:
        rid = request_id or f"axreq_{uuid.uuid4().hex[:16]}"
        payload = {
            "id": rid,
            "request_id": rid,
            "device_id": device_id,
            "action": action,
            "args": dict(args or {}),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if approval_ticket:
            payload["approval_ticket"] = approval_ticket
        self.pending.append(payload)
        result = self.responder(action, dict(args or {}), payload) if self.responder else {"ok": True}
        self.results[rid] = {"request_id": rid, "status": "done", "result": result}
        return {"request_id": rid}

    def report_result(self, device_id: str, request_id: str, result: dict) -> dict:
        self.results[request_id] = {"request_id": request_id, "status": "done", "result": result}
        return {"ok": True}

    def get_request(self, request_id: str) -> dict:
        return self.results.get(request_id, {"request_id": request_id, "status": "pending"})

    async def wait_result(self, request_id: str, timeout_s: float = 10.0) -> dict:
        return self.get_request(request_id)


# ── axstream computer over the phone-control queue ─────────────────────────

PHONE_ACTIONS = (
    "phone_devices",
    "phone_list_apps",
    "phone_open_app",
    "phone_read_screen",
    "phone_click_node",
    "phone_type_text",
    "phone_tap",
    "phone_swipe",
    "phone_screenshot",
    "phone_draw_guide_ink",
    "phone_clear_guide_ink",
    "phone_press_back",
    "phone_press_home",
    "phone_press_recents",
)


class PhoneQueueComputer:
    """axstream computer implementation backed by the paired-device queue.

    Every command is enqueued as an Agent 6 phone action and awaited through
    GET /requests/{id}. Destructive actions require an approval ticket from
    `ticket_provider(action, args)` (the FreeFall HMAC ticket service);
    without one the adapter fails closed before enqueueing.
    """

    def __init__(
        self,
        device_id: str,
        queue: Optional[Any] = None,
        *,
        screen_size: tuple[int, int] = (1080, 2400),
        ticket_provider: Optional[Callable[[str, dict], Optional[str]]] = None,
        timeout_s: float = 20.0,
        poll_ms: int = 25,
        title: str = "phone",
    ):
        self.device_id = device_id
        self.queue = queue or PhoneQueueClient(timeout_s=timeout_s)
        self.screen_size = screen_size
        self.ticket_provider = ticket_provider
        self.timeout_s = timeout_s
        self.poll_ms = poll_ms
        self.title = title
        self._last_elements: list[dict] = []
        self._closed = False

    async def connect(self) -> None:
        self._closed = False

    async def close(self) -> None:
        self._closed = True

    async def fast_cursor(self) -> None:
        return None

    async def _wait(self, request_id: str) -> dict:
        deadline = time.monotonic() + self.timeout_s
        while True:
            state = await asyncio.to_thread(self._get_state, request_id)
            status = state.get("status", "done")
            if status in ("done", "completed", "ok", "success", "error", "failed", "rejected", "expired"):
                if status in ("error", "failed", "rejected", "expired"):
                    raise PhoneQueueError(state.get("error") or f"phone request {request_id} {status}")
                result = state.get("result", state)
                return result if isinstance(result, dict) else {"value": result}
            if time.monotonic() >= deadline:
                raise PhoneQueueError(f"phone request {request_id} timed out after {self.timeout_s}s")
            await asyncio.sleep(self.poll_ms / 1000)

    def _get_state(self, request_id: str) -> dict:
        if hasattr(self.queue, "get_request"):
            return self.queue.get_request(request_id)
        raise PhoneQueueError("queue object lacks get_request")

    async def call(self, action: str, args: Optional[dict] = None, *, require_ticket: bool = False) -> dict:
        if action not in PHONE_ACTIONS:
            raise PhoneQueueError(f"unknown phone action {action!r}")
        args = dict(args or {})
        ticket = None
        if require_ticket or action in DESTRUCTIVE_PHONE_ACTIONS:
            ticket = self.ticket_provider(action, args) if self.ticket_provider is not None else None
            if not ticket:
                raise ApprovalRequired(f"{action} requires a single-use HMAC approval ticket")
        enqueued = await asyncio.to_thread(
            self.queue.enqueue, action, args, device_id=self.device_id, approval_ticket=ticket
        )
        request_id = enqueued.get("request_id") or enqueued.get("id")
        if not request_id:
            raise PhoneQueueError(f"queue did not return a request id for {action}")
        return await self._wait(request_id)

    # -- axstream computer surface ----------------------------------------

    async def window_snapshot(self, with_screenshot: bool = False) -> Optional[WindowSnapshot]:
        result = await self.call("phone_read_screen", {})
        raw_elements = result.get("elements") or result.get("nodes") or []
        elements: list[dict] = []
        for idx, el in enumerate(raw_elements):
            if not isinstance(el, dict):
                continue
            frame = el.get("frame") or el.get("bounds") or {}
            elements.append({
                "element_index": el.get("element_index", idx),
                "node_id": el.get("node_id", el.get("id")),
                "role": el.get("role") or el.get("className") or "AXUnknown",
                "label": el.get("label") or el.get("text") or el.get("contentDescription") or el.get("title") or "",
                "value": el.get("value") or "",
                "frame": frame if isinstance(frame, dict) else {},
            })
        self._last_elements = elements
        w, h = self.screen_size
        return WindowSnapshot(
            pid=1,
            window_id=1,
            title=self.title,
            elements=elements,
            bounds={"x": 0, "y": 0, "width": w, "height": h},
            screenshot_size=None,
            shot_path=None,
            fresh_shot=False,
        )

    async def window_geometry(self, fresh_shot: bool = False) -> Optional[WindowSnapshot]:
        w, h = self.screen_size
        shot_path = None
        fresh = False
        if fresh_shot:
            result = await self.call("phone_screenshot", {})
            shot_path = result.get("path") or result.get("file") or result.get("screenshot_path")
            fresh = bool(shot_path)
        return WindowSnapshot(
            pid=1,
            window_id=1,
            title=self.title,
            elements=[],
            bounds={"x": 0, "y": 0, "width": w, "height": h},
            screenshot_size=(w, h),
            shot_path=shot_path,
            fresh_shot=fresh,
        )

    async def click_element(self, pid: int, window_id: int, element_index: int) -> dict:
        node_id = None
        for el in self._last_elements:
            if el.get("element_index") == element_index:
                node_id = el.get("node_id")
                break
        args: dict[str, Any] = {"element_index": element_index}
        if node_id is not None:
            args["node_id"] = node_id
        await self.call("phone_click_node", args)
        return {"path": "ax", "effect": "verifiable"}

    async def double_click_element(self, pid: int, window_id: int, element_index: int) -> dict:
        await self.call("phone_click_node", {"element_index": element_index, "click_type": "double"})
        return {"path": "ax", "effect": "verifiable"}

    async def right_click_element(self, pid: int, window_id: int, element_index: int) -> dict:
        await self.call("phone_click_node", {"element_index": element_index, "click_type": "long"})
        return {"path": "ax", "effect": "verifiable"}

    async def click_window_pixel(self, pid: int, window_id: int, x: float, y: float) -> dict:
        await self.call("phone_tap", {"x": round(x), "y": round(y)})
        return {"path": "cgevent", "effect": "unverifiable"}

    async def double_click_window_pixel(self, pid: int, window_id: int, x: float, y: float) -> dict:
        await self.call("phone_tap", {"x": round(x), "y": round(y), "count": 2})
        return {"path": "cgevent", "effect": "unverifiable"}

    async def right_click_window_pixel(self, pid: int, window_id: int, x: float, y: float) -> dict:
        await self.call("phone_tap", {"x": round(x), "y": round(y), "button": "right"})
        return {"path": "cgevent", "effect": "unverifiable"}

    async def drag(self, source: dict, dest: dict) -> dict:
        x1, y1 = _target_xy(source)
        x2, y2 = _target_xy(dest)
        await self.call("phone_swipe", {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "duration_ms": 300})
        return {"via": "phone_swipe"}

    async def type_text(self, text: str) -> None:
        await self.call("phone_type_text", {"text": text}, require_ticket=True)

    async def key(self, keys: list[str]) -> None:
        norm = [str(k).lower() for k in keys]
        joined = "+".join(norm)
        if joined in ("back", "esc", "escape"):
            await self.call("phone_press_back", {})
        elif any(k in norm for k in ("home", "h")) and len(norm) <= 2:
            await self.call("phone_press_home", {})
        elif any(k in norm for k in ("recents", "app_switch", "overview")):
            await self.call("phone_press_recents", {})
        else:
            raise PhoneQueueError(f"unsupported phone key chord {keys!r}")

    async def scroll(self, direction: str, clicks: int = 3) -> None:
        w, h = self.screen_size
        cx, cy = w // 2, h // 2
        deltas = {"up": (0, -400), "down": (0, 400), "left": (-400, 0), "right": (400, 0)}
        if direction not in deltas:
            raise PhoneQueueError(f"bad scroll direction {direction!r}")
        dx, dy = deltas[direction]
        await self.call("phone_swipe", {
            "x1": cx - dx // 2, "y1": cy - dy // 2,
            "x2": cx + dx // 2, "y2": cy + dy // 2,
            "duration_ms": 250, "steps": max(1, int(clicks)),
        })

    async def open(self, target: str) -> None:
        if "://" in str(target):
            await self.call("phone_open_url", {"url": target}, require_ticket=True)
        else:
            await self.call("phone_open_app", {"package": target, "app": target})

    async def move(self, x: float, y: float) -> None:
        return None

    async def tap(self, x: int, y: int) -> dict:
        return await self.call("phone_tap", {"x": x, "y": y})

    async def open_app(self, package: str) -> dict:
        return await self.call("phone_open_app", {"package": package})

    async def press_back(self) -> dict:
        return await self.call("phone_press_back", {})

    async def draw_guide_ink(self, lines: list | dict) -> dict:
        return await self.call("phone_draw_guide_ink", {"lines": lines})

    async def clear_guide_ink(self) -> dict:
        return await self.call("phone_clear_guide_ink", {})

    async def screenshot(self) -> dict:
        return await self.call("phone_screenshot", {})


def _target_xy(target: dict) -> tuple[float, float]:
    if "x" in target and "y" in target:
        return float(target["x"]), float(target["y"])
    win = target.get("win")
    if isinstance(win, dict):
        return float(win.get("fx", 0)) * float(win.get("w", 0)), float(win.get("fy", 0)) * float(win.get("h", 0))
    raise PhoneQueueError(f"target has no coordinates: {target!r}")


# ── desktop FreeFall executor ──────────────────────────────────────────────

FREEFFALL_MODES = ("dry-run", "guide", "background", "drive")
GUIDE_ONLY_DO = frozenset({"point", "wait", "wait_until", "observe"})


class ModeViolation(RuntimeError):
    pass


def op_to_freefall_line(op: dict) -> str:
    """Translate one axstream op into a FreeFall protocol command line."""
    kind = op.get("op")
    if kind == "observe":
        return "observe"
    if kind == "assert":
        return "assert " + json.dumps(op.get("target") or {}, ensure_ascii=False, separators=(",", ":"))
    if kind != "act":
        return str(kind)
    do = op.get("do")
    target = op.get("target")
    if do == "open":
        return f'open "{target}"'
    if do in ("click", "double_click", "right_click"):
        return do.replace("_", " ") + " " + json.dumps(target or {}, ensure_ascii=False, separators=(",", ":"))
    if do == "type":
        return "type " + json.dumps(op.get("text", ""), ensure_ascii=False)
    if do == "key":
        return "key " + "+".join(str(k) for k in op.get("keys") or [])
    if do == "scroll":
        return f"scroll {op.get('direction', 'down')} {int(op.get('clicks', 3))}"
    if do == "move":
        return "move " + json.dumps(target or {}, ensure_ascii=False, separators=(",", ":"))
    if do == "wait":
        return f"wait {int(op.get('ms', 300))}"
    if do == "wait_until":
        return "wait_until " + json.dumps(target or {}, ensure_ascii=False, separators=(",", ":"))
    if do == "drag":
        return "drag " + json.dumps({"from": op.get("from"), "to": op.get("to")}, ensure_ascii=False, separators=(",", ":"))
    return f"{do} " + json.dumps(op, ensure_ascii=False, separators=(",", ":"))


class FreeFallDesktopExecutor:
    """Compile axstream ops into FreeFall protocol v1 commands and enforce modes.

    - dry-run (default): plans every command, posts nothing to the sink.
    - guide: only point/draw/observe are allowed; input-posting ops refuse.
    - background / drive: commands are posted through `sink(commands)` only
      when the caller supplies an approval ticket for risky ops.
    """

    def __init__(self, mode: str = "dry-run", sink: Optional[Callable[[list[dict]], Any]] = None,
                 session_id: str = "quanty-macro"):
        if mode not in FREEFFALL_MODES:
            raise ValueError(f"unknown mode {mode!r}; expected one of {FREEFFALL_MODES}")
        self.mode = mode
        self.sink = sink
        self.session_id = session_id

    def validate(self, ops: list[dict]) -> None:
        from axstream.spec import risk_of

        for op in ops:
            do = op.get("do") if op.get("op") == "act" else op.get("op")
            if self.mode == "guide" and op.get("op") in ("act", "assert") and do not in GUIDE_ONLY_DO:
                raise ModeViolation(f"guide mode never acts: refused {do!r}")
            if self.mode in ("background", "drive") and risk_of(op) == "risky" and not op.get("approval_ticket"):
                raise ModeViolation(f"{self.mode} mode requires an approval ticket for risky op {do!r}")

    def build_commands(self, ops: list[dict]) -> list[dict]:
        self.validate(ops)
        cmds: list[dict] = []
        for i, op in enumerate(ops):
            cmds.append({
                "cmd_id": f"{i + 1:04d}",
                "seq": i + 1,
                "frame_seq": 0,
                "mode": self.mode,
                "line": op_to_freefall_line(op),
            })
        return cmds

    def build_envelopes(self, ops: list[dict], task: str = "") -> list[dict]:
        cmds = self.build_commands(ops)
        if not cmds:
            return []
        data: dict[str, Any] = {"cmds": cmds, "frame_seq": 0}
        if task:
            data["turn"] = task
        return [{
            "type": "computer.commands",
            "id": f"cmd-{uuid.uuid4().hex[:12]}",
            "session": self.session_id,
            "ts": time.time(),
            "data": data,
        }]

    def execute(self, ops: list[dict], task: str = "") -> dict:
        envelopes = self.build_envelopes(ops, task=task)
        executed = False
        if self.mode in ("background", "drive") and envelopes and self.sink is not None:
            self.sink([cmd for env in envelopes for cmd in env["data"]["cmds"]])
            executed = True
        return {
            "mode": self.mode,
            "executed": executed,
            "commands": [cmd for env in envelopes for cmd in env["data"]["cmds"]],
            "envelopes": envelopes,
        }
