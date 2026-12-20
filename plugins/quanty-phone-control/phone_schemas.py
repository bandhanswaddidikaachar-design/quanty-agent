"""JSON schemas + tool metadata for the Quanty Phone Control plugin (stdlib only)."""

from __future__ import annotations

from typing import Any

TOOLSET = "quanty_phone"

DEVICE_ID_PROP = {
    "type": "string",
    "description": "Paired Quanty device id from phone_devices (e.g. qdev_...).",
}
WAIT_PROP = {
    "type": "integer",
    "minimum": 0,
    "maximum": 20,
    "description": "Seconds to wait for the device result before returning pending (default 15).",
}
APPROVAL_PROP = {
    "type": "string",
    "description": (
        "Server-signed single-use approval ticket (qt1.<payload>.<sig>). Omit it to request "
        "user approval; the tool then returns approval_required with an approval_id and enqueues nothing."
    ),
}
GUIDE_STEP_SCHEMA = {
    "type": "object",
    "description": (
        "One Guide Mode ink step drawn in screen pixels over any app (click-through overlay): "
        "arrow{x1,y1,x2,y2}, ring{x,y}, callout{x,y,text|label}."
    ),
    "properties": {
        "type": {"type": "string", "enum": ["arrow", "ring", "callout"]},
        "x": {"type": "number"},
        "y": {"type": "number"},
        "x1": {"type": "number"},
        "y1": {"type": "number"},
        "x2": {"type": "number"},
        "y2": {"type": "number"},
        "text": {"type": "string"},
        "label": {"type": "string"},
    },
    "required": ["type"],
}

TOOL_SPECS: dict[str, dict[str, Any]] = {
    "phone_devices": {
        "description": "List paired Quanty Android devices, their policy allowlist and status. Never returns tokens.",
        "properties": {},
        "required": [],
    },
    "phone_list_apps": {
        "description": "List launchable apps on a paired device (use to choose packages for the allowlist).",
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "include_system": {"type": "boolean", "description": "Include system apps (default false)."},
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id"],
    },
    "phone_open_app": {
        "description": "Open an allowlisted app on the paired device. Fails closed if the package is not allowlisted.",
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "package_name": {"type": "string", "description": "Android package name (must be in the device allowlist)."},
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id", "package_name"],
    },
    "phone_read_screen": {
        "description": "Read the active screen's accessibility tree with sensitive-fields redacted. Triggers HANDOFF_WAITING_USER on password/OTP/PIN/CAPTCHA.",
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "max_nodes": {"type": "integer", "minimum": 1, "maximum": 200},
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id"],
    },
    "phone_click_node": {
        "description": "Click a node id returned by phone_read_screen.",
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "node_id": {"type": "string", "description": "Node id such as n12 from phone_read_screen."},
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id", "node_id"],
    },
    "phone_type_text": {
        "description": (
            "DESTRUCTIVE: type text into a non-sensitive editable node. Requires a server-signed approval ticket "
            "(HMAC-SHA256 canonical ticketId|action|target|expiresAt|nonce, action phone_type_text). Without one, "
            "returns approval_required and queues nothing."
        ),
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "node_id": {"type": "string"},
            "text": {"type": "string"},
            "approval_ticket": APPROVAL_PROP,
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id", "node_id", "text"],
    },
    "phone_open_url": {
        "description": (
            "DESTRUCTIVE: open an http/https URL on the device. Requires a server-signed approval ticket "
            "(action phone_open_url, target url:<url>). Without one, returns approval_required."
        ),
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "url": {"type": "string"},
            "approval_ticket": APPROVAL_PROP,
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id", "url"],
    },
    "phone_share": {
        "description": (
            "DESTRUCTIVE: open the Android share sheet with text. Requires a server-signed approval ticket "
            "(action phone_share, target share:sha256:<sha256(text)>). Without one, returns approval_required."
        ),
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "text": {"type": "string"},
            "title": {"type": "string"},
            "approval_ticket": APPROVAL_PROP,
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id", "text"],
    },
    "phone_tap": {
        "description": "Tap screen coordinates (native pixels) on the paired device.",
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "x": {"type": "number"},
            "y": {"type": "number"},
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id", "x", "y"],
    },
    "phone_swipe": {
        "description": "Swipe from (x1,y1) to (x2,y2) in native pixels.",
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "x1": {"type": "number"},
            "y1": {"type": "number"},
            "x2": {"type": "number"},
            "y2": {"type": "number"},
            "duration_ms": {"type": "integer", "minimum": 50, "maximum": 3000},
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id", "x1", "y1", "x2", "y2"],
    },
    "phone_screenshot": {
        "description": "Capture a downscaled JPEG screenshot (base64) for vision grounding. Refused during OTP/password handoff (API 30+).",
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "max_dim": {"type": "integer", "minimum": 256, "maximum": 1600, "description": "Max width/height in pixels (default 1024)."},
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id"],
    },
    "phone_draw_guide_ink": {
        "description": "Draw click-through Guide Mode ink (arrows, rings, callouts) over ANY app on the device while the user taps freely underneath.",
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "steps": {"type": "array", "items": GUIDE_STEP_SCHEMA, "minItems": 1, "maxItems": 40},
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id", "steps"],
    },
    "phone_clear_guide_ink": {
        "description": "Clear all Guide Mode ink and the Listening HUD pill on the device.",
        "properties": {
            "device_id": DEVICE_ID_PROP,
            "wait_seconds": WAIT_PROP,
        },
        "required": ["device_id"],
    },
    "phone_press_back": {
        "description": "Press the Android Back button on the paired device.",
        "properties": {"device_id": DEVICE_ID_PROP, "wait_seconds": WAIT_PROP},
        "required": ["device_id"],
    },
    "phone_press_home": {
        "description": "Press the Android Home button on the paired device.",
        "properties": {"device_id": DEVICE_ID_PROP, "wait_seconds": WAIT_PROP},
        "required": ["device_id"],
    },
    "phone_press_recents": {
        "description": "Open Android Recents on the paired device.",
        "properties": {"device_id": DEVICE_ID_PROP, "wait_seconds": WAIT_PROP},
        "required": ["device_id"],
    },
}

TOOL_NAMES = list(TOOL_SPECS.keys())


def tool_schema(name: str) -> dict[str, Any]:
    spec = TOOL_SPECS[name]
    return {
        "name": name,
        "description": spec["description"],
        "parameters": {
            "type": "object",
            "properties": spec["properties"],
            "required": spec["required"],
        },
    }
