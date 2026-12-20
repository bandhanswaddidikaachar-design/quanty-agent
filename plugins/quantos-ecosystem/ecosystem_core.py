"""Core helpers for the quantos-ecosystem plugin.

Configuration, HTTP transport, durable HMAC-signed approval tickets, provider actions and
live connection probing. Standard library only; never logs or returns secret values.
"""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

PLUGIN_NAME = "quantos-ecosystem"
USER_AGENT = "Quanty-Agent/quantos-ecosystem (+https://quanty.quantrinity.in)"
DEFAULT_TIMEOUT = 8.0
MAX_RESPONSE_BYTES = 2_000_000
DEFAULT_APPROVAL_TTL_SECONDS = 900

DEFAULT_QUANTGIT_URL = "https://git.quantrinity.in"
DEFAULT_QUANTZING_URL = "https://quantzing.quantrinity.in"
DEFAULT_QUANTZING_ACTOR = "quantrinity.quantzing.com"
DEFAULT_QUANTMAIL_API = "https://api.quantmail.in"
DEFAULT_QUANTMAIL_WEB = "https://quantmail.in"
DEFAULT_QUANTCOOKS_URL = "https://cooks.quantrinity.in"
DEFAULT_QUANTY_URL = "https://quanty.quantrinity.in"
DEFAULT_AI_ENGINE_URL = "http://127.0.0.1:9130"
ENGINE_TENANT_ID = "quanty"
ENGINE_SESSION_TTL_SECONDS = 12 * 60 * 60
ENGINE_TIMEOUT = 30.0
ENGINE_SSE_TIMEOUT = 300.0
QUANTID_ISSUER = "https://id.quantmail.in/oidc"

_SECRET_ENV_MARKERS = ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "APIKEY", "SIGNING_KEY")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _env_files() -> List[Path]:
    files = [Path("/etc/quanty/quantos-ecosystem.env"), Path("/etc/quanty/quant-ai-engine.env")]
    hermes_home = os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")
    files.append(Path(hermes_home) / "secrets" / "quantos-ecosystem.env")
    return files


def get_config(name: str, default: str = "") -> str:
    val = os.environ.get(name)
    if val and val.strip():
        return val.strip()
    for path in _env_files():
        try:
            with open(path, "r", encoding="utf-8") as handle:
                for raw in handle:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    if key.strip() == name:
                        cleaned = value.strip().strip('"').strip("'")
                        if cleaned:
                            return cleaned
        except OSError:
            continue
    return default


def _secret_values(extra: Optional[List[str]] = None) -> List[str]:
    values: List[str] = []
    for key, value in os.environ.items():
        upper = key.upper()
        if any(marker in upper for marker in _SECRET_ENV_MARKERS) and value and len(value) >= 6:
            values.append(value.strip())
    for path in _env_files():
        try:
            with open(path, "r", encoding="utf-8") as handle:
                for raw in handle:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    upper = key.strip().upper()
                    cleaned = value.strip().strip('"').strip("'")
                    if any(marker in upper for marker in _SECRET_ENV_MARKERS) and len(cleaned) >= 6:
                        values.append(cleaned)
        except OSError:
            continue
    for item in extra or []:
        if isinstance(item, str) and len(item.strip()) >= 6:
            values.append(item.strip())
    return list(dict.fromkeys(values))


def redact_text(text: Any, extra_secrets: Optional[List[str]] = None) -> str:
    out = "" if text is None else str(text)
    for secret in _secret_values(extra_secrets):
        if secret and secret in out:
            out = out.replace(secret, "[REDACTED]")
    out = re.sub(r"(?i)\b(bearer|token)\s+[A-Za-z0-9._\-+/=]{8,}", r"\1 [REDACTED]", out)
    out = re.sub(
        r"(?i)(sk-[A-Za-z0-9_\-]{8,}|qk_live_[A-Za-z0-9_\-]{8,}|ghp_[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})",
        "[REDACTED]",
        out,
    )
    return out


def redact_obj(value: Any, extra_secrets: Optional[List[str]] = None) -> Any:
    if isinstance(value, str):
        return redact_text(value, extra_secrets)
    if isinstance(value, list):
        return [redact_obj(item, extra_secrets) for item in value]
    if isinstance(value, dict):
        return {str(k): redact_obj(v, extra_secrets) for k, v in value.items()}
    return value


def safe_url(url: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname or ""
        if parsed.port:
            host = f"{host}:{parsed.port}"
        return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, "", ""))
    except Exception:
        return "(invalid-url)"


