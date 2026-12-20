"""Durable SQLite store for the Quanty Phone Control plugin (Host 1 command queue).

Standard library only (sqlite3, hmac, hashlib, secrets). Contains:
  - pairing codes (hashed, one-time, short-lived) and devices (device tokens stored as SHA-256 hashes)
  - per-device policy (fail-closed allowed_packages allowlist + options)
  - command queue with claim leases and timestamped results
  - approvals for destructive phone actions
  - HMAC-SHA256 single-use approval tickets with canonical payload
        ticketId|action|target|expiresAt|nonce
  - redacted audit log

Ticket wire format: "qt1." + base64url_nopad(JSON payload) + "." + hmac_sha256_hex(canonical)
Targets:
  phone_type_text -> "type:<nodeId>:<sha256hex(text)>"
  phone_open_url  -> "url:<trimmed url>"
  phone_share     -> "share:sha256:<sha256hex(text)>"
"""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import urllib.parse
from pathlib import Path
from typing import Any, Iterator, Optional

PLUGIN_NAME = "quanty-phone-control"
DB_FILENAME = "queue.db"
TICKET_SECRET_FILE = "ticket_secret"

DEFAULT_PAIRING_TTL = 300
DEFAULT_TICKET_TTL = 300
DEFAULT_LEASE_SECONDS = 35
DEFAULT_REQUEST_TTL = 300
DEFAULT_APPROVAL_TTL = 600
MAX_CLAIM = 4

DESTRUCTIVE_ACTIONS = ("phone_type_text", "phone_open_url", "phone_share")
POLICY_EXEMPT_TOOLS = frozenset({"phone_list_apps", "phone_devices"})

_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{3,80}$")
_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
_SENSITIVE_KEY_RE = re.compile(
    r"token|secret|password|passcode|otp|\bpin\b|cvv|ticket|authorization|cookie|base64|private",
    re.IGNORECASE,
)
_SECRET_VALUE_RE = re.compile(
    r"(?i)(bearer\s+[A-Za-z0-9._~+/=-]{8,}|sk-[A-Za-z0-9_-]{8,}|eyJ[A-Za-z0-9._-]{16,})",
)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class StoreError(Exception):
    status = 400
    code = "STORE_ERROR"

    def __init__(self, message: str, code: Optional[str] = None, status: Optional[int] = None):
        super().__init__(message)
        if code:
            self.code = code
        if status is not None:
            self.status = status


class ValidationError(StoreError):
    status = 400
    code = "VALIDATION_ERROR"


class UnauthorizedError(StoreError):
    status = 401
    code = "DEVICE_TOKEN_REQUIRED"


class ForbiddenError(StoreError):
    status = 403
    code = "DEVICE_TOKEN_INVALID"


class NotFoundError(StoreError):
    status = 404
    code = "NOT_FOUND"


class ConflictError(StoreError):
    status = 409
    code = "CONFLICT"


class PolicyError(StoreError):
    status = 403
    code = "PACKAGE_NOT_ALLOWED"


class TicketError(StoreError):
    status = 401
    code = "TICKET_INVALID"


class ApprovalRequiredError(TicketError):
    status = 401
    code = "APPROVAL_REQUIRED"


class TicketInvalidError(TicketError):
    status = 401
    code = "TICKET_INVALID"


class TicketExpiredError(TicketError):
    status = 401
    code = "TICKET_EXPIRED"


class TicketReplayedError(TicketError):
    status = 409
    code = "TICKET_REPLAYED"


@dataclasses.dataclass(frozen=True)
class Ticket:
    ticket: str
    ticket_id: str
    action: str
    target: str
    expires_at: int
    nonce: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket": self.ticket,
            "ticket_id": self.ticket_id,
            "action": self.action,
            "target": self.target,
            "expires_at": self.expires_at,
            "nonce": self.nonce,
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now() -> float:
    return time.time()


