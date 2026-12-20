"""Core for quantcode-bridge: QuantCode client, durable runs/approvals, decision cards.

Read-only HTTP client of quant-dev. Never calls the PR merge endpoint or writes repositories.
Standard library only; no secret values are logged or returned.
"""

from __future__ import annotations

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

PLUGIN_NAME = "quantcode-bridge"
USER_AGENT = "Quanty-Agent/quantcode-bridge (+https://quanty.quantrinity.in)"
DEFAULT_BASE_URL = "http://127.0.0.1:3110"
DEFAULT_PUBLIC_BASE = "https://git.quantrinity.in"
DEFAULT_GITEA_URL = "https://git.quantrinity.in"
DEFAULT_TIMEOUT = 8.0
MAX_RESPONSE_BYTES = 2_000_000
DEFAULT_APPROVAL_TTL_SECONDS = 900

_SECRET_ENV_MARKERS = ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "APIKEY", "SIGNING_KEY")
_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_GITEA_COOKIE_RE = re.compile(r"(?:^|;\s*)(i_like_gitea=[^;]+)")
_AUTH_HEADER_RE = re.compile(r"^(token|bearer)\s+(\S+)$", re.I)

_STATUS_MAP = {
    "QUEUED": "queued",
    "RUNNING": "running",
    "BLOCKED": "blocked",
    "CANCELLED": "cancelled",
    "FAILED": "failed",
    "COMPLETED": "completed",
    "PLANNING": "planning",
    "AWAITING_PLAN_APPROVAL": "awaiting_plan_approval",
    "EXECUTING": "executing",
    "VERIFYING": "verifying",
    "REPLANNING": "replanning",
    "AWAITING_HUMAN_APPROVAL": "awaiting_human_approval",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _env_files() -> List[Path]:
    files = [Path("/etc/quanty/quantcode-bridge.env"), Path("/etc/quanty/quantos-ecosystem.env")]
    hermes_home = os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")
    files.append(Path(hermes_home) / "secrets" / "quantcode-bridge.env")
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


def base_url() -> str:
    raw = (get_config("QUANTCODE_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+", raw, re.I):
        return DEFAULT_BASE_URL
    return raw


def public_base() -> str:
    raw = (get_config("QUANTCODE_PUBLIC_URL") or DEFAULT_PUBLIC_BASE).strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+", raw, re.I):
        return DEFAULT_PUBLIC_BASE
    return raw


def gitea_base() -> str:
    raw = (get_config("QUANTGIT_URL") or get_config("QUANTOS_QUANTGIT_URL") or DEFAULT_GITEA_URL).strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+", raw, re.I):
        return DEFAULT_GITEA_URL
    return raw


def configured_token() -> str:
    for name in ("QUANTCODE_TOKEN", "QUANTCODE_GITEA_TOKEN", "QUANTOS_GITEA_TOKEN", "QUANTGIT_TOKEN"):
        value = get_config(name)
        if value:
            return value
    return ""


def api_message(res: Dict[str, Any]) -> str:
    data = res.get("data")
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("code")
            if isinstance(msg, str) and msg:
                return redact_text(msg[:300])
        for key in ("message", "error", "detail"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return redact_text(value[:300])
    text = (res.get("text") or "").strip()
    return redact_text(text[:300]) if text else "no error body"


def upstream_error(res: Dict[str, Any]) -> Tuple[str, str]:
    data = res.get("data")
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            code = str(err.get("code") or "")
            message = str(err.get("message") or "")
            if code or message:
                return code, redact_text(message or code)[:400]
    return "", api_message(res)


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


def _header(headers: Any, name: str) -> str:
    if headers is None:
        return ""
    try:
        value = headers.get(name)
    except Exception:
        value = None
    if value is None:
        try:
            for key, candidate in headers.items():
                if str(key).lower() == name.lower():
                    value = candidate
                    break
        except Exception:
            value = None
    return str(value or "")


def resolve_credential(request: Any = None, caller: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Resolve a Gitea credential for upstream calls. Only from verified dashboard context or env."""
    if request is not None:
        headers = getattr(request, "headers", None)
        cookie_header = _header(headers, "cookie")
        match = _GITEA_COOKIE_RE.search(cookie_header)
        if match:
            return {"kind": "cookie", "cookie": match.group(1), "source": "gitea_session_cookie"}
    token = configured_token()
    if token:
        return {"kind": "token", "token": token, "auth_header": f"token {token}", "source": "env"}
    if request is not None and caller and caller.get("verified"):
        headers = getattr(request, "headers", None)
        auth = _header(headers, "authorization")
        match = _AUTH_HEADER_RE.match(auth.strip())
        if match:
            raw_token = match.group(2)
            return {"kind": "token", "token": raw_token, "auth_header": f"token {raw_token}", "source": "incoming_authorization"}
        if caller.get("access_token"):
            return {
                "kind": "token",
                "token": caller["access_token"],
                "auth_header": f"token {caller['access_token']}",
                "source": "dashboard_session",
            }
    return None


def tool_credential(kwargs: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    kwargs = kwargs or {}
    session = kwargs.get("verified_session")
    actor = ""
    session_token = ""
    if session is not None and not isinstance(session, dict):
        actor = str(getattr(session, "user_id", "") or "")
        session_token = str(getattr(session, "access_token", "") or "")
    elif isinstance(session, dict) and session.get("verified") is True:
        actor = str(session.get("user_id") or "")
        session_token = str(session.get("access_token") or "")
    env_token = configured_token()
    token = env_token or session_token
    if not token:
        return None
    if not actor:
        actor = get_config("QUANTCODE_REQUESTED_BY") or get_config("QUANTOS_TOOL_ACTOR") or "quanty-agent"
    return {
        "kind": "token",
        "token": token,
        "auth_header": f"token {token}",
        "source": "env" if env_token else "session",
        "actor": actor,
        "session_verified": bool(session is not None),
    }


def _credential_headers(credential: Optional[Dict[str, Any]]) -> Dict[str, str]:
    headers: Dict[str, str] = {"Accept": "application/json"}
    if not credential:
        return headers
    if credential.get("kind") == "cookie" and credential.get("cookie"):
        headers["Cookie"] = credential["cookie"]
    elif credential.get("auth_header"):
        headers["Authorization"] = credential["auth_header"]
    return headers


def data_dir() -> Path:
    override = get_config("QUANTCODE_BRIDGE_DATA_DIR")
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
    raw = get_config("QUANTCODE_APPROVAL_TTL_SECONDS", "")
    try:
        value = int(raw) if raw else DEFAULT_APPROVAL_TTL_SECONDS
    except (TypeError, ValueError):
        value = DEFAULT_APPROVAL_TTL_SECONDS
    return max(30, min(value, 86400))


def _load_signing_key(directory: Path, cache: Dict[str, bytes]) -> bytes:
    key = str(directory)
    if key in cache:
        return cache[key]
    env_key = get_config("QUANTCODE_APPROVAL_SIGNING_KEY")
    if env_key:
        digest = hashlib.sha256(("quantcode-bridge:" + env_key).encode("utf-8")).digest()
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


def map_status(raw: Any) -> str:
    if raw is None:
        return "unknown"
    text = str(raw).strip()
    if not text:
        return "unknown"
    return _STATUS_MAP.get(text.upper(), text.lower())


def _format_plan(plan: Any) -> str:
    if plan is None:
        return ""
    if isinstance(plan, str):
        return plan
    if isinstance(plan, dict):
        lines: List[str] = []
        goal = plan.get("goal")
        if goal:
            lines.append(f"Goal: {goal}")
        steps = plan.get("steps")
        if isinstance(steps, list):
            for index, step in enumerate(steps, 1):
                if isinstance(step, dict):
                    title = str(step.get("title") or "")
                    status = str(step.get("status") or "")
                    lines.append(f"{index}. {title}" + (f" [{status}]" if status else ""))
                elif isinstance(step, str):
                    lines.append(f"{index}. {step}")
        targets = plan.get("targetFiles")
        if isinstance(targets, list) and targets:
            lines.append("Target files: " + ", ".join(str(item) for item in targets[:40]))
        return "\n".join(lines)
    return str(plan)


def _summarize_tests(receipts: Any) -> Dict[str, Any]:
    commands: List[Dict[str, Any]] = []
    passed = 0
    failed = 0
    verified = False
    if isinstance(receipts, list):
        for receipt in receipts:
            if not isinstance(receipt, dict):
                continue
            exit_code = receipt.get("exitCode", receipt.get("exit_code"))
            is_verified = receipt.get("verified")
            ok = bool(is_verified) if isinstance(is_verified, bool) else (exit_code == 0)
            if is_verified:
                verified = True
            if ok:
                passed += 1
            else:
                failed += 1
            commands.append({
                "command": str(receipt.get("command") or ""),
                "exit_code": exit_code,
                "verified": bool(is_verified),
                "diff_hash": str(receipt.get("diffHash") or receipt.get("diff_hash") or ""),
            })
    status = "passed" if commands and failed == 0 else ("failed" if failed else "not_run")
    return {
        "status": status,
        "total": len(commands),
        "passed": passed,
        "failed": failed,
        "verified": verified,
        "commands": commands,
    }


def _default_test_summary() -> Dict[str, Any]:
    return {"status": "not_run", "total": 0, "passed": 0, "failed": 0, "verified": False, "commands": []}


def _compute_risk(status: str, review: Any, changed_files: Any) -> str:
    if isinstance(review, dict):
        summary = review.get("summary") if isinstance(review.get("summary"), dict) else {}
        blocking = summary.get("blocking", 0)
        total = summary.get("total", 0)
        if review.get("blocked") or (isinstance(blocking, (int, float)) and blocking > 0):
            return "high"
        if isinstance(total, (int, float)) and total > 0:
            return "medium"
    if status in ("failed", "blocked"):
        return "high"
    if isinstance(changed_files, list) and len(changed_files) > 20:
        return "medium"
    return "low"


def _build_diff_url(
    repo: str = "",
    branch: str = "",
    base_branch: str = "",
    pr_url: str = "",
    run_id: str = "",
) -> Optional[str]:
    if pr_url:
        return pr_url
    if repo and branch:
        base_ref = urllib.parse.quote(base_branch or "main", safe="")
        head_ref = urllib.parse.quote(branch, safe="")
        return f"{gitea_base()}/{repo}/compare/{base_ref}...{head_ref}"
    if run_id:
        return f"{public_base()}/quantcode?run={urllib.parse.quote(run_id, safe='')}"
    return None


def build_decision_card(run: Dict[str, Any]) -> Dict[str, Any]:
    test_summary = run.get("test_summary") if isinstance(run.get("test_summary"), dict) else _default_test_summary()
    changed_files = run.get("changed_files") if isinstance(run.get("changed_files"), list) else []
    risk = run.get("risk") or _compute_risk(str(run.get("status") or ""), run.get("review"), changed_files)
    summary_bits = [f"QuantCode run {run.get('id')} on {run.get('repo')} is {run.get('status')}"]
    if changed_files:
        summary_bits.append(f"{len(changed_files)} changed file(s)")
    summary_bits.append(f"tests: {test_summary.get('status', 'not_run')}")
    actions: List[Dict[str, Any]] = []
    if run.get("status") not in ("failed", "cancelled", "completed"):
        actions.append({
            "id": "request_pr_review",
            "label": "Request PR review",
            "method": "POST",
            "path": f"/runs/{run.get('id')}/pr-review",
            "requires_approval": True,
        })
    actions.append({
        "id": "inspect",
        "label": "Open QuantCode",
        "method": "GET",
        "path": f"/runs/{run.get('id')}",
    })
    evidence = {
        "repo": run.get("repo"),
        "task": run.get("task"),
        "branch": run.get("branch"),
        "changed_files": changed_files,
        "test_summary": test_summary,
        "diff_url": run.get("diff_url"),
        "plan_excerpt": str(run.get("plan") or "")[:400],
        "review": run.get("review"),
        "upstream_error": run.get("upstream_error"),
    }
    return {
        "kind": "quantcode_run",
        "title": f"QuantCode run {run.get('id')} — {run.get('repo')}",
        "summary": "; ".join(summary_bits),
        "status": run.get("status"),
        "risk": risk,
        "evidence": evidence,
        "branch": run.get("branch"),
        "changed_files": changed_files,
        "test_summary": test_summary,
        "diff_url": run.get("diff_url"),
        "actions": actions,
        "auto_merge": False,
    }


def attach_decision(run: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(run)
    out["decision"] = build_decision_card(out)
    return out


class BridgeStore:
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
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    created_ts REAL NOT NULL,
                    updated_ts REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    event TEXT NOT NULL,
                    approval_id TEXT,
                    run_id TEXT,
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

    def _audit(self, conn: sqlite3.Connection, event: str, approval_id: Optional[str], actor: str, detail: Any, run_id: Optional[str] = None) -> None:
        try:
            text = redact_text(json.dumps(redact_obj(detail), ensure_ascii=False))[:2000] if not isinstance(detail, str) else redact_text(detail)[:2000]
        except Exception:
            text = "{}"
        conn.execute(
            "INSERT INTO audit (ts, event, approval_id, run_id, actor, detail) VALUES (?, ?, ?, ?, ?, ?)",
            (now_iso(), event, approval_id, run_id, redact_text(actor)[:200], text),
        )

    def audit_log(self, limit: int = 50) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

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
            "auto_merge": False,
        }

    def create_approval(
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
    ) -> Dict[str, Any]:
        rid = "apr_" + secrets.token_urlsafe(18)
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
            self._audit(conn, "approval_created", public_id, actor, {"kind": kind, "action": action, "title": title}, run_id)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        row = self.get_approval(public_id)
        if row is None:
            raise RuntimeError("failed to read back created approval")
        return row

    def get_approval(self, public_id: str) -> Optional[Dict[str, Any]]:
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

    def list_approvals(self, *, include_all: bool = False, kind: Optional[str] = None) -> List[Dict[str, Any]]:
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
            if not include_all and item["status"] != "pending":
                continue
            out.append(item)
        return out

    def reject_approval(self, public_id: str, actor: str = "") -> Dict[str, Any]:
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
                self._audit(conn, "approval_expired", public_id, actor, {"kind": row["kind"]}, row["run_id"])
                conn.execute("COMMIT")
                return {"ok": False, "status": "expired", "http_status": 410, "error": "approval expired"}
            conn.execute("UPDATE approvals SET status = 'rejected', decided_at = ?, decided_by = ? WHERE id = ?", (now_iso(), actor, rid))
            self._audit(conn, "approval_rejected", public_id, actor, {"kind": row["kind"], "action": row["action"]}, row["run_id"])
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()
        row_out = self.get_approval(public_id) or {}
        return {"ok": True, "status": "rejected", "approval": row_out}

    def steer_approval(self, public_id: str, instruction: Any = "", actor: str = "") -> Dict[str, Any]:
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
                self._audit(conn, "approval_expired", public_id, actor, {"kind": row["kind"]}, row["run_id"])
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
                row["run_id"],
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
        row_out = self.get_approval(public_id) or {}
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
        credential: Optional[Dict[str, Any]] = None,
        expected_action: Optional[str] = None,
        executor: Optional[Callable[[str, Dict[str, Any], str, Optional[Dict[str, Any]]], Dict[str, Any]]] = None,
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
                self._audit(conn, "approval_expired", public_id, actor, {"kind": row["kind"]}, row["run_id"])
                conn.execute("COMMIT")
                return {"ok": False, "status": "expired", "http_status": 410, "error": "approval expired"}
            conn.execute(
                "UPDATE approvals SET status = 'executing', decided_by = ?, decided_at = ? WHERE id = ? AND status = 'pending'",
                (actor, now_iso(), rid),
            )
            self._audit(conn, "approval_approved", public_id, actor, {"kind": row["kind"], "action": row["action"]}, row["run_id"])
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
                result = executor(action, payload, actor, credential)
            else:
                result = execute_approval_action(action, payload, credential)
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
                claimed_row["run_id"],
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
            "auto_merge": False,
            "merged": False,
            "result": safe_result,
        }

    def save_run(self, run: Dict[str, Any]) -> None:
        run_id = str(run.get("id") or "")
        if not run_id:
            return
        now = time.time()
        safe = redact_obj(run)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO runs (id, payload, created_ts, updated_ts) VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload = excluded.payload, updated_ts = excluded.updated_ts
                """,
                (run_id, json.dumps(safe, ensure_ascii=False), now, now),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT payload FROM runs WHERE id = ?", (str(run_id),)).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        try:
            parsed = json.loads(row["payload"])
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None

    def list_runs(self, limit: int = 50) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT payload FROM runs ORDER BY updated_ts DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
        finally:
            conn.close()
        out: List[Dict[str, Any]] = []
        for row in rows:
            try:
                parsed = json.loads(row["payload"])
            except ValueError:
                continue
            if isinstance(parsed, dict):
                out.append(parsed)
        return out


_STORE_CACHE: Dict[str, BridgeStore] = {}


def get_store() -> BridgeStore:
    directory = data_dir()
    key = str(directory)
    store = _STORE_CACHE.get(key)
    if store is None:
        store = BridgeStore(directory=directory)
        _STORE_CACHE[key] = store
    return store


def reset_store_cache() -> None:
    _STORE_CACHE.clear()


def _validate_repo(repo: Any) -> str:
    value = str(repo or "").strip()
    if ".." in value or not _REPO_RE.fullmatch(value):
        return ""
    return value


def _validate_issue_number(value: Any) -> Optional[int]:
    if value is None or value == "":
        return 1
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number < 1 or number > 1_000_000:
        return None
    return number


def _normalize_gitea_repo(item: Dict[str, Any], base: str) -> Dict[str, Any]:
    owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
    return {
        "full_name": item.get("full_name") or "",
        "name": item.get("name") or "",
        "owner": owner.get("login") or owner.get("username") or "",
        "description": item.get("description") or "",
        "url": item.get("html_url") or f"{base}/{item.get('full_name', '')}",
        "private": bool(item.get("private")),
        "default_branch": item.get("default_branch") or "",
        "language": item.get("language") or "",
        "stars": item.get("stars_count", 0),
        "updated_at": item.get("updated_at") or "",
    }


def op_health() -> Dict[str, Any]:
    url = base_url()
    return {
        "ok": True,
        "service": "quantcode-bridge",
        "configured": bool(configured_token()),
        "upstream": safe_url(url),
        "public_base": safe_url(public_base()),
    }


def op_list_repos(q: str, limit: int, credential: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not credential:
        return {"ok": False, "http_status": 401, "error": "unauthorized"}
    limit = max(1, min(int(limit or 20), 100))
    base = gitea_base()
    params = urllib.parse.urlencode({"limit": limit, "page": 1, "sort": "updated", "order": "desc"})
    url = f"{base}/api/v1/user/repos?{params}"
    res = http_json("GET", url, headers=_credential_headers(credential))
    if res["status"] is None:
        return {"ok": False, "http_status": 502, "error": "upstream_unavailable", "detail": redact_text(res["error"])}
    if res["status"] in (401, 403):
        return {"ok": False, "http_status": 401, "error": "unauthorized"}
    if res["status"] != 200:
        return {"ok": False, "http_status": 502, "error": "upstream_error", "detail": api_message(res)}
    items = res["data"]
    if isinstance(items, dict):
        items = items.get("repos") or items.get("data")
    if not isinstance(items, list):
        return {"ok": False, "http_status": 502, "error": "unexpected_response"}
    query = str(q or "").strip().lower()
    repos: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        normalized = _normalize_gitea_repo(item, base)
        if query:
            haystack = f"{normalized['full_name']} {normalized['description']}".lower()
            if query not in haystack:
                continue
        repos.append(normalized)
        if len(repos) >= limit:
            break
    return {"ok": True, "http_status": 200, "source": safe_url(url), "query": q, "count": len(repos), "repos": repos}


def _new_run_id(prefix: str = "run") -> str:
    return f"{prefix}-{secrets.token_hex(8)}"


def _base_run(
    *,
    run_id: str,
    upstream_id: str,
    kind: str,
    repo: str,
    task: str,
    issue_number: Optional[int],
    issue_title: str = "",
    status: str = "queued",
    stage: str = "",
    branch: str = "",
    plan: str = "",
    logs: Optional[List[Any]] = None,
    changed_files: Optional[List[str]] = None,
    test_summary: Optional[Dict[str, Any]] = None,
    diff_url: Optional[str] = None,
    pr_url: str = "",
    review: Any = None,
    risk: Optional[str] = None,
    upstream_error: Optional[str] = None,
    stale: bool = False,
    created_at: Optional[str] = None,
    updated_at: Optional[str] = None,
    requested_by: str = "",
) -> Dict[str, Any]:
    changed = changed_files if isinstance(changed_files, list) else []
    tests = test_summary if isinstance(test_summary, dict) else _default_test_summary()
    risk_value = risk or _compute_risk(status, review, changed)
    now = now_iso()
    return {
        "id": run_id,
        "upstream_id": upstream_id or run_id,
        "kind": kind,
        "repo": repo,
        "task": task,
        "issue_number": issue_number,
        "issue_title": issue_title,
        "status": status,
        "stage": stage or status,
        "branch": branch or None,
        "plan": plan or "",
        "logs": logs if isinstance(logs, list) else [],
        "changed_files": changed,
        "test_summary": tests,
        "diff_url": diff_url or _build_diff_url(repo=repo, branch=branch, pr_url=pr_url, run_id=run_id),
        "pr_url": pr_url or None,
        "review": review,
        "risk": risk_value,
        "upstream_error": upstream_error,
        "stale": bool(stale),
        "created_at": created_at or now,
        "updated_at": updated_at or now,
        "requested_by": requested_by,
    }


def op_dispatch_task(
    repo: Any,
    task: Any,
    issue_number: Any,
    credential: Optional[Dict[str, Any]],
    actor: str,
    store: Optional[BridgeStore] = None,
) -> Dict[str, Any]:
    if not credential:
        return {"ok": False, "http_status": 401, "error": "unauthorized"}
    repo_full = _validate_repo(repo)
    if not repo_full:
        return {"ok": False, "http_status": 400, "error": "invalid_repo", "detail": "repo must be owner/name"}
    instruction = str(task or "").strip()
    if not instruction:
        return {"ok": False, "http_status": 400, "error": "task_required", "detail": "task must not be empty"}
    if len(instruction) > 4000:
        return {"ok": False, "http_status": 400, "error": "task_too_long", "detail": "task must be 4000 characters or fewer"}
    issue = _validate_issue_number(issue_number)
    if issue is None:
        return {"ok": False, "http_status": 400, "error": "invalid_issue_number", "detail": "issue_number must be a positive integer"}
    url = f"{base_url()}/quantcode/api/dispatch"
    headers = _credential_headers(credential)
    headers["X-QuantCode-Request"] = "analyze"
    headers["Content-Type"] = "application/json"
    payload = {"repo": repo_full, "issueNumber": issue, "instruction": instruction}
    res = http_json("POST", url, headers=headers, json_body=payload, timeout=20.0)
    if res["status"] is None:
        return {"ok": False, "http_status": 502, "error": "upstream_unavailable", "detail": redact_text(res["error"])}
    if res["status"] in (401, 403):
        code, message = upstream_error(res)
        return {
            "ok": False,
            "http_status": 401 if res["status"] == 401 else 403,
            "error": "unauthorized" if res["status"] == 401 else "forbidden",
            "upstream_code": code,
            "detail": message,
        }
    if res["status"] == 409:
        code, message = upstream_error(res)
        job = res["data"].get("job") if isinstance(res.get("data"), dict) else None
        return {
            "ok": False,
            "http_status": 409,
            "error": "analysis_already_running",
            "upstream_code": code,
            "detail": message,
            "job": job if isinstance(job, dict) else None,
        }
    if res["status"] not in (200, 201, 202):
        code, message = upstream_error(res)
        status_code = res["status"] if res["status"] in (400, 415, 429, 503) else 502
        return {
            "ok": False,
            "http_status": status_code,
            "error": "upstream_error",
            "upstream_code": code,
            "detail": message,
        }
    data = res["data"] if isinstance(res["data"], dict) else {}
    job = data.get("job") if isinstance(data.get("job"), dict) else {}
    upstream_id = str(job.get("jobId") or job.get("id") or "")
    run_id = upstream_id or _new_run_id("qc")
    status = map_status(job.get("status") or "QUEUED")
    branch = str(job.get("branchName") or job.get("branch") or "")
    plan = str(job.get("plan") or "")
    issue_title = str(job.get("issueTitle") or "")
    run = _base_run(
        run_id=run_id,
        upstream_id=upstream_id or run_id,
        kind="dispatch",
        repo=str(job.get("repoFullName") or repo_full),
        task=instruction,
        issue_number=job.get("issueNumber") if isinstance(job.get("issueNumber"), int) else issue,
        issue_title=issue_title,
        status=status,
        stage=status,
        branch=branch,
        plan=plan,
        logs=[f"Queued QuantCode analysis for {repo_full} issue #{issue}"],
        changed_files=[],
        test_summary=_default_test_summary(),
        diff_url=_build_diff_url(repo=repo_full, branch=branch, run_id=run_id),
        requested_by=actor,
        created_at=str(job.get("createdAt") or now_iso()),
        updated_at=str(job.get("updatedAt") or now_iso()),
    )
    target_store = store or get_store()
    target_store.save_run(run)
    return {"ok": True, "http_status": 202, "run": attach_decision(run)}


def _extract_recent_job(status_data: Any, job_id: str) -> Optional[Dict[str, Any]]:
    if not isinstance(status_data, dict):
        return None
    for key in ("recentJobs", "recent_jobs", "jobs"):
        items = status_data.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and str(item.get("jobId") or item.get("job_id") or "") == job_id:
                    return item
    return None


def _refresh_dispatch_run(run: Dict[str, Any], credential: Dict[str, Any]) -> Dict[str, Any]:
    job_id = str(run.get("upstream_id") or run.get("id") or "")
    url = f"{base_url()}/quantcode/api/status"
    res = http_json("GET", url, headers=_credential_headers(credential), timeout=8.0)
    updated = dict(run)
    if res["status"] is None:
        updated["stale"] = True
        updated["upstream_error"] = redact_text(res.get("error") or "upstream unavailable")
        return updated
    if res["status"] in (401, 403):
        raise PermissionError("unauthorized")
    if res["status"] != 200:
        updated["stale"] = True
        updated["upstream_error"] = f"status HTTP {res['status']}: {api_message(res)}"
        return updated
    job = _extract_recent_job(res.get("data"), job_id)
    if job is None:
        updated["stale"] = True
        updated["upstream_error"] = "job not present in QuantCode status feed"
        return updated
    status = map_status(job.get("status") or run.get("status"))
    plan = str(job.get("plan") or run.get("plan") or "")
    dispatch_error = job.get("dispatchError")
    logs = list(run.get("logs") or [])
    if dispatch_error:
        logs.append(f"dispatchError: {redact_text(dispatch_error)}")
    if plan and (not logs or logs[-1] != f"plan ready ({len(plan)} chars)"):
        if status in ("completed", "failed", "blocked"):
            logs.append(f"plan ready ({len(plan)} chars)" if plan and not dispatch_error else "analysis ended without plan")
    branch = run.get("branch") or str(job.get("branchName") or job.get("branch") or "")
    changed = run.get("changed_files") if isinstance(run.get("changed_files"), list) else []
    tests = run.get("test_summary") if isinstance(run.get("test_summary"), dict) else _default_test_summary()
    review = run.get("review")
    upstream_error = redact_text(dispatch_error) if dispatch_error else None
    risk = _compute_risk(status, review, changed)
    if status == "failed" and upstream_error:
        risk = "high"
    updated = _base_run(
        run_id=str(run.get("id")),
        upstream_id=str(run.get("upstream_id") or job_id),
        kind=str(run.get("kind") or "dispatch"),
        repo=str(job.get("repoFullName") or run.get("repo") or ""),
        task=str(run.get("task") or ""),
        issue_number=job.get("issueNumber") if isinstance(job.get("issueNumber"), int) else run.get("issue_number"),
        issue_title=str(job.get("issueTitle") or run.get("issue_title") or ""),
        status=status,
        stage=status,
        branch=branch,
        plan=plan,
        logs=logs[-50:],
        changed_files=changed,
        test_summary=tests,
        diff_url=run.get("diff_url") or _build_diff_url(repo=str(run.get("repo") or ""), branch=branch, run_id=str(run.get("id"))),
        pr_url=str(run.get("pr_url") or ""),
        review=review,
        risk=risk,
        upstream_error=upstream_error,
        stale=False,
        created_at=run.get("created_at") or str(job.get("createdAt") or now_iso()),
        updated_at=str(job.get("updatedAt") or now_iso()),
        requested_by=str(run.get("requested_by") or ""),
    )
    return updated


def _refresh_engine_run(run: Dict[str, Any], credential: Dict[str, Any]) -> Dict[str, Any]:
    run_id = str(run.get("upstream_id") or run.get("id") or "")
    url = f"{base_url()}/v1/quantcode/runs/{urllib.parse.quote(run_id, safe='')}"
    res = http_json("GET", url, headers=_credential_headers(credential), timeout=8.0)
    updated = dict(run)
    if res["status"] is None:
        updated["stale"] = True
        updated["upstream_error"] = redact_text(res.get("error") or "upstream unavailable")
        return updated
    if res["status"] in (401, 403):
        raise PermissionError("unauthorized")
    if res["status"] != 200:
        updated["stale"] = True
        updated["upstream_error"] = f"run HTTP {res['status']}: {api_message(res)}"
        return updated
    data = res["data"] if isinstance(res.get("data"), dict) else {}
    snapshot = data.get("run") if isinstance(data.get("run"), dict) else {}
    status = map_status(snapshot.get("phase") or run.get("status"))
    changed_files: List[str] = []
    for key in ("changedFiles", "changed_files"):
        if isinstance(snapshot.get(key), list):
            changed_files = [str(item) for item in snapshot[key][:200]]
            break
    if not changed_files and isinstance(run.get("changed_files"), list):
        changed_files = list(run["changed_files"])
    review = snapshot.get("lastReview") if isinstance(snapshot.get("lastReview"), dict) else run.get("review")
    tests = _summarize_tests(snapshot.get("verificationReceipts"))
    if tests["total"] == 0 and isinstance(run.get("test_summary"), dict):
        tests = run["test_summary"]
    branch = str(snapshot.get("branch") or snapshot.get("branchName") or run.get("branch") or "")
    base_branch = str(snapshot.get("baseBranch") or snapshot.get("base_branch") or "")
    events = snapshot.get("events") if isinstance(snapshot.get("events"), list) else []
    logs = [
        f"{event.get('phase', '')}: {event.get('detail', '')}".strip(": ")
        for event in events[-50:]
        if isinstance(event, dict)
    ] or list(run.get("logs") or [])
    repo = str(snapshot.get("repoFullName") or run.get("repo") or "")
    diff_url = _build_diff_url(repo=repo, branch=branch, base_branch=base_branch, pr_url=str(run.get("pr_url") or ""), run_id=str(run.get("id")))
    updated = _base_run(
        run_id=str(run.get("id")),
        upstream_id=run_id,
        kind=str(run.get("kind") or "engine_run"),
        repo=repo,
        task=str(snapshot.get("goal") or run.get("task") or ""),
        issue_number=run.get("issue_number"),
        issue_title=str(run.get("issue_title") or ""),
        status=status,
        stage=status,
        branch=branch,
        plan=_format_plan(snapshot.get("plan")) or str(run.get("plan") or ""),
        logs=logs,
        changed_files=changed_files,
        test_summary=tests,
        diff_url=diff_url,
        pr_url=str(run.get("pr_url") or ""),
        review=review,
        risk=_compute_risk(status, review, changed_files),
        upstream_error=run.get("upstream_error") if not snapshot else None,
        stale=False,
        created_at=str(snapshot.get("createdAt") or run.get("created_at") or now_iso()),
        updated_at=str(snapshot.get("updatedAt") or now_iso()),
        requested_by=str(snapshot.get("requestedBy") or run.get("requested_by") or ""),
    )
    return updated


def op_get_run(
    run_id: str,
    credential: Optional[Dict[str, Any]],
    store: Optional[BridgeStore] = None,
    refresh: bool = True,
) -> Dict[str, Any]:
    target_store = store or get_store()
    run = target_store.get_run(run_id)
    if run is None:
        if str(run_id).startswith("qcr_"):
            run = _base_run(
                run_id=str(run_id),
                upstream_id=str(run_id),
                kind="engine_run",
                repo="",
                task="",
                issue_number=None,
                status="planning",
                stage="planning",
                requested_by="",
            )
        else:
            return {"ok": False, "http_status": 404, "error": "not_found", "detail": "run not found"}
    if refresh and credential:
        try:
            if str(run.get("upstream_id") or run.get("id") or "").startswith("qcr_"):
                run = _refresh_engine_run(run, credential)
            else:
                run = _refresh_dispatch_run(run, credential)
        except PermissionError:
            return {"ok": False, "http_status": 401, "error": "unauthorized"}
        target_store.save_run(run)
    return {"ok": True, "http_status": 200, "run": attach_decision(run)}


def op_list_runs(store: Optional[BridgeStore] = None, limit: int = 50) -> Dict[str, Any]:
    target_store = store or get_store()
    runs = [attach_decision(run) for run in target_store.list_runs(limit)]
    return {"ok": True, "http_status": 200, "runs": runs, "count": len(runs)}


def _sanitize_review_files(value: Any) -> List[Dict[str, Any]]:
    files: List[Dict[str, Any]] = []
    if not isinstance(value, list):
        return files
    for entry in value[:100]:
        if not isinstance(entry, dict):
            continue
        file_name = str(entry.get("file") or "").strip()[:300]
        added_lines: List[Dict[str, Any]] = []
        raw_lines = entry.get("addedLines") if isinstance(entry.get("addedLines"), list) else []
        for line in raw_lines[:1000]:
            if not isinstance(line, dict):
                continue
            try:
                line_number = int(line.get("line", 0))
            except (TypeError, ValueError):
                line_number = 0
            added_lines.append({"line": line_number, "content": str(line.get("content") or "")[:2000]})
        if file_name:
            files.append({"file": file_name, "addedLines": added_lines})
    return files


def op_create_pr_review(
    run_id: str,
    body: Optional[Dict[str, Any]],
    credential: Optional[Dict[str, Any]],
    actor: str,
    store: Optional[BridgeStore] = None,
) -> Dict[str, Any]:
    if not credential:
        return {"ok": False, "http_status": 401, "error": "unauthorized"}
    target_store = store or get_store()
    run = target_store.get_run(run_id)
    if run is None:
        return {"ok": False, "http_status": 404, "error": "not_found", "detail": "run not found"}
    body = body if isinstance(body, dict) else {}
    files = _sanitize_review_files(body.get("files"))
    pr_url = str(body.get("pr_url") or run.get("pr_url") or "").strip()[:500]
    pr_number = body.get("pr_number")
    merge_requested = bool(body.get("merge_requested") or body.get("merge"))
    card = build_decision_card(run)
    if merge_requested:
        action = "quantcode_pr_merge"
        kind = "quantcode_pr"
        title = f"Approve PR merge (manual): {run.get('repo')} — run {run_id}"
        summary = (
            f"Records explicit human approval for merging {run.get('repo')}. "
            "Quanty NEVER auto-merges PRs; the merge must be completed manually in QuantGit."
        )
        risk = "high"
    else:
        action = "quantcode_pr_review"
        kind = "quantcode_pr"
        title = f"Request PR review: {run.get('repo')} — run {run_id}"
        summary = (
            f"Request read-only PR review for run {run_id} ({run.get('status')}). "
            "No merge or repository write will be performed."
        )
        risk = str(run.get("risk") or card.get("risk") or "medium")
    payload: Dict[str, Any] = {
        "run_id": run_id,
        "repo": run.get("repo"),
        "branch": run.get("branch"),
        "task": run.get("task"),
        "files": files,
        "pr_url": pr_url,
        "pr_number": pr_number,
    }
    approval = target_store.create_approval(
        kind=kind,
        action=action,
        title=title,
        summary=summary,
        risk=risk,
        payload=payload,
        evidence={
            "decision": card,
            "branch": run.get("branch"),
            "changed_files": run.get("changed_files") or [],
            "test_summary": run.get("test_summary"),
            "diff_url": run.get("diff_url"),
            "pr_url": pr_url,
            "pr_number": pr_number,
        },
        run_id=run_id,
        pr_url=pr_url or None,
        actor=actor,
    )
    result = {
        "ok": True,
        "http_status": 202,
        "status": "approval_required",
        "approval_id": approval["id"],
        "approval": approval,
        "run_id": run_id,
        "auto_merge": False,
        "merged": False,
        "note": "Explicit human approval is required. Quanty never auto-merges PRs.",
    }
    return result


def review_pr(files: List[Dict[str, Any]], credential: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    url = f"{base_url()}/v1/review/pr"
    res = http_json("POST", url, headers=_credential_headers(credential), json_body={"files": files}, timeout=20.0)
    if res["status"] is None:
        return {"ok": False, "status": "upstream_unavailable", "error": redact_text(res.get("error") or "upstream unavailable")}
    if res["status"] in (401, 403):
        return {"ok": False, "status": "unauthorized", "http_status": res["status"], "error": "unauthorized"}
    if res["status"] != 200:
        return {"ok": False, "status": "upstream_error", "http_status": res["status"], "error": api_message(res)}
    data = res["data"] if isinstance(res.get("data"), dict) else {}
    review = data.get("review") if isinstance(data.get("review"), dict) else data
    return {"ok": True, "status": "executed", "http_status": 200, "review": redact_obj(review)}


def execute_approval_action(
    action: str,
    payload: Dict[str, Any],
    credential: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    if action == "quantcode_pr_review":
        files = _sanitize_review_files(payload.get("files"))
        review = review_pr(files, credential)
        if not review.get("ok"):
            return {
                "ok": False,
                "status": review.get("status", "failed"),
                "error": review.get("error", "review failed"),
                "auto_merge": False,
                "merged": False,
                "run_id": payload.get("run_id"),
            }
        approval_payload = {
            "reviewed": True,
            "review": review.get("review"),
            "merged": False,
            "auto_merge": False,
            "note": "Read-only PR review recorded. Quanty never merges PRs automatically.",
        }
        store = get_store()
        run_id = payload.get("run_id")
        if run_id:
            run = store.get_run(str(run_id))
            if run is not None:
                run["review"] = review.get("review")
                run["audit_review"] = approval_payload
                run["risk"] = _compute_risk(str(run.get("status") or ""), review.get("review"), run.get("changed_files"))
                run["updated_at"] = now_iso()
                store.save_run(run)
        out: Dict[str, Any] = {"ok": True, "status": "approved", "executed": True, "run_id": run_id}
        out.update(approval_payload)
        return out
    if action in ("quantcode_pr_merge", "repo_write", "quantcode_repo_write"):
        return {
            "ok": True,
            "status": "approved",
            "executed": False,
            "auto_merge": False,
            "merged": False,
            "prepared": True,
            "run_id": payload.get("run_id"),
            "note": (
                "Human approval recorded. Quanty never auto-merges PRs or writes repositories; "
                "complete the merge or write manually in QuantGit."
            ),
        }
    return {
        "ok": True,
        "status": "approved",
        "executed": False,
        "auto_merge": False,
        "merged": False,
        "prepared": True,
        "note": "Approval recorded; no automatic side effect was performed.",
    }


def op_approve(
    approval_id: str,
    actor: str,
    credential: Optional[Dict[str, Any]],
    store: Optional[BridgeStore] = None,
) -> Dict[str, Any]:
    target_store = store or get_store()
    return target_store.approve_and_execute(approval_id, actor=actor, credential=credential)


def op_reject(approval_id: str, actor: str, store: Optional[BridgeStore] = None) -> Dict[str, Any]:
    target_store = store or get_store()
    return target_store.reject_approval(approval_id, actor=actor)


def _forward_run_steer(run_id: str, instruction: str, credential: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not run_id or not credential:
        return {"attempted": False}
    url = f"{base_url()}/v1/quantcode/runs/{urllib.parse.quote(str(run_id), safe='')}/steer"
    res = http_json(
        "POST",
        url,
        headers=_credential_headers(credential),
        json_body={"instruction": instruction},
        timeout=8.0,
    )
    if res.get("status") is None:
        return {
            "attempted": True,
            "ok": False,
            "status": None,
            "error": redact_text(res.get("error") or "upstream unavailable"),
        }
    if res["status"] in (200, 201, 202):
        return {"attempted": True, "ok": True, "status": res["status"]}
    return {
        "attempted": True,
        "ok": False,
        "status": res["status"],
        "error": api_message(res),
    }


def op_steer(
    approval_id: str,
    instruction: Any,
    actor: str,
    credential: Optional[Dict[str, Any]] = None,
    store: Optional[BridgeStore] = None,
) -> Dict[str, Any]:
    target_store = store or get_store()
    result = target_store.steer_approval(approval_id, instruction, actor=actor)
    if not result.get("ok"):
        return result
    approval = dict(result.get("approval") or {})
    run_id = str(approval.get("run_id") or "")
    upstream = _forward_run_steer(run_id, str(result.get("instruction") or ""), credential)
    result["upstream"] = upstream
    approval["steer"] = {
        "instruction": result.get("instruction"),
        "steered_at": result.get("steered_at"),
        "steered_by": result.get("steered_by"),
        "upstream": upstream,
    }
    result["approval"] = approval
    return result


def op_create_approval(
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
    store: Optional[BridgeStore] = None,
) -> Dict[str, Any]:
    target_store = store or get_store()
    return target_store.create_approval(
        kind=kind,
        action=action,
        title=title,
        summary=summary,
        risk=risk,
        payload=payload,
        evidence=evidence,
        run_id=run_id,
        pr_url=pr_url,
        actor=actor,
    )