def api_message(res: Dict[str, Any]) -> str:
    data = res.get("data")
    if isinstance(data, dict):
        for key in ("message", "error", "detail"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return redact_text(value[:300])
            if isinstance(value, dict):
                nested = value.get("message") or value.get("code")
                if isinstance(nested, str) and nested:
                    return redact_text(nested[:300])
    text = (res.get("text") or "").strip()
    return redact_text(text[:300]) if text else "no error body"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _transport(request: urllib.request.Request, timeout: float) -> Tuple[int, Dict[str, str], bytes]:
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read(MAX_RESPONSE_BYTES)
            headers = {str(k): str(v) for k, v in response.headers.items()}
            return int(getattr(response, "status", 200)), headers, body
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(MAX_RESPONSE_BYTES)
        except Exception:
            body = b""
        headers = {str(k): str(v) for k, v in exc.headers.items()} if exc.headers else {}
        return int(exc.code), headers, body


def http_json(
    method: str,
    url: str,
    headers: Optional[Dict[str, str]] = None,
    json_body: Optional[Dict[str, Any]] = None,
    timeout: float = DEFAULT_TIMEOUT,
    accept: str = "application/json",
) -> Dict[str, Any]:
    request_headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if headers:
        request_headers.update(headers)
    data: Optional[bytes] = None
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=request_headers, method=method.upper())
    started = time.monotonic()
    try:
        status, response_headers, raw = _transport(req, timeout)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return {
            "status": None,
            "data": None,
            "text": "",
            "headers": {},
            "latency_ms": round((time.monotonic() - started) * 1000),
            "error": redact_text(f"{type(exc).__name__}: {reason}"),
        }
    latency_ms = round((time.monotonic() - started) * 1000)
    text = raw.decode("utf-8", "replace")
    parsed: Any = None
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    return {
        "status": status,
        "data": parsed,
        "text": text,
        "headers": response_headers,
        "latency_ms": latency_ms,
        "error": None,
    }


def dashboard_caller(request: Any) -> Optional[Dict[str, Any]]:
    """Verified dashboard identity only. Never reads spoofable x-quant-* headers."""
    state = getattr(request, "state", None)
    if state is None:
        return None
    session = getattr(state, "session", None)
    if session is not None:
        user_id = getattr(session, "user_id", "") or ""
        email = getattr(session, "email", "") or ""
        provider = getattr(session, "provider", "") or ""
        access_token = getattr(session, "access_token", "") or ""
        if user_id or email or access_token:
            return {
                "verified": True,
                "user_id": str(user_id),
                "email": str(email),
                "provider": str(provider),
                "access_token": str(access_token),
                "source": "session",
            }
    if getattr(state, "token_authenticated", False):
        principal = getattr(state, "token_principal", None)
        principal_id = getattr(principal, "principal", "") if principal is not None else ""
        provider = getattr(principal, "provider", "") if principal is not None else ""
        return {
            "verified": True,
            "user_id": str(principal_id or "service"),
            "email": "",
            "provider": str(provider or "token"),
            "access_token": "",
            "source": "token",
        }
    if getattr(state, "hosted_http_authenticated", False):
        return {
            "verified": True,
            "user_id": "dashboard",
            "email": "",
            "provider": "dashboard",
            "access_token": "",
            "source": "hosted",
        }
    return None


def tool_actor(kwargs: Optional[Dict[str, Any]] = None) -> str:
    kwargs = kwargs or {}
    session = kwargs.get("verified_session")
    if session is not None and not isinstance(session, dict):
        uid = getattr(session, "user_id", "")
        if uid:
            return str(uid)
    return get_config("QUANTOS_TOOL_ACTOR", "quanty-agent")


def data_dir() -> Path:
    override = get_config("QUANTOS_ECOSYSTEM_DATA_DIR")
    if override:
        path = Path(override)
    else:
        hermes_home = os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")
        path = Path(hermes_home) / "plugin-data" / PLUGIN_NAME
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def approval_ttl_seconds() -> int:
    raw = get_config("QUANTOS_APPROVAL_TTL_SECONDS", "")
    try:
        value = int(raw) if raw else DEFAULT_APPROVAL_TTL_SECONDS
    except (TypeError, ValueError):
        value = DEFAULT_APPROVAL_TTL_SECONDS
    return max(30, min(value, 86400))