def _iso(ts: Optional[float]) -> Optional[str]:
    if ts is None:
        return None
    return (
        datetime.datetime.fromtimestamp(float(ts), datetime.timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _token_hash(token: str) -> str:
    return _sha256_hex(token)


def _hash_pairing_code(code: str) -> str:
    return _sha256_hex("quanty-pair:" + code)


def _b64url_nopad(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    padded = text + "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def canonical_action(action: str) -> str:
    value = str(action or "").strip()
    mapping = {
        "typeText": "phone_type_text",
        "openUrl": "phone_open_url",
        "share": "phone_share",
        "phone_type_text": "phone_type_text",
        "phone_open_url": "phone_open_url",
        "phone_share": "phone_share",
    }
    return mapping.get(value, value)


def compute_target(action: str, *, node_id: str = "", text: str = "", url: str = "") -> str:
    """Canonical ticket target; Android QuantyTicketVerifier.computeTarget must match exactly."""
    canon = canonical_action(action)
    if canon == "phone_type_text":
        return f"type:{node_id.strip()}:{_sha256_hex(text)}"
    if canon == "phone_open_url":
        return f"url:{url.strip()}"
    if canon == "phone_share":
        return f"share:sha256:{_sha256_hex(text)}"
    raise ValidationError(f"Unsupported approval action: {action}", "UNSUPPORTED_ACTION")


def canonical_payload(ticket_id: str, action: str, target: str, expires_at: int, nonce: str) -> str:
    """Exact canonical string signed by HMAC-SHA256: ticketId|action|target|expiresAt|nonce."""
    return f"{ticket_id}|{action}|{target}|{expires_at}|{nonce}"


def sign_canonical(secret: str, canonical: str) -> str:
    return hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def issue_ticket(
    secret: str,
    action: str,
    target: str,
    *,
    ttl_seconds: Optional[int] = None,
    ticket_id: Optional[str] = None,
    nonce: Optional[str] = None,
    now: Optional[float] = None,
) -> Ticket:
    """Create a signed single-use ticket. No database writes; verify_ticket consumes the nonce."""
    canon = canonical_action(action)
    if canon not in DESTRUCTIVE_ACTIONS:
        raise ValidationError(f"Action {action!r} is not an approval-gated action", "UNSUPPORTED_ACTION")
    if not isinstance(target, str) or not target.strip():
        raise ValidationError("Ticket target is required", "INVALID_TARGET")
    ttl = DEFAULT_TICKET_TTL if ttl_seconds is None else int(ttl_seconds)
    base = time.time() if now is None else float(now)
    expires_at = int(base) + ttl
    tid = ticket_id or ("tkt_" + secrets.token_hex(8))
    nonce_value = nonce or secrets.token_hex(16)
    payload = {
        "ticketId": tid,
        "action": canon,
        "target": target,
        "expiresAt": expires_at,
        "nonce": nonce_value,
    }
    canonical = canonical_payload(tid, canon, target, expires_at, nonce_value)
    signature = sign_canonical(secret, canonical)
    encoded = _b64url_nopad(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    return Ticket(
        ticket=f"qt1.{encoded}.{signature}",
        ticket_id=tid,
        action=canon,
        target=target,
        expires_at=expires_at,
        nonce=nonce_value,
    )


def parse_ticket_payload(ticket: str) -> dict[str, Any]:
    if not isinstance(ticket, str) or not ticket.strip():
        raise ApprovalRequiredError("Approval ticket is required", "APPROVAL_REQUIRED")
    raw = ticket.strip()
    parts = raw.split(".")
    if len(parts) != 3 or parts[0] != "qt1":
        raise TicketInvalidError("Malformed approval ticket", "TICKET_INVALID")
    try:
        data = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception:
        raise TicketInvalidError("Approval ticket payload is malformed", "TICKET_INVALID") from None
    if not isinstance(data, dict):
        raise TicketInvalidError("Approval ticket payload is malformed", "TICKET_INVALID")
    for key in ("ticketId", "action", "target", "nonce"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise TicketInvalidError("Approval ticket is missing required fields", "TICKET_INVALID")
    if not isinstance(data.get("expiresAt"), int) or isinstance(data.get("expiresAt"), bool):
        raise TicketInvalidError("Approval ticket expiresAt is invalid", "TICKET_INVALID")
    return data


def verify_ticket_signature(
    secret: str,
    ticket: str,
    *,
    action: Optional[str] = None,
    target: Optional[str] = None,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Pure verification (no replay consumption): signature, action/target match, expiry."""
    data = parse_ticket_payload(ticket)
    parts = ticket.strip().split(".")
    provided_sig = parts[2].strip().lower()
    canonical = canonical_payload(
        data["ticketId"], data["action"], data["target"], int(data["expiresAt"]), data["nonce"]
    )
    expected_sig = sign_canonical(secret, canonical)
    if not hmac.compare_digest(expected_sig, provided_sig):
        raise TicketInvalidError("Approval ticket signature is invalid", "TICKET_INVALID")
    if action is not None and data["action"] != canonical_action(action):
        raise TicketInvalidError("Approval ticket is for a different action", "TICKET_INVALID")
    if target is not None and data["target"] != target:
        raise TicketInvalidError("Approval ticket target does not match this request", "TICKET_INVALID")
    current = time.time() if now is None else float(now)
    if int(data["expiresAt"]) <= int(current):
        raise TicketExpiredError("Approval ticket has expired", "TICKET_EXPIRED")
    return data


def redact_target(target: Optional[str]) -> str:
    value = str(target or "").strip()
    if not value:
        return ""
    if value.startswith("url:"):
        try:
            parsed = urllib.parse.urlsplit(value[4:])
            host = parsed.hostname or ""
            port = f":{parsed.port}" if parsed.port else ""
            scheme = parsed.scheme or "https"
            path = parsed.path if parsed.path not in ("", "/") else ""
            return f"url:{scheme}://{host}{port}{path}"[:160]
        except Exception:
            return "url:<redacted>"
    value = _SECRET_VALUE_RE.sub("[redacted]", value)
    return value[:160]


def _sanitize_value(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return "[truncated]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if len(value) > 300:
            value = value[:300] + "…"
        return _SECRET_VALUE_RE.sub("[redacted]", value)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in list(value.items())[:50]:
            key_str = str(key)
            if _SENSITIVE_KEY_RE.search(key_str):
                out[key_str] = "[redacted]"
            else:
                out[key_str] = _sanitize_value(item, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(item, depth + 1) for item in list(value)[:50]]
    return _SECRET_VALUE_RE.sub("[redacted]", str(value))[:300]


def redact_detail(detail: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(detail, dict):
        return {}
    return _sanitize_value(detail)


def resolve_data_dir(data_dir: Optional[str | Path] = None) -> Path:
    if data_dir is not None:
        path = Path(data_dir).expanduser()
    else:
        env_dir = os.environ.get("QUANTY_PHONE_DATA_DIR", "").strip()
        if env_dir:
            path = Path(env_dir).expanduser()
        else:
            hermes_home = os.environ.get("HERMES_HOME", "").strip()
            base = Path(hermes_home).expanduser() if hermes_home else (Path.home() / ".hermes")
            path = base / "plugin-data" / PLUGIN_NAME
    path.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)
    return path


def load_or_create_ticket_secret(data_dir: Path, env_secret: Optional[str] = None) -> str:
    env_value = (env_secret if env_secret is not None else os.environ.get("QUANTY_PHONE_TICKET_SECRET", "")).strip()
    if env_value:
        return env_value
    secret_path = data_dir / TICKET_SECRET_FILE
    try:
        if secret_path.is_file():
            existing = secret_path.read_text(encoding="utf-8").strip()
            if existing:
                return existing
    except OSError:
        pass
    generated = secrets.token_hex(32)
    try:
        fd = os.open(str(secret_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, (generated + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        with contextlib.suppress(OSError):
            os.chmod(secret_path, 0o600)
        return generated
    except FileExistsError:
        return secret_path.read_text(encoding="utf-8").strip() or generated
    except OSError:
        return generated


def _validate_device_id(device_id: Any) -> str:
    if not isinstance(device_id, str) or not _DEVICE_ID_RE.fullmatch(device_id):
        raise ValidationError(
            "device_id must be 3-64 characters of letters, digits, dot, underscore or hyphen",
            "INVALID_DEVICE_ID",
        )
    return device_id


def _validate_request_id(request_id: Any) -> str:
    if not isinstance(request_id, str) or not _REQUEST_ID_RE.fullmatch(request_id):
        raise ValidationError("request_id is invalid", "INVALID_REQUEST_ID")
    return request_id


def _validate_allowed_packages(packages: Any) -> list[str]:
    if packages is None:
        return []
    if not isinstance(packages, list):
        raise ValidationError("allowed_packages must be a list of Android package names", "INVALID_ALLOWED_PACKAGES")
    if len(packages) > 200:
        raise ValidationError("allowed_packages accepts at most 200 packages", "INVALID_ALLOWED_PACKAGES")
    cleaned: list[str] = []
    for item in packages:
        if not isinstance(item, str) or not _PACKAGE_RE.fullmatch(item.strip()) or len(item.strip()) > 200:
            raise ValidationError(
                "allowed_packages entries must be Android package names (e.g. com.example.app)",
                "INVALID_ALLOWED_PACKAGES",
            )
        pkg = item.strip()
        if pkg not in cleaned:
            cleaned.append(pkg)
    return cleaned


SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT 'android',
    model TEXT NOT NULL DEFAULT '',
    manufacturer TEXT NOT NULL DEFAULT '',
    info_json TEXT NOT NULL DEFAULT '{}',
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    token_hash TEXT NOT NULL,
    policy_json TEXT NOT NULL DEFAULT '{"allowed_packages":[],"options":{}}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    paired_at REAL,
    last_seen_at REAL
);
CREATE TABLE IF NOT EXISTS pairing_codes (
    code_hash TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    used_at REAL,
    device_id TEXT
);
CREATE TABLE IF NOT EXISTS requests (
    request_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    tool TEXT NOT NULL,
    action TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    expires_at REAL,
    lease_id TEXT,
    lease_until REAL,
    claimed_at REAL,
    completed_at REAL,
    result_json TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_requests_device_status
    ON requests(device_id, status, created_at);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    tool TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    args_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    expires_at REAL,
    decided_at REAL,
    decided_by TEXT,
    request_id TEXT,
    note TEXT,
    steer_instruction TEXT
);
CREATE TABLE IF NOT EXISTS used_nonces (
    nonce TEXT PRIMARY KEY,
    ticket_id TEXT NOT NULL,
    expires_at REAL NOT NULL,
    consumed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    event TEXT NOT NULL,
    device_id TEXT,
    actor TEXT,
    action TEXT,
    target TEXT,
    result TEXT,
    detail_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Store:
    def __init__(
        self,
        data_dir: Optional[str | Path] = None,
        *,
        db_filename: str = DB_FILENAME,
        ticket_secret: Optional[str] = None,
        ticket_ttl: Optional[int] = None,
        pairing_ttl: Optional[int] = None,
        lease_seconds: Optional[int] = None,
        request_ttl: Optional[int] = None,
        approval_ttl: Optional[int] = None,
    ):
        self.data_dir = resolve_data_dir(data_dir)
        self.db_path = self.data_dir / db_filename
        self.ticket_secret = (
            ticket_secret.strip()
            if isinstance(ticket_secret, str) and ticket_secret.strip()
            else load_or_create_ticket_secret(self.data_dir)
        )
        self.ticket_ttl = int(ticket_ttl if ticket_ttl is not None else os.environ.get("QUANTY_PHONE_TICKET_TTL", DEFAULT_TICKET_TTL))
        self.pairing_ttl = int(pairing_ttl if pairing_ttl is not None else DEFAULT_PAIRING_TTL)
        self.lease_seconds = int(lease_seconds if lease_seconds is not None else DEFAULT_LEASE_SECONDS)
        self.request_ttl = int(request_ttl if request_ttl is not None else DEFAULT_REQUEST_TTL)
        self.approval_ttl = int(approval_ttl if approval_ttl is not None else DEFAULT_APPROVAL_TTL)
        self._init_db()

    # -- DB plumbing ---------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def _init_db(self) -> None:
        with contextlib.closing(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            existing = {str(row[1]) for row in conn.execute("PRAGMA table_info(approvals)").fetchall()}
            if "steer_instruction" not in existing:
                conn.execute("ALTER TABLE approvals ADD COLUMN steer_instruction TEXT")
            conn.commit()
        with contextlib.suppress(OSError):
            os.chmod(self.db_path, 0o600)

    @contextlib.contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # -- Audit ---------------------------------------------------------------

    def _audit(
        self,
        conn: sqlite3.Connection,
        event: str,
        *,
        device_id: Optional[str] = None,
        actor: str = "system",
        action: Optional[str] = None,
        target: Optional[str] = None,
        result: str = "ok",
        detail: Optional[dict[str, Any]] = None,
    ) -> None:
        conn.execute(
            "INSERT INTO audit(ts, event, device_id, actor, action, target, result, detail_json) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                _now(),
                str(event)[:80],
                device_id,
                str(actor)[:60],
                str(action)[:80] if action else None,
                redact_target(target) or None,
                str(result)[:40],
                json.dumps(redact_detail(detail), ensure_ascii=False, separators=(",", ":")),
            ),
        )

    def audit(self, event: str, **kwargs: Any) -> None:
        with self._tx() as conn:
            self._audit(conn, event, **kwargs)

    def list_audit(self, limit: int = 100) -> dict[str, Any]:
        cap = max(1, min(int(limit or 100), 500))
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (cap,)
            ).fetchall()
        entries = []
        for row in rows:
            try:
                detail = json.loads(row["detail_json"] or "{}")
            except Exception:
                detail = {}
            entries.append(
                {
                    "id": row["id"],
                    "ts": _iso(row["ts"]),
                    "ts_epoch": row["ts"],
                    "event": row["event"],
                    "device_id": row["device_id"],
                    "actor": row["actor"],
                    "action": row["action"],
                    "target": row["target"],
                    "result": row["result"],
                    "detail": redact_detail(detail),
                }
            )
        return {"entries": entries, "count": len(entries)}

    # -- Pairing / devices ---------------------------------------------------

    def mint_pairing_code(self, ttl_seconds: Optional[int] = None) -> dict[str, Any]:
        try:
            ttl = int(ttl_seconds if ttl_seconds is not None else self.pairing_ttl)
        except (TypeError, ValueError):
            raise ValidationError("ttl_seconds must be an integer", "INVALID_TTL") from None
        if ttl < 1:
            raise ValidationError("ttl_seconds must be at least 1", "INVALID_TTL")
        ttl = min(ttl, 3600)
        code = secrets.token_urlsafe(12)
        now = _now()
        expires_at = now + ttl
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO pairing_codes(code_hash, created_at, expires_at, used_at, device_id) "
                "VALUES (?,?,?,NULL,NULL)",
                (_hash_pairing_code(code), now, expires_at),
            )
            self._audit(
                conn,
                "pairing_code_minted",
                actor="dashboard",
                result="ok",
                detail={"ttl_seconds": ttl, "expires_at": int(expires_at)},
            )
        return {
            "code": code,
            "uri": f"quanty://pair?code={code}",
            "expires_in": ttl,
            "expires_at": expires_at,
        }

    def complete_pairing(
        self,
        code: str,
        *,
        device_info: Optional[dict[str, Any]] = None,
        device_id: Optional[str] = None,
    ) -> dict[str, Any]:
        if not isinstance(code, str) or len(code.strip()) < 8:
            raise ValidationError("A valid pairing code is required", "INVALID_PAIRING_CODE")
        code = code.strip()
        info = device_info if isinstance(device_info, dict) else {}
        now = _now()
        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM pairing_codes WHERE code_hash=?", (_hash_pairing_code(code),)
            ).fetchone()
            if row is None:
                raise NotFoundError("Pairing code is invalid or unknown", "PAIRING_CODE_INVALID")
            if row["used_at"] is not None:
                raise ConflictError("Pairing code was already used", "PAIRING_CODE_USED")
            if float(row["expires_at"]) <= now:
                raise ConflictError("Pairing code has expired", "PAIRING_CODE_EXPIRED")
            new_device_id = device_id or row["device_id"] or ("qdev_" + secrets.token_hex(8))
            new_device_id = _validate_device_id(new_device_id)
            device_token = secrets.token_urlsafe(32)
            token_hash = _token_hash(device_token)
            name = str(info.get("name") or info.get("model") or "Android device")[:128]
            platform = str(info.get("platform") or "android")[:32]
            model = str(info.get("model") or "")[:128]
            manufacturer = str(info.get("manufacturer") or "")[:128]
            capabilities = info.get("capabilities")
            if not isinstance(capabilities, list):
                capabilities = []
            capabilities = [str(item)[:64] for item in capabilities[:32]]
            info_json = json.dumps(info, ensure_ascii=False, separators=(",", ":"))[:8000]
            policy = {"allowed_packages": [], "options": {"require_biometric": False, "allow_notifications": False}}
            existing = conn.execute(
                "SELECT device_id FROM devices WHERE device_id=?", (new_device_id,)
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE devices SET name=?, platform=?, model=?, manufacturer=?, info_json=?, "
                    "capabilities_json=?, token_hash=?, policy_json=?, updated_at=?, paired_at=?, "
                    "last_seen_at=NULL WHERE device_id=?",
                    (
                        name,
                        platform,
                        model,
                        manufacturer,
                        info_json,
                        json.dumps(capabilities, ensure_ascii=False),
                        token_hash,
                        json.dumps(policy, ensure_ascii=False),
                        now,
                        now,
                        new_device_id,
                    ),
                )
            else:
                conn.execute(
                    "INSERT INTO devices(device_id, name, platform, model, manufacturer, info_json, "
                    "capabilities_json, token_hash, policy_json, created_at, updated_at, paired_at, "
                    "last_seen_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL)",
                    (
                        new_device_id,
                        name,
                        platform,
                        model,
                        manufacturer,
                        info_json,
                        json.dumps(capabilities, ensure_ascii=False),
                        token_hash,
                        json.dumps(policy, ensure_ascii=False),
                        now,
                        now,
                        now,
                    ),
                )
            conn.execute(
                "UPDATE pairing_codes SET used_at=?, device_id=? WHERE code_hash=?",
                (now, new_device_id, row["code_hash"]),
            )
            self._audit(
                conn,
                "pairing_completed",
                device_id=new_device_id,
                actor="pairing",
                result="ok",
                detail={"platform": platform, "allowlist": 0},
            )
            device_row = conn.execute(
                "SELECT * FROM devices WHERE device_id=?", (new_device_id,)
            ).fetchone()
        return {
            "paired": True,
            "device_id": new_device_id,
            "device_token": device_token,
            "hmac_secret": self.ticket_secret,
            "ticket_ttl": self.ticket_ttl,
            "policy": policy,
            "device": self._public_device(device_row),
        }

    def _public_device(self, row: sqlite3.Row) -> dict[str, Any]:
        try:
            policy = json.loads(row["policy_json"] or "{}")
        except Exception:
            policy = {"allowed_packages": [], "options": {}}
        if not isinstance(policy, dict):
            policy = {"allowed_packages": [], "options": {}}
        policy.setdefault("allowed_packages", [])
        policy.setdefault("options", {})
        try:
            capabilities = json.loads(row["capabilities_json"] or "[]")
        except Exception:
            capabilities = []
        try:
            info = json.loads(row["info_json"] or "{}")
        except Exception:
            info = {}
        return {
            "device_id": row["device_id"],
            "name": row["name"],
            "platform": row["platform"],
            "model": row["model"],
            "manufacturer": row["manufacturer"],
            "capabilities": capabilities,
            "info": _sanitize_value(info),
            "policy": {
                "allowed_packages": list(policy.get("allowed_packages") or []),
                "options": dict(policy.get("options") or {}),
            },
            "paired": True,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "paired_at": row["paired_at"],
            "last_seen_at": row["last_seen_at"],
        }

    def _require_device(self, conn: sqlite3.Connection, device_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM devices WHERE device_id=?", (device_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Device {device_id!r} is not paired", "DEVICE_NOT_FOUND")
        return row

    def register_device(self, device_id: str, data: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        device_id = _validate_device_id(device_id)
        payload = data if isinstance(data, dict) else {}
        with self._tx() as conn:
            row = self._require_device(conn, device_id)
            name = str(payload.get("name", row["name"]) or row["name"])[:128]
            platform = str(payload.get("platform", row["platform"]) or row["platform"])[:32]
            model = str(payload.get("model", row["model"]) or row["model"])[:128]
            manufacturer = str(payload.get("manufacturer", row["manufacturer"]) or row["manufacturer"])[:128]
            capabilities = payload.get("capabilities", None)
            if capabilities is None:
                capabilities_json = row["capabilities_json"]
            else:
                if not isinstance(capabilities, list):
                    raise ValidationError("capabilities must be a list", "INVALID_CAPABILITIES")
                capabilities_json = json.dumps(
                    [str(item)[:64] for item in capabilities[:32]], ensure_ascii=False
                )
            info_json = row["info_json"]
            if isinstance(payload.get("info"), dict):
                info_json = json.dumps(payload["info"], ensure_ascii=False, separators=(",", ":"))[:8000]
            now = _now()
            conn.execute(
                "UPDATE devices SET name=?, platform=?, model=?, manufacturer=?, capabilities_json=?, "
                "info_json=?, updated_at=? WHERE device_id=?",
                (name, platform, model, manufacturer, capabilities_json, info_json, now, device_id),
            )
            self._audit(
                conn,
                "device_updated",
                device_id=device_id,
                actor="dashboard",
                result="ok",
                detail={"platform": platform},
            )
            updated = conn.execute("SELECT * FROM devices WHERE device_id=?", (device_id,)).fetchone()
        return self._public_device(updated)

    def set_policy(
        self,
        device_id: str,
        allowed_packages: Any = None,
        options: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        device_id = _validate_device_id(device_id)
        if allowed_packages is None:
            allowed_packages = []
        packages = _validate_allowed_packages(allowed_packages)
        if options is not None and not isinstance(options, dict):
            raise ValidationError("options must be an object", "INVALID_OPTIONS")
        with self._tx() as conn:
            row = self._require_device(conn, device_id)
            try:
                current = json.loads(row["policy_json"] or "{}")
            except Exception:
                current = {}
            if not isinstance(current, dict):
                current = {}
            merged_options = dict(current.get("options") or {})
            if options is not None:
                merged_options.update(_sanitize_value(options))
            policy = {"allowed_packages": packages, "options": merged_options}
            now = _now()
            conn.execute(
                "UPDATE devices SET policy_json=?, updated_at=? WHERE device_id=?",
                (json.dumps(policy, ensure_ascii=False), now, device_id),
            )
            self._audit(
                conn,
                "policy_updated",
                device_id=device_id,
                actor="dashboard",
                result="ok",
                detail={"allowed_packages_count": len(packages), "option_keys": sorted(merged_options.keys())},
            )
            updated = conn.execute("SELECT * FROM devices WHERE device_id=?", (device_id,)).fetchone()
        return self._public_device(updated)

    def list_devices(self) -> dict[str, Any]:
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute("SELECT * FROM devices ORDER BY paired_at DESC, device_id ASC").fetchall()
        devices = [self._public_device(row) for row in rows]
        return {"devices": devices, "count": len(devices)}

    def get_device(self, device_id: str) -> dict[str, Any]:
        device_id = _validate_device_id(device_id)
        with contextlib.closing(self._connect()) as conn:
            row = self._require_device(conn, device_id)
        return self._public_device(row)

    @staticmethod
    def _device_policy(row: sqlite3.Row) -> dict[str, Any]:
        try:
            policy = json.loads(row["policy_json"] or "{}")
        except Exception:
            policy = {}
        if not isinstance(policy, dict):
            policy = {}
        return {
            "allowed_packages": list(policy.get("allowed_packages") or []),
            "options": dict(policy.get("options") or {}),
        }

    def _require_device_token(self, conn: sqlite3.Connection, device_id: str, token: Optional[str]) -> sqlite3.Row:
        if not isinstance(token, str) or len(token.strip()) < 24:
            raise UnauthorizedError("X-Quanty-Device-Token header is required", "DEVICE_TOKEN_REQUIRED")
        row = conn.execute("SELECT * FROM devices WHERE device_id=?", (device_id,)).fetchone()
        if row is None:
            raise ForbiddenError("Device token is invalid", "DEVICE_TOKEN_INVALID")
        actual = _token_hash(token.strip())
        if not hmac.compare_digest(str(row["token_hash"]), actual):
            raise ForbiddenError("Device token is invalid", "DEVICE_TOKEN_INVALID")
        return row

    # -- Policy enforcement for tools ---------------------------------------

    def check_tool_policy(self, device_id: str, tool: str, args: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Server-side fail-closed allowlist enforcement. Returns the public device."""
        device_id = _validate_device_id(device_id)
        parameters = args if isinstance(args, dict) else {}
        with contextlib.closing(self._connect()) as conn:
            row = self._require_device(conn, device_id)
        policy = self._device_policy(row)
        allowed = policy["allowed_packages"]
        if tool == "phone_open_app":
            pkg = parameters.get("packageName") or parameters.get("package_name") or parameters.get("package") or ""
            if not isinstance(pkg, str) or not pkg.strip():
                raise ValidationError("packageName is required", "INVALID_ARGUMENT")
            if not allowed:
                raise PolicyError(
                    "No packages are allowlisted for this device (fail-closed). Set PUT /devices/{id}/policy first.",
                    "NO_ALLOWLIST",
                )
            if pkg.strip() not in allowed:
                raise PolicyError(
                    f"Package {pkg.strip()} is not in this device's allowlist",
                    "PACKAGE_NOT_ALLOWED",
                )
        elif tool not in POLICY_EXEMPT_TOOLS:
            if not allowed:
                raise PolicyError(
                    "No packages are allowlisted for this device (fail-closed). Set PUT /devices/{id}/policy first.",
                    "NO_ALLOWLIST",
                )
        return self._public_device(row)

    # -- Tickets / nonces ----------------------------------------------------

    def issue_ticket(self, action: str, target: str, ttl_seconds: Optional[int] = None) -> Ticket:
        ttl = self.ticket_ttl if ttl_seconds is None else int(ttl_seconds)
        return issue_ticket(self.ticket_secret, action, target, ttl_seconds=ttl)

    def _consume_ticket(
        self,
        conn: sqlite3.Connection,
        ticket: str,
        *,
        action: str,
        target: str,
        now: Optional[float] = None,
    ) -> dict[str, Any]:
        now_value = _now() if now is None else float(now)
        data = verify_ticket_signature(
            self.ticket_secret, ticket, action=action, target=target, now=now_value
        )
        try:
            conn.execute(
                "INSERT INTO used_nonces(nonce, ticket_id, expires_at, consumed_at) VALUES (?,?,?,?)",
                (data["nonce"], data["ticketId"], float(data["expiresAt"]), now_value),
            )
        except sqlite3.IntegrityError:
            raise TicketReplayedError("Approval ticket was already used", "TICKET_REPLAYED") from None
        conn.execute(
            "DELETE FROM used_nonces WHERE expires_at < ?", (now_value - 24 * 60 * 60,)
        )
        return data

    def verify_ticket(
        self,
        ticket: str,
        *,
        action: str,
        target: str,
        now: Optional[float] = None,
    ) -> dict[str, Any]:
        """Verify signature/target/expiry and consume the nonce (single-use replay cache)."""
        with self._tx() as conn:
            return self._consume_ticket(conn, ticket, action=action, target=target, now=now)

    # -- Commands / queue ----------------------------------------------------

    def _insert_request(
        self,
        conn: sqlite3.Connection,
        device_id: str,
        tool: str,
        args: dict[str, Any],
        *,
        approval_ticket: Optional[str] = None,
        request_id: Optional[str] = None,
        target: Optional[str] = None,
        actor: str = "agent",
    ) -> sqlite3.Row:
        payload = dict(args or {})
        if approval_ticket:
            payload["approvalTicket"] = approval_ticket
        rid = _validate_request_id(request_id) if request_id else ("req_" + secrets.token_hex(12))
        now = _now()
        expires_at = now + self.request_ttl
        conn.execute(
            "INSERT INTO requests(request_id, device_id, tool, action, payload_json, status, "
            "created_at, updated_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                rid,
                device_id,
                tool,
                tool,
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                "queued",
                now,
                now,
                expires_at,
            ),
        )
        self._audit(
            conn,
            "command_enqueued",
            device_id=device_id,
            actor=actor,
            action=tool,
            target=target,
            result="queued",
            detail={"request_id": rid, "tool": tool},
        )
        return conn.execute("SELECT * FROM requests WHERE request_id=?", (rid,)).fetchone()

    def enqueue_command(
        self,
        device_id: str,
        tool: str,
        args: Optional[dict[str, Any]] = None,
        *,
        approval_ticket: Optional[str] = None,
        request_id: Optional[str] = None,
        target: Optional[str] = None,
        policy_checked: bool = False,
    ) -> dict[str, Any]:
        device_id = _validate_device_id(device_id)
        if not isinstance(tool, str) or not tool.strip():
            raise ValidationError("tool is required", "INVALID_TOOL")
        parameters = dict(args or {})
        if not policy_checked:
            self.check_tool_policy(device_id, tool, parameters)
        with self._tx() as conn:
            row = self._insert_request(
                conn,
                device_id,
                tool.strip(),
                parameters,
                approval_ticket=approval_ticket,
                request_id=request_id,
                target=target,
            )
        return self._public_request(row)

    def _public_request(self, row: sqlite3.Row) -> dict[str, Any]:
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except Exception:
            payload = {}
        try:
            result = json.loads(row["result_json"]) if row["result_json"] else None
        except Exception:
            result = None
        return {
            "request_id": row["request_id"],
            "device_id": row["device_id"],
            "tool": row["tool"],
            "action": row["action"],
            "status": row["status"],
            "payload": payload,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "expires_at": row["expires_at"],
            "lease_id": row["lease_id"],
            "lease_until": row["lease_until"],
            "claimed_at": row["claimed_at"],
            "completed_at": row["completed_at"],
            "result": result,
            "error": row["error"],
        }

    def claim_pending(
        self,
        device_id: str,
        token: Optional[str],
        *,
        limit: int = MAX_CLAIM,
        lease_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        device_id = _validate_device_id(device_id)
        cap = max(1, min(int(limit or MAX_CLAIM), MAX_CLAIM))
        lease = int(lease_seconds if lease_seconds is not None else self.lease_seconds)
        lease = max(1, min(lease, 300))
        now = _now()
        with self._tx() as conn:
            self._require_device_token(conn, device_id, token)
            # Reclaim requests whose claim lease lapsed; expire old queued/claimed requests.
            conn.execute(
                "UPDATE requests SET status='queued', lease_id=NULL, lease_until=NULL, updated_at=? "
                "WHERE device_id=? AND status='claimed' AND lease_until IS NOT NULL AND lease_until < ?",
                (now, device_id, now),
            )
            conn.execute(
                "UPDATE requests SET status='expired', updated_at=? "
                "WHERE device_id=? AND status IN ('queued','claimed') AND expires_at IS NOT NULL AND expires_at <= ?",
                (now, device_id, now),
            )
            rows = conn.execute(
                "SELECT * FROM requests WHERE device_id=? AND status='queued' "
                "ORDER BY created_at ASC LIMIT ?",
                (device_id, cap),
            ).fetchall()
            claimed: list[dict[str, Any]] = []
            for row in rows:
                lease_id = secrets.token_hex(16)
                lease_until = now + lease
                conn.execute(
                    "UPDATE requests SET status='claimed', lease_id=?, lease_until=?, claimed_at=?, "
                    "updated_at=? WHERE request_id=?",
                    (lease_id, lease_until, now, now, row["request_id"]),
                )
                fresh = conn.execute(
                    "SELECT * FROM requests WHERE request_id=?", (row["request_id"],)
                ).fetchone()
                claimed.append(self._public_request(fresh))
            conn.execute(
                "UPDATE devices SET last_seen_at=?, updated_at=? WHERE device_id=?",
                (now, now, device_id),
            )
            self._audit(
                conn,
                "device_polled",
                device_id=device_id,
                actor="device",
                result="ok",
                detail={"claimed": len(claimed)},
            )
        return {"requests": claimed, "count": len(claimed), "lease_seconds": lease}

    def complete_request(
        self,
        device_id: str,
        token: Optional[str],
        request_id: str,
        result: Optional[dict[str, Any]],
        *,
        lease: Optional[str] = None,
    ) -> dict[str, Any]:
        device_id = _validate_device_id(device_id)
        request_id = _validate_request_id(request_id)
        if not isinstance(result, dict):
            raise ValidationError("result must be a JSON object", "INVALID_RESULT")
        now = _now()
        with self._tx() as conn:
            self._require_device_token(conn, device_id, token)
            row = conn.execute(
                "SELECT * FROM requests WHERE request_id=?", (request_id,)
            ).fetchone()
            if row is None:
                raise NotFoundError(f"Request {request_id!r} was not found", "REQUEST_NOT_FOUND")
            if row["device_id"] != device_id:
                raise NotFoundError(f"Request {request_id!r} was not found", "REQUEST_NOT_FOUND")
            if row["status"] in ("completed", "failed"):
                return self._public_request(row)
            if row["status"] == "expired":
                raise ConflictError("Request has expired", "REQUEST_EXPIRED")
            if row["status"] != "claimed":
                raise ConflictError("Request must be claimed before submitting a result", "REQUEST_NOT_CLAIMED")
            if lease is not None and row["lease_id"] and str(lease) != str(row["lease_id"]):
                raise ConflictError("Claim lease does not match", "LEASE_MISMATCH")
            ok = result.get("ok", True)
            if not isinstance(ok, bool):
                ok = bool(ok)
            status = "completed" if ok else "failed"
            error_text = result.get("error")
            error_text = str(error_text)[:200] if error_text is not None else None
            conn.execute(
                "UPDATE requests SET status=?, result_json=?, error=?, completed_at=?, updated_at=? "
                "WHERE request_id=?",
                (
                    status,
                    json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                    error_text,
                    now,
                    now,
                    request_id,
                ),
            )
            self._audit(
                conn,
                "command_result",
                device_id=device_id,
                actor="device",
                action=row["tool"],
                target=None,
                result=status,
                detail={
                    "request_id": request_id,
                    "ok": ok,
                    "error": error_text,
                },
            )
            updated = conn.execute(
                "SELECT * FROM requests WHERE request_id=?", (request_id,)
            ).fetchone()
        return self._public_request(updated)

    def get_request(self, request_id: str) -> dict[str, Any]:
        request_id = _validate_request_id(request_id)
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM requests WHERE request_id=?", (request_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError(f"Request {request_id!r} was not found", "REQUEST_NOT_FOUND")
        return self._public_request(row)

    def list_requests(self, device_id: Optional[str] = None, status: Optional[str] = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if device_id:
            clauses.append("device_id=?")
            params.append(_validate_device_id(device_id))
        if status:
            clauses.append("status=?")
            params.append(str(status))
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT * FROM requests{where} ORDER BY created_at DESC LIMIT 200", params
            ).fetchall()
        return [self._public_request(row) for row in rows]

    # -- Approvals -----------------------------------------------------------

    def _approval_args_preview(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool == "phone_type_text":
            return {"nodeId": str(args.get("nodeId") or "")[:64], "chars": len(str(args.get("text") or ""))}
        if tool == "phone_share":
            return {"chars": len(str(args.get("text") or "")), "title": str(args.get("title") or "")[:80]}
        if tool == "phone_open_url":
            return {"target": redact_target("url:" + str(args.get("url") or ""))}
        return {}

    def _public_approval(self, row: sqlite3.Row) -> dict[str, Any]:
        try:
            args = json.loads(row["args_json"] or "{}")
        except Exception:
            args = {}
        if not isinstance(args, dict):
            args = {}
        return {
            "approval_id": row["approval_id"],
            "device_id": row["device_id"],
            "tool": row["tool"],
            "action": row["action"],
            "target": redact_target(row["target"]),
            "args_preview": self._approval_args_preview(row["tool"], args),
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "expires_at": row["expires_at"],
            "decided_at": row["decided_at"],
            "decided_by": row["decided_by"],
            "request_id": row["request_id"],
            "note": row["note"],
            "instruction": row["steer_instruction"] if "steer_instruction" in set(row.keys()) else None,
        }

    def create_approval(
        self,
        device_id: str,
        tool: str,
        action: str,
        target: str,
        args: Optional[dict[str, Any]] = None,
        *,
        note: Optional[str] = None,
    ) -> dict[str, Any]:
        device_id = _validate_device_id(device_id)
        canon = canonical_action(action)
        if canon not in DESTRUCTIVE_ACTIONS:
            raise ValidationError(f"Action {action!r} is not approval-gated", "UNSUPPORTED_ACTION")
        if not isinstance(target, str) or not target.strip():
            raise ValidationError("Approval target is required", "INVALID_TARGET")
        stored_args = {
            key: value
            for key, value in dict(args or {}).items()
            if key not in ("approvalTicket", "approval_ticket")
        }
        approval_id = "apr_" + secrets.token_hex(10)
        now = _now()
        expires_at = now + self.approval_ttl
        with self._tx() as conn:
            self._require_device(conn, device_id)
            conn.execute(
                "INSERT INTO approvals(approval_id, device_id, tool, action, target, args_json, "
                "status, created_at, updated_at, expires_at, note) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    approval_id,
                    device_id,
                    tool,
                    canon,
                    target,
                    json.dumps(stored_args, ensure_ascii=False, separators=(",", ":")),
                    "pending",
                    now,
                    now,
                    expires_at,
                    (str(note)[:200] if note else None),
                ),
            )
            self._audit(
                conn,
                "approval_requested",
                device_id=device_id,
                actor="agent",
                action=tool,
                target=target,
                result="pending",
                detail={"approval_id": approval_id, "tool": tool},
            )
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
        return self._public_approval(row)

    def get_approval(self, approval_id: str) -> dict[str, Any]:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError(f"Approval {approval_id!r} was not found", "APPROVAL_NOT_FOUND")
        return self._public_approval(row)

    def list_approvals(self, status: Optional[str] = None, limit: int = 100) -> dict[str, Any]:
        cap = max(1, min(int(limit or 100), 200))
        with contextlib.closing(self._connect()) as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM approvals WHERE status=? ORDER BY created_at DESC LIMIT ?",
                    (status, cap),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM approvals ORDER BY created_at DESC LIMIT ?", (cap,)
                ).fetchall()
        approvals = [self._public_approval(row) for row in rows]
        return {"approvals": approvals, "count": len(approvals)}

    def decide_approval(
        self,
        approval_id: str,
        *,
        approve: bool,
        actor: str = "dashboard",
        note: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        now = _now()
        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
            if row is None:
                raise NotFoundError(f"Approval {approval_id!r} was not found", "APPROVAL_NOT_FOUND")
            if row["status"] != "pending":
                raise ConflictError(
                    f"Approval is already {row['status']}", "APPROVAL_ALREADY_DECIDED"
                )
            if row["expires_at"] is not None and float(row["expires_at"]) <= now:
                conn.execute(
                    "UPDATE approvals SET status='expired', updated_at=? WHERE approval_id=?",
                    (now, approval_id),
                )
                self._audit(
                    conn,
                    "approval_expired",
                    device_id=row["device_id"],
                    actor=actor,
                    action=row["tool"],
                    target=row["target"],
                    result="expired",
                    detail={"approval_id": approval_id},
                )
                # Commit the expiry state before raising (the transaction context would roll back).
                conn.commit()
                raise ConflictError("Approval request has expired", "APPROVAL_EXPIRED")
            if not approve:
                conn.execute(
                    "UPDATE approvals SET status='denied', updated_at=?, decided_at=?, decided_by=?, "
                    "note=COALESCE(?, note) WHERE approval_id=?",
                    (now, now, str(actor)[:60], (str(note)[:200] if note else None), approval_id),
                )
                self._audit(
                    conn,
                    "approval_denied",
                    device_id=row["device_id"],
                    actor=actor,
                    action=row["tool"],
                    target=row["target"],
                    result="denied",
                    detail={"approval_id": approval_id},
                )
                updated = conn.execute(
                    "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
                ).fetchone()
                return {"approval": self._public_approval(updated), "request": None, "ticket": None}

            device_row = self._require_device(conn, row["device_id"])
            try:
                args = json.loads(row["args_json"] or "{}")
            except Exception:
                args = {}
            if not isinstance(args, dict):
                args = {}
            tool = row["tool"]
            action = canonical_action(row["action"])
            policy = self._device_policy(device_row)
            allowed = policy["allowed_packages"]
            if tool == "phone_open_app":
                pkg = args.get("packageName") or ""
                if not allowed or pkg not in allowed:
                    raise PolicyError(
                        f"Package {pkg} is not in this device's allowlist", "PACKAGE_NOT_ALLOWED"
                    )
            elif tool not in POLICY_EXEMPT_TOOLS and not allowed:
                raise PolicyError(
                    "No packages are allowlisted for this device (fail-closed).", "NO_ALLOWLIST"
                )
            ttl = self.ticket_ttl if ttl_seconds is None else int(ttl_seconds)
            ticket = issue_ticket(self.ticket_secret, action, row["target"], ttl_seconds=ttl)
            # Server-side single-use replay cache: consume the nonce as the ticket is dispatched.
            self._consume_ticket(
                conn, ticket.ticket, action=action, target=row["target"], now=now
            )
            request_row = self._insert_request(
                conn,
                row["device_id"],
                tool,
                args,
                approval_ticket=ticket.ticket,
                target=row["target"],
                actor=actor,
            )
            conn.execute(
                "UPDATE approvals SET status='approved', updated_at=?, decided_at=?, decided_by=?, "
                "request_id=?, note=COALESCE(?, note) WHERE approval_id=?",
                (now, now, str(actor)[:60], request_row["request_id"], (str(note)[:200] if note else None), approval_id),
            )
            self._audit(
                conn,
                "approval_approved",
                device_id=row["device_id"],
                actor=actor,
                action=tool,
                target=row["target"],
                result="approved",
                detail={
                    "approval_id": approval_id,
                    "request_id": request_row["request_id"],
                    "ticket_id": ticket.ticket_id,
                    "expires_at": ticket.expires_at,
                },
            )
            updated = conn.execute(
                "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
        return {
            "approval": self._public_approval(updated),
            "request": self._public_request(request_row),
            "ticket_expires_at": ticket.expires_at,
            "ticket_id": ticket.ticket_id,
        }

    def steer_approval(
        self,
        approval_id: str,
        instruction: Any,
        actor: str = "dashboard",
    ) -> dict[str, Any]:
        if not isinstance(instruction, str) or not instruction.strip():
            raise ValidationError("instruction is required", "INVALID_INSTRUCTION")
        text = instruction.strip()
        if len(text) > 4000:
            raise ValidationError("instruction must be 4000 characters or fewer", "INVALID_INSTRUCTION")
        if not isinstance(approval_id, str) or not approval_id.strip():
            raise NotFoundError("Approval was not found", "APPROVAL_NOT_FOUND")
        now = _now()
        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
            if row is None:
                raise NotFoundError(f"Approval {approval_id!r} was not found", "APPROVAL_NOT_FOUND")
            if row["status"] != "pending":
                raise ConflictError(
                    f"Approval is already {row['status']}", "APPROVAL_ALREADY_DECIDED"
                )
            if row["expires_at"] is not None and float(row["expires_at"]) <= now:
                conn.execute(
                    "UPDATE approvals SET status='expired', updated_at=? WHERE approval_id=?",
                    (now, approval_id),
                )
                self._audit(
                    conn,
                    "approval_expired",
                    device_id=row["device_id"],
                    actor=actor,
                    action=row["tool"],
                    target=row["target"],
                    result="expired",
                    detail={"approval_id": approval_id},
                )
                conn.commit()
                raise ConflictError("Approval request has expired", "APPROVAL_EXPIRED")
            conn.execute(
                "UPDATE approvals SET status='steered', updated_at=?, decided_at=?, decided_by=?, "
                "steer_instruction=? WHERE approval_id=?",
                (now, now, str(actor)[:60], text, approval_id),
            )
            self._audit(
                conn,
                "approval_steered",
                device_id=row["device_id"],
                actor=actor,
                action=row["tool"],
                target=row["target"],
                result="steered",
                detail={"approval_id": approval_id, "instruction": text},
            )
            updated = conn.execute(
                "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
        return {
            "ok": True,
            "status": "steered",
            "approval": self._public_approval(updated),
            "approval_id": approval_id,
            "instruction": text,
        }