def _load_signing_key(directory: Path, cache: Dict[str, bytes]) -> bytes:
    key = str(directory)
    if key in cache:
        return cache[key]
    env_key = get_config("QUANTOS_APPROVAL_SIGNING_KEY")
    if env_key:
        digest = hashlib.sha256(("quantos-ecosystem:" + env_key).encode("utf-8")).digest()
        cache[key] = digest
        return digest
    key_path = directory / "signing.key"
    if key_path.exists():
        raw = key_path.read_bytes()
        if len(raw) >= 32:
            cache[key] = raw
            return raw
    fresh = secrets.token_bytes(32)
    try:
        fd = os.open(str(key_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(fresh)
        raw = fresh
    except FileExistsError:
        raw = key_path.read_bytes()
    cache[key] = raw
    return raw


class ApprovalStore:
    def __init__(self, directory: Optional[Path] = None, ttl_seconds: Optional[int] = None):
        self.directory = Path(directory) if directory else data_dir()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.db_path = self.directory / "state.sqlite"
        self._key_cache: Dict[str, bytes] = {}
        self.ttl_seconds = ttl_seconds if ttl_seconds is not None else approval_ttl_seconds()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    signature TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    action TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    risk TEXT NOT NULL DEFAULT 'medium',
                    payload TEXT NOT NULL,
                    evidence TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    created_ts REAL NOT NULL,
                    expires_at TEXT NOT NULL,
                    expires_ts REAL NOT NULL,
                    decided_at TEXT,
                    decided_by TEXT,
                    result TEXT,
                    run_id TEXT,
                    pr_url TEXT,
                    steer_instruction TEXT,
                    steered_at TEXT,
                    steered_by TEXT
                )
                """
            )
            existing_columns = {str(info[1]) for info in conn.execute("PRAGMA table_info(approvals)").fetchall()}
            for column, ddl in (
                ("steer_instruction", "TEXT"),
                ("steered_at", "TEXT"),
                ("steered_by", "TEXT"),
            ):
                if column not in existing_columns:
                    conn.execute(f"ALTER TABLE approvals ADD COLUMN {column} {ddl}")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    event TEXT NOT NULL,
                    approval_id TEXT,
                    actor TEXT,
                    detail TEXT
                )
                """
            )
        finally:
            conn.close()
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    def _signature(self, approval_id: str, kind: str, action: str) -> str:
        key = _load_signing_key(self.directory, self._key_cache)
        message = f"{PLUGIN_NAME}:v1:{approval_id}:{kind}:{action}".encode("utf-8")
        return hmac.new(key, message, hashlib.sha256).hexdigest()

    @staticmethod
    def _parse_public_id(public_id: Any) -> Tuple[str, str]:
        raw = str(public_id or "").strip()
        if "." not in raw:
            return "", ""
        rid, _, sig = raw.rpartition(".")
        if not rid.startswith("apr_") or len(sig) != 64:
            return "", ""
        return rid, sig

    @staticmethod
    def _security() -> str:
        mode = os.environ.get("QUANTOS_APPROVAL_MODE", "enforce")
        return mode

    def _audit(self, conn: sqlite3.Connection, event: str, approval_id: str, actor: str, detail: Any) -> None:
        try:
            text = json.dumps(redact_obj(detail), ensure_ascii=False)[:2000] if not isinstance(detail, str) else redact_text(detail)[:2000]
        except Exception:
            text = "{}"
        conn.execute(
            "INSERT INTO audit (ts, event, approval_id, actor, detail) VALUES (?, ?, ?, ?, ?)",
            (now_iso(), event, approval_id, redact_text(actor)[:200], text),
        )

    def _public_row(self, row: sqlite3.Row, now: Optional[float] = None) -> Dict[str, Any]:
        current = now if now is not None else time.time()
        status = row["status"]
        if status == "pending" and row["expires_ts"] <= current:
            status = "expired"
        try:
            evidence = json.loads(row["evidence"]) if row["evidence"] else {}
        except ValueError:
            evidence = {}
        try:
            result = json.loads(row["result"]) if row["result"] else None
        except ValueError:
            result = None
        keys = set(row.keys())
        return {
            "id": f"{row['id']}.{row['signature']}",
            "kind": row["kind"],
            "action": row["action"],
            "title": row["title"],
            "summary": row["summary"],
            "risk": row["risk"],
            "status": status,
            "evidence": evidence,
            "run_id": row["run_id"],
            "pr_url": row["pr_url"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "decided_at": row["decided_at"],
            "decided_by": row["decided_by"],
            "result": result,
            "instruction": row["steer_instruction"] if "steer_instruction" in keys else None,
            "steered_at": row["steered_at"] if "steered_at" in keys else None,
            "steered_by": row["steered_by"] if "steered_by" in keys else None,
        }

    def create(
        self,
        *,
        kind: str,
        action: str,
        title: str,
        summary: str,
        risk: str,
        payload: Dict[str, Any],
        evidence: Optional[Dict[str, Any]] = None,
        run_id: Optional[str] = None,
        pr_url: Optional[str] = None,
        actor: str = "",
        ttl_seconds: Optional[int] = None,
        approval_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        rid = approval_id or ("apr_" + secrets.token_urlsafe(18))
        if not rid.startswith("apr_"):
            raise ValueError("approval id must start with apr_")
        signature = self._signature(rid, kind, action)
        public_id = f"{rid}.{signature}"
        now = time.time()
        ttl = ttl_seconds if ttl_seconds is not None else self.ttl_seconds
        expires_ts = now + ttl
        created_at = now_iso()
        expires_at = datetime.fromtimestamp(expires_ts, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO approvals (
                    id, signature, kind, action, title, summary, risk, payload, evidence,
                    status, created_at, created_ts, expires_at, expires_ts, run_id, pr_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    signature,
                    kind,
                    action,
                    redact_text(title)[:300],
                    redact_text(summary)[:1000],
                    risk,
                    json.dumps(redact_obj(payload), ensure_ascii=False),
                    json.dumps(redact_obj(evidence or {}), ensure_ascii=False),
                    created_at,
                    now,
                    expires_at,
                    expires_ts,
                    run_id,
                    pr_url,
                ),
            )
            self._audit(conn, "approval_created", public_id, actor, {"kind": kind, "action": action, "title": title})
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        row = self.get(public_id)
        if row is None:
            raise RuntimeError("failed to read back created approval")
        return row

    def get(self, public_id: str) -> Optional[Dict[str, Any]]:
        rid, sig = self._parse_public_id(public_id)
        if not rid:
            return None
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (rid,)).fetchone()
        finally:
            conn.close()
        if row is None or not hmac.compare_digest(str(row["signature"]), sig):
            return None
        return self._public_row(row)

    def list(self, *, include_all: bool = False, kind: Optional[str] = None, status: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM approvals ORDER BY created_ts DESC").fetchall()
        finally:
            conn.close()
        now = time.time()
        out: List[Dict[str, Any]] = []
        for row in rows:
            item = self._public_row(row, now)
            if kind and item["kind"] != kind:
                continue
            if status and item["status"] != status:
                continue
            if not include_all and not status and item["status"] != "pending":
                continue
            out.append(item)
        return out

    def audit_log(self, limit: int = 50) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

    def reject(self, public_id: str, actor: str = "") -> Dict[str, Any]:
        rid, sig = self._parse_public_id(public_id)
        if not rid:
            return {"ok": False, "status": "not_found", "http_status": 404, "error": "approval not found"}
        now = time.time()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (rid,)).fetchone()
            if row is None or not hmac.compare_digest(str(row["signature"]), sig):
                conn.execute("ROLLBACK")
                return {"ok": False, "status": "not_found", "http_status": 404, "error": "approval not found"}
            if row["status"] != "pending":
                conn.execute("ROLLBACK")
                return {"ok": False, "status": "conflict", "http_status": 409, "error": f"approval already {row['status']}"}
            if row["expires_ts"] <= now:
                conn.execute("UPDATE approvals SET status = 'expired', decided_at = ?, decided_by = ? WHERE id = ?", (now_iso(), actor, rid))
                self._audit(conn, "approval_expired", public_id, actor, {"kind": row["kind"]})
                conn.execute("COMMIT")
                return {"ok": False, "status": "expired", "http_status": 410, "error": "approval expired"}
            conn.execute("UPDATE approvals SET status = 'rejected', decided_at = ?, decided_by = ? WHERE id = ?", (now_iso(), actor, rid))
            self._audit(conn, "approval_rejected", public_id, actor, {"kind": row["kind"], "action": row["action"]})
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()
        row_out = self.get(public_id) or {}
        return {"ok": True, "status": "rejected", "approval": row_out}

    def steer(self, public_id: str, instruction: Any = "", actor: str = "") -> Dict[str, Any]:
        text = instruction.strip() if isinstance(instruction, str) else ""
        if not text:
            return {"ok": False, "status": "invalid", "http_status": 400, "error": "instruction is required"}
        if len(text) > 4000:
            return {"ok": False, "status": "invalid", "http_status": 400, "error": "instruction must be 4000 characters or fewer"}
        rid, sig = self._parse_public_id(public_id)
        if not rid:
            return {"ok": False, "status": "not_found", "http_status": 404, "error": "approval not found"}
        now = time.time()
        now_text = now_iso()
        safe_actor = redact_text(actor)[:200]
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (rid,)).fetchone()
            if row is None or not hmac.compare_digest(str(row["signature"]), sig):
                conn.execute("ROLLBACK")
                return {"ok": False, "status": "not_found", "http_status": 404, "error": "approval not found"}
            if row["status"] != "pending":
                conn.execute("ROLLBACK")
                return {"ok": False, "status": "conflict", "http_status": 409, "error": f"approval already {row['status']}"}
            if row["expires_ts"] <= now:
                conn.execute(
                    "UPDATE approvals SET status = 'expired', decided_at = ?, decided_by = ? WHERE id = ?",
                    (now_text, actor, rid),
                )
                self._audit(conn, "approval_expired", public_id, actor, {"kind": row["kind"]})
                conn.execute("COMMIT")
                return {"ok": False, "status": "expired", "http_status": 410, "error": "approval expired"}
            safe_instruction = redact_text(text)[:4000]
            steer_record = {
                "steered": True,
                "instruction": safe_instruction,
                "steered_at": now_text,
                "steered_by": safe_actor,
            }
            conn.execute(
                """
                UPDATE approvals
                SET status = 'steered', decided_at = ?, decided_by = ?, result = ?,
                    steer_instruction = ?, steered_at = ?, steered_by = ?
                WHERE id = ? AND status = 'pending'
                """,
                (now_text, actor, json.dumps(steer_record, ensure_ascii=False), safe_instruction, now_text, actor, rid),
            )
            self._audit(
                conn,
                "approval_steered",
                public_id,
                actor,
                {"kind": row["kind"], "action": row["action"], "instruction": safe_instruction, "steered_at": now_text},
            )
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()
        row_out = self.get(public_id) or {}
        return {
            "ok": True,
            "status": "steered",
            "http_status": 200,
            "approval_id": public_id,
            "approval": row_out,
            "instruction": row_out.get("instruction") or safe_instruction,
            "run_id": row_out.get("run_id"),
            "steered_at": now_text,
            "steered_by": safe_actor,
        }

    def approve_and_execute(
        self,
        public_id: str,
        actor: str = "",
        expected_action: Optional[str] = None,
        executor: Optional[Callable[[str, Dict[str, Any], str], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        rid, sig = self._parse_public_id(public_id)
        if not rid:
            return {"ok": False, "status": "not_found", "http_status": 404, "error": "approval not found"}
        now = time.time()
        conn = self._connect()
        claimed_row: Optional[sqlite3.Row] = None
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (rid,)).fetchone()
            if row is None or not hmac.compare_digest(str(row["signature"]), sig):
                conn.execute("ROLLBACK")
                return {"ok": False, "status": "not_found", "http_status": 404, "error": "approval not found"}
            if expected_action and row["action"] != expected_action:
                conn.execute("ROLLBACK")
                return {"ok": False, "status": "mismatch", "http_status": 409, "error": "approval is for a different action"}
            if row["status"] != "pending":
                conn.execute("ROLLBACK")
                return {"ok": False, "status": "conflict", "http_status": 409, "error": f"approval already {row['status']}"}
            if row["expires_ts"] <= now:
                conn.execute(
                    "UPDATE approvals SET status = 'expired', decided_at = ?, decided_by = ? WHERE id = ?",
                    (now_iso(), actor, rid),
                )
                self._audit(conn, "approval_expired", public_id, actor, {"kind": row["kind"]})
                conn.execute("COMMIT")
                return {"ok": False, "status": "expired", "http_status": 410, "error": "approval expired"}
            conn.execute(
                "UPDATE approvals SET status = 'executing', decided_by = ?, decided_at = ? WHERE id = ? AND status = 'pending'",
                (actor, now_iso(), rid),
            )
            self._audit(conn, "approval_approved", public_id, actor, {"kind": row["kind"], "action": row["action"]})
            conn.execute("COMMIT")
            claimed_row = row
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()
        if claimed_row is None:
            return {"ok": False, "status": "conflict", "http_status": 409, "error": "approval could not be claimed"}
        action = str(claimed_row["action"])
        try:
            payload = json.loads(claimed_row["payload"] or "{}")
        except ValueError:
            payload = {}
        try:
            if executor is not None:
                result = executor(action, payload, actor)
            else:
                result = execute_action(action, payload)
            if not isinstance(result, dict):
                result = {"ok": bool(result), "result": result}
        except Exception as exc:
            result = {"ok": False, "status": "failed", "error": redact_text(f"{type(exc).__name__}: {exc}")}
        ok = bool(result.get("ok"))
        final_status = "approved" if ok else "failed"
        safe_result = redact_obj(result)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE approvals SET status = ?, result = ?, decided_at = ?, decided_by = ? WHERE id = ?",
                (final_status, json.dumps(safe_result, ensure_ascii=False), now_iso(), actor, rid),
            )
            self._audit(
                conn,
                "approval_executed" if ok else "approval_failed",
                public_id,
                actor,
                {"kind": claimed_row["kind"], "action": action, "ok": ok, "result_status": result.get("status")},
            )
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()
        return {
            "ok": ok,
            "status": final_status,
            "approval_id": public_id,
            "kind": claimed_row["kind"],
            "action": action,
            "result": safe_result,
        }


_STORE_CACHE: Dict[str, ApprovalStore] = {}


def get_store() -> ApprovalStore:
    directory = data_dir()
    key = str(directory)
    store = _STORE_CACHE.get(key)
    if store is None:
        store = ApprovalStore(directory=directory)
        _STORE_CACHE[key] = store
    return store


def reset_store_cache() -> None:
    _STORE_CACHE.clear()


def quantmail_base() -> str:
    return (get_config("QUANTOS_QUANTMAIL_API_BASE") or get_config("QUANTMAIL_API_BASE") or DEFAULT_QUANTMAIL_API).rstrip("/")


def quantmail_token() -> str:
    return get_config("QUANTMAIL_SESSION_TOKEN") or get_config("QUANTMAIL_API_TOKEN") or get_config("QUANTMAIL_TOKEN")


def quantgit_base() -> str:
    return (get_config("QUANTOS_QUANTGIT_URL") or DEFAULT_QUANTGIT_URL).rstrip("/")


def quantgit_token() -> str:
    return get_config("QUANTGIT_TOKEN") or get_config("QUANTOS_GITEA_TOKEN")


def quantzing_base() -> str:
    return (get_config("QUANTOS_QUANTZING_URL") or DEFAULT_QUANTZING_URL).rstrip("/")


def quantzing_token() -> str:
    return get_config("QUANTZING_ACCESS_TOKEN") or get_config("QUANTZING_TOKEN") or get_config("QUANTZING_SESSION_TOKEN")


def quantcooks_base() -> str:
    return (get_config("QUANTOS_QUANTCOOKS_URL") or get_config("QUANTCOOKS_API_URL") or DEFAULT_QUANTCOOKS_URL).rstrip("/")


def quantcooks_token() -> str:
    return get_config("QUANTCOOKS_TOKEN") or get_config("QUANTMAIL_SESSION_TOKEN")


def not_connected(service: str, message: str, **extra: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"ok": False, "status": "not_connected", "service": service, "error": message}
    payload.update(extra)
    return payload


def action_connection_error(action: str) -> Optional[Dict[str, Any]]:
    if action in ("quantmail_send_email", "quantmail_create_draft"):
        if not quantmail_token():
            return not_connected(
                "QuantMail",
                "QuantMail session token not configured (QUANTMAIL_SESSION_TOKEN). Sign in with QuantID or provision a session token.",
            )
    elif action == "quantgit_create_issue":
        if not quantgit_token():
            return not_connected(
                "QuantGit",
                "QuantGit token not configured (QUANTGIT_TOKEN) with write:issue scope.",
            )
    elif action == "quantzing_create_draft":
        if not quantzing_token():
            return not_connected(
                "QuantZing",
                "QuantZing access token not configured (QUANTZING_ACCESS_TOKEN).",
            )
    return None


def _provider_result(
    res: Dict[str, Any],
    service: str,
    success_codes: Tuple[int, ...] = (200, 201, 202),
    id_keys: Tuple[str, ...] = ("id",),
) -> Dict[str, Any]:
    status = res.get("status")
    if status is None:
        return {"ok": False, "status": "upstream_unavailable", "service": service, "error": redact_text(res.get("error") or "upstream unavailable")}
    if status in success_codes:
        data = res.get("data")
        extracted: Dict[str, Any] = {}
        if isinstance(data, dict):
            for key in id_keys:
                if data.get(key) not in (None, ""):
                    extracted[key] = redact_obj(data.get(key))
            for container in ("message", "draft", "issue", "record", "result"):
                inner = data.get(container)
                if isinstance(inner, dict):
                    for key in id_keys + ("number", "html_url", "url", "uri", "cid", "threadId", "thread_id"):
                        if inner.get(key) not in (None, ""):
                            extracted[key] = redact_obj(inner.get(key))
        return {
            "ok": True,
            "status": "executed",
            "service": service,
            "http_status": status,
            "data": redact_obj(extracted),
        }
    return {
        "ok": False,
        "status": "upstream_error",
        "service": service,
        "http_status": status,
        "error": api_message(res),
    }


def _split_recipients(value: Any) -> List[str]:
    if isinstance(value, list):
        items = [str(item).strip() for item in value]
    else:
        items = [part.strip() for part in re.split(r"[,;]", str(value or ""))]
    return [item for item in items if item]


def _valid_email(value: str) -> bool:
    return bool(re.fullmatch(r"[^\s@<>\"']+@[^\s@<>\"']+\.[^\s@<>\"']+", value))


def execute_action(action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    connection_error = action_connection_error(action)
    if connection_error:
        return connection_error
    if action == "quantmail_send_email":
        token = quantmail_token()
        body = {
            "to": payload.get("to"),
            "subject": payload.get("subject", ""),
            "body": payload.get("body", ""),
        }
        for optional in ("cc", "bcc", "html", "replyTo", "reply_to"):
            if payload.get(optional) not in (None, "", []):
                body[optional] = payload[optional]
        res = http_json(
            "POST",
            f"{quantmail_base()}/v1/send",
            headers={"Authorization": f"Bearer {token}"},
            json_body=body,
            timeout=15.0,
        )
        return _provider_result(res, "QuantMail", id_keys=("id", "messageId", "message_id"))
    if action == "quantmail_create_draft":
        token = quantmail_token()
        body = {
            "to": payload.get("to"),
            "subject": payload.get("subject", ""),
            "body": payload.get("body", ""),
        }
        for optional in ("cc", "bcc", "html", "replyTo", "reply_to"):
            if payload.get(optional) not in (None, "", []):
                body[optional] = payload[optional]
        res = http_json(
            "POST",
            f"{quantmail_base()}/v1/drafts",
            headers={"Authorization": f"Bearer {token}"},
            json_body=body,
            timeout=15.0,
        )
        return _provider_result(res, "QuantMail", id_keys=("id", "draftId", "draft_id"))
    if action == "quantgit_create_issue":
        token = quantgit_token()
        owner = str(payload.get("owner") or "")
        repo = str(payload.get("repo") or "")
        body: Dict[str, Any] = {"title": payload.get("title", ""), "body": payload.get("body", "")}
        if payload.get("labels"):
            body["labels"] = payload.get("labels")
        res = http_json(
            "POST",
            f"{quantgit_base()}/api/v1/repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(repo, safe='')}/issues",
            headers={"Authorization": f"token {token}"},
            json_body=body,
            timeout=15.0,
        )
        return _provider_result(res, "QuantGit", success_codes=(200, 201), id_keys=("id", "number", "html_url"))
    if action == "quantzing_create_draft":
        token = quantzing_token()
        record: Dict[str, Any] = {
            "$type": "app.bsky.feed.post",
            "text": payload.get("text", ""),
            "createdAt": now_iso(),
        }
        if payload.get("reply_to"):
            record["reply"] = {"root": {"uri": payload["reply_to"]}, "parent": {"uri": payload["reply_to"]}}
        repo_value = (
            payload.get("repo")
            or get_config("QUANTZING_DID")
            or get_config("QUANTOS_QUANTZING_ACTOR")
            or DEFAULT_QUANTZING_ACTOR
        )
        body = {"repo": repo_value, "collection": "app.bsky.feed.post", "record": record}
        res = http_json(
            "POST",
            f"{quantzing_base()}/xrpc/com.atproto.repo.createRecord",
            headers={"Authorization": f"Bearer {token}"},
            json_body=body,
            timeout=15.0,
        )
        return _provider_result(res, "QuantZing", success_codes=(200, 201), id_keys=("uri", "cid"))
    return {"ok": False, "status": "unsupported_action", "error": redact_text(f"unsupported action: {action}")}


def probe_quantmail() -> Dict[str, Any]:
    base = quantmail_base()
    res = http_json("GET", f"{base}/health", timeout=4.0)
    status = res.get("status")
    up = status is not None and status < 500
    data = res.get("data") if isinstance(res.get("data"), dict) else {}
    return {
        "url": base,
        "checked_url": f"{base}/health",
        "http_status": status,
        "latency_ms": res.get("latency_ms", 0),
        "up": up,
        "status": "up" if up else "down",
        "version": str(data.get("version") or ""),
        "service_status": str(data.get("status") or ""),
        "stats": data.get("stats") if isinstance(data.get("stats"), dict) else None,
        "error": res.get("error"),
    }


def probe_quantgit() -> Dict[str, Any]:
    base = quantgit_base()
    res = http_json("GET", f"{base}/api/healthz", timeout=4.0, accept="*/*")
    status = res.get("status")
    up = status is not None and status < 500
    return {
        "url": base,
        "checked_url": f"{base}/api/healthz",
        "http_status": status,
        "latency_ms": res.get("latency_ms", 0),
        "up": up,
        "status": "up" if up else "down",
        "error": res.get("error"),
    }


def probe_quantcooks() -> Dict[str, Any]:
    base = quantcooks_base()
    res = http_json("GET", f"{base}/", timeout=4.0, accept="text/html")
    status = res.get("status")
    up = status is not None and status < 500
    return {
        "url": base,
        "checked_url": f"{base}/",
        "http_status": status,
        "latency_ms": res.get("latency_ms", 0),
        "up": up,
        "status": "up" if up else "down",
        "error": res.get("error"),
    }


def probe_quantzing() -> Dict[str, Any]:
    base = quantzing_base()
    res = http_json("GET", f"{base}/health", timeout=4.0)
    status = res.get("status")
    up = status is not None and status < 500
    data = res.get("data") if isinstance(res.get("data"), dict) else {}
    return {
        "url": base,
        "checked_url": f"{base}/health",
        "http_status": status,
        "latency_ms": res.get("latency_ms", 0),
        "up": up,
        "status": "up" if up else "down",
        "version": str(data.get("version") or ""),
        "error": res.get("error"),
    }


def probe_quanty() -> Dict[str, Any]:
    base = (get_config("QUANTOS_QUANTY_URL") or DEFAULT_QUANTY_URL).rstrip("/")
    res = http_json("GET", f"{base}/login", timeout=4.0, accept="text/html")
    status = res.get("status")
    up = status is not None and status < 500
    return {
        "url": base,
        "checked_url": f"{base}/login",
        "http_status": status,
        "latency_ms": res.get("latency_ms", 0),
        "up": up,
        "status": "up" if up else "down",
        "error": res.get("error"),
    }


def probe_connections(caller: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    started = time.time()
    providers = [
        ("quantmail", "QuantMail", "Mail & Calendar", probe_quantmail),
        ("quantgit", "QuantGit", "Repositories & QuantCode", probe_quantgit),
        ("quantcooks", "QuantCooks", "AI Video & Creative Studio", probe_quantcooks),
        ("quantzing", "QuantZing", "Social & Short Video Feed", probe_quantzing),
        ("quanty", "Quanty", "Your AI workspace", probe_quanty),
    ]
    results: Dict[str, Dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(providers)) as pool:
        futures = {pool.submit(fn): (pid, name, tagline) for pid, name, tagline, fn in providers}
        for future in concurrent.futures.as_completed(futures):
            pid, name, tagline = futures[future]
            try:
                health = future.result()
            except Exception as exc:
                health = {
                    "up": False,
                    "status": "down",
                    "http_status": None,
                    "latency_ms": 0,
                    "checked_url": "",
                    "error": redact_text(f"{type(exc).__name__}: {exc}"),
                }
            results[pid] = {"id": pid, "name": name, "tagline": tagline, "health": health}

    sso_meta = {
        "quantmail": {
            "provider": "QuantID",
            "issuer": QUANTID_ISSUER,
            "client_id": "",
            "pkce": True,
            "configured": False,
            "note": "QuantMail hosts QuantID; local sign-in + passkey + QuantID SSO pill.",
        },
        "quantgit": {
            "provider": "QuantID",
            "issuer": QUANTID_ISSUER,
            "client_id": "quantgit",
            "pkce": False,
            "configured": True,
            "note": "Gitea OIDC client 'quantgit' (confidential client_secret_basic).",
        },
        "quantcooks": {
            "provider": "QuantID",
            "issuer": QUANTID_ISSUER,
            "client_id": "quantcooks",
            "pkce": True,
            "configured": True,
            "note": "OIDC client 'quantcooks' with PKCE S256.",
        },
        "quantzing": {
            "provider": "QuantID",
            "issuer": QUANTID_ISSUER,
            "client_id": "quantzing",
            "pkce": True,
            "configured": True,
            "note": "OIDC client 'quantzing' with PKCE S256.",
        },
        "quanty": {
            "provider": "QuantID",
            "issuer": QUANTID_ISSUER,
            "client_id": "quanty-agent",
            "pkce": True,
            "configured": True,
            "note": "Dashboard login uses QuantID OIDC client 'quanty-agent' with PKCE S256.",
        },
    }
    credentials = {
        "quantmail": bool(quantmail_token()),
        "quantgit": bool(quantgit_token()),
        "quantcooks": bool(quantcooks_token()),
        "quantzing": bool(quantzing_token()),
        "quanty": bool(caller and caller.get("verified")),
    }
    apps: List[Dict[str, Any]] = []
    for pid, _, _, _ in providers:
        entry = results[pid]
        sso = dict(sso_meta[pid])
        sso["connected"] = bool(credentials.get(pid))
        if pid == "quanty" and caller and caller.get("provider"):
            sso["session_provider"] = caller.get("provider")
        entry["sso"] = sso
        entry["credentials_configured"] = bool(credentials.get(pid))
        apps.append(entry)
    order = [pid for pid, _, _, _ in providers]
    apps.sort(key=lambda item: order.index(item["id"]))
    return {
        "ok": True,
        "checked_at": now_iso(),
        "elapsed_ms": round((time.time() - started) * 1000),
        "apps": apps,
        "connections": {item["id"]: item for item in apps},
    }


# ---------------------------------------------------------------------------
# quant-ai engine (127.0.0.1:9130) session-token minting + proxy transport
# ---------------------------------------------------------------------------

def ai_engine_base() -> str:
    raw = (get_config("QUANT_AI_ENGINE_URL") or DEFAULT_AI_ENGINE_URL).strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+", raw, re.I):
        return DEFAULT_AI_ENGINE_URL
    return raw


def engine_session_secret() -> str:
    """Lazily read the shared HMAC session secret (env or /etc/quanty/quant-ai-engine.env)."""
    return (get_config("QUANT_MUSE_SESSION_SECRET", "") or "").strip()


def caller_owner(caller: Optional[Dict[str, Any]]) -> str:
    """Server-side ownerId derived only from the verified dashboard caller."""
    if not isinstance(caller, dict) or not caller.get("verified"):
        return ""
    email = str(caller.get("email") or "").strip()
    if email:
        return email[:200]
    return str(caller.get("user_id") or "").strip()[:200]


def _b64url_nopad(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def mint_engine_token(
    owner_id: str,
    tenant_id: str = ENGINE_TENANT_ID,
    ttl_seconds: int = ENGINE_SESSION_TTL_SECONDS,
    now: Optional[float] = None,
    secret: Optional[str] = None,
) -> Optional[str]:
    """Mint base64url(JSON claims) + '.' + base64url(HMAC-SHA256(secret, payloadB64)).

    Matches quant-ai's mintMuseSessionToken: 12h TTL, unpadded base64url, HS256.
    Returns None when no secret is configured (caller must fail closed 503).
    """
    owner = str(owner_id or "").strip()
    tenant = str(tenant_id or "").strip() or ENGINE_TENANT_ID
    if not owner:
        return None
    key = secret if isinstance(secret, str) and secret.strip() else engine_session_secret()
    key = key.strip()
    if not key:
        return None
    current = time.time() if now is None else float(now)
    iat = int(current)
    exp = iat + int(ttl_seconds)
    payload = {"tenantId": tenant, "ownerId": owner, "iat": iat, "exp": exp}
    payload_b64 = _b64url_nopad(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signature = _b64url_nopad(hmac.new(key.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).digest())
    return f"{payload_b64}.{signature}"


def engine_forward(
    method: str,
    path: str,
    token: str,
    *,
    query: str = "",
    body: Any = None,
    timeout: float = ENGINE_TIMEOUT,
    accept: str = "application/json",
) -> Dict[str, Any]:
    """Forward one JSON request to the loopback quant-ai engine. Never logs/returns the token."""
    base = ai_engine_base()
    url = f"{base}{path}"
    if query:
        url = f"{url}?{query}"
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": USER_AGENT,
        "Accept": accept,
    }
    data: Optional[bytes] = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if data:
            headers["Content-Type"] = "application/json"
        else:
            data = None
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    started = time.monotonic()
    extra = [token] if token else None
    try:
        status, response_headers, raw = _transport(req, timeout)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return {
            "status": None,
            "headers": {},
            "raw": b"",
            "latency_ms": round((time.monotonic() - started) * 1000),
            "error": redact_text(f"{type(exc).__name__}: {reason}", extra_secrets=extra),
        }
    return {
        "status": status,
        "headers": response_headers,
        "raw": raw,
        "latency_ms": round((time.monotonic() - started) * 1000),
        "error": None,
    }


def engine_open_stream(
    path: str,
    token: str,
    *,
    query_pairs: Optional[List[Tuple[str, str]]] = None,
    timeout: float = ENGINE_SSE_TIMEOUT,
) -> Dict[str, Any]:
    """Open an SSE stream to quant-ai. The token is passed upstream as ?token= (EventSource)."""
    base = ai_engine_base()
    pairs = [(str(k), str(v)) for k, v in (query_pairs or []) if str(k).lower() != "token"]
    pairs.append(("token", token))
    url = f"{base}{path}?{urllib.parse.urlencode(pairs)}"
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": USER_AGENT,
        "Accept": "text/event-stream",
        "Cache-Control": "no-cache",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    opener = urllib.request.build_opener(_NoRedirect())
    extra = [token] if token else None
    try:
        response = opener.open(req, timeout=timeout)
        response_headers = {str(k): str(v) for k, v in response.headers.items()}
        return {
            "status": int(getattr(response, "status", 200)),
            "headers": response_headers,
            "response": response,
            "raw": b"",
            "error": None,
        }
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(65536)
        except Exception:
            raw = b""
        response_headers = {str(k): str(v) for k, v in exc.headers.items()} if exc.headers else {}
        try:
            exc.close()
        except Exception:
            pass
        return {"status": int(exc.code), "headers": response_headers, "response": None, "raw": raw, "error": None}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return {
            "status": None,
            "headers": {},
            "response": None,
            "raw": b"",
            "error": redact_text(f"{type(exc).__name__}: {reason}", extra_secrets=extra),
        }
