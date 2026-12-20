"""QuantOS ecosystem tool handlers — real, read-only HTTP integrations.

Every handler returns a JSON string (success and error alike), never raises, and never
fabricates data. Configuration is read at call time from environment variables or
from ``/etc/quanty/quantos-ecosystem.env`` / ``$HERMES_HOME/secrets/quantos-ecosystem.env``.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from . import ecosystem_core as core
except ImportError:
    import importlib.util as _importlib_util
    import sys as _sys

    _CORE_NAME = "quantos_ecosystem_core"
    if "ecosystem_core" in _sys.modules:
        core = _sys.modules["ecosystem_core"]
    elif _CORE_NAME in _sys.modules:
        core = _sys.modules[_CORE_NAME]
    else:
        _spec = _importlib_util.spec_from_file_location(_CORE_NAME, Path(__file__).resolve().with_name("ecosystem_core.py"))
        if _spec is None or _spec.loader is None:
            raise ImportError("cannot load ecosystem_core.py")
        core = _importlib_util.module_from_spec(_spec)
        _sys.modules[_CORE_NAME] = core
        _spec.loader.exec_module(core)

USER_AGENT = "Quanty-Agent/quantos-ecosystem (+https://quanty.quantrinity.in)"
DEFAULT_QUANTGIT_URL = "https://git.quantrinity.in"
DEFAULT_QUANTZING_URL = "https://quantzing.quantrinity.in"
DEFAULT_QUANTZING_ACTOR = "quantrinity.quantzing.com"
DEFAULT_QUANTMAIL_API = "https://api.quantmail.in"
DEFAULT_QUANTMAIL_WEB = "https://quantmail.in"
DEFAULT_TIMEOUT = 8.0

APPS: List[Dict[str, str]] = [
    {
        "id": "quantmail",
        "name": "QuantMail",
        "url": "https://quantmail.in",
        "api_url": "https://api.quantmail.in",
        "what": "Email, calendar, people, files and search — the QuantOS inbox (Gmail/Outlook alternative).",
        "login": "QuantID (same QuantOS account)",
        "health_url": "https://quantmail.in",
    },
    {
        "id": "quantid",
        "name": "QuantID",
        "url": "https://id.quantmail.in",
        "what": "OpenID Connect identity provider embedded in QuantMail — one account signs in to every QuantOS app.",
        "login": "Issuer: https://id.quantmail.in/oidc",
        "health_url": "https://id.quantmail.in/oidc/.well-known/openid-configuration",
    },
    {
        "id": "quantgit",
        "name": "QuantGit",
        "url": "https://git.quantrinity.in",
        "api_url": "https://git.quantrinity.in/api/v1",
        "what": "Private Git hosting on a Gitea 28.4 fork — repositories, issues, pull requests, Actions CI and the Quant Code agent.",
        "login": "QuantID (invite-only; API tokens from Settings > Applications)",
        "health_url": "https://git.quantrinity.in/api/healthz",
    },
    {
        "id": "quantzing",
        "name": "QuantZing",
        "url": "https://quantzing.quantrinity.in",
        "what": "Sovereign social network on ATProto (Bluesky fork) — posts, feeds, Spaces and Android app.",
        "login": "QuantID (ATProto handle on the QuantZing PDS)",
        "health_url": "https://quantzing.quantrinity.in/health",
    },
    {
        "id": "quantcooks",
        "name": "QuantCooks",
        "url": "https://cooks.quantrinity.in",
        "what": "Browser video editor (ArtCraft/OpenCut line) with AI shotlists and editing help via the Quanty API.",
        "login": "QuantID",
        "health_url": "https://cooks.quantrinity.in",
    },
    {
        "id": "quantadmin",
        "name": "QuantAdmin",
        "url": "https://admin.quantrinity.in",
        "what": "Zero-trust ops console — four-eyes approvals, kill-switch and ecosystem administration.",
        "login": "QuantID / ops allowlist",
        "health_url": "https://admin.quantrinity.in",
    },
    {
        "id": "quanty-api",
        "name": "Quanty API",
        "url": "https://ai.quantrinity.in/v1",
        "api_url": "https://ai.quantrinity.in/v1",
        "what": "OpenAI-compatible AI gateway for the whole ecosystem; routes to the Quanty tiers Crust, Mantle and Core.",
        "login": "Quanty API key (qk_live_...) from Quanty settings",
        "health_url": "https://ai.quantrinity.in/v1/models",
    },
]

MODEL_TIERS = [
    {"tier": "Crust", "model": "quant-crust", "best_for": "fast, light tasks"},
    {"tier": "Mantle", "model": "quant-mantle", "best_for": "default balanced work"},
    {"tier": "Core", "model": "quant-core", "best_for": "deep reasoning and complex coding"},
]


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _err(message: str, **extra: Any) -> str:
    payload: Dict[str, Any] = {"ok": False, "error": message}
    payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


def _env_files() -> List[Path]:
    files = [Path("/etc/quanty/quantos-ecosystem.env")]
    hermes_home = os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")
    files.append(Path(hermes_home) / "secrets" / "quantos-ecosystem.env")
    return files


def _get(name: str, default: str = "") -> str:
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


def _clamp_int(value: Any, default: int, lo: int, hi: int) -> Optional[int]:
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, number))


def _request(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = DEFAULT_TIMEOUT,
    accept: str = "application/json",
) -> Dict[str, Any]:
    """Perform a GET; never raises. Returns status/data/text/error."""
    request_headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(url, headers=request_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read(2_000_000)
            status = response.status
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(60_000)
        except Exception:
            raw = b""
        status = exc.code
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return {"status": None, "data": None, "text": "", "error": f"{type(exc).__name__}: {reason}"}
    text = raw.decode("utf-8", "replace")
    data: Any = None
    try:
        data = json.loads(text)
    except ValueError:
        pass
    return {"status": status, "data": data, "text": text, "error": None}


def _api_message(res: Dict[str, Any]) -> str:
    data = res.get("data")
    if isinstance(data, dict):
        for key in ("message", "error", "detail"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return value[:300]
            if isinstance(value, dict) and isinstance(value.get("message"), str):
                return value["message"][:300]
    text = (res.get("text") or "").strip()
    return text[:300] if text else "no error body"


def _quantgit_headers() -> Dict[str, str]:
    token = _get("QUANTGIT_TOKEN")
    return {"Authorization": f"token {token}"} if token else {}


def quantos_apps(args: Dict[str, Any], **kwargs: Any) -> str:
    apps = []
    for app in APPS:
        apps.append({
            "id": app["id"],
            "name": app["name"],
            "url": app["url"],
            "api_url": app.get("api_url", ""),
            "what": app["what"],
            "login": app["login"],
        })
    return json.dumps({
        "ok": True,
        "ecosystem": "QuantOS",
        "account": {
            "provider": "QuantID",
            "issuer": "https://id.quantmail.in/oidc",
            "note": "One QuantID account (sign in from QuantMail) works across every QuantOS app.",
        },
        "apps": apps,
        "model_tiers": MODEL_TIERS,
    }, ensure_ascii=False)


def quantos_quantgit_repos(args: Dict[str, Any], **kwargs: Any) -> str:
    query = str(args.get("query") or "").strip()[:120]
    limit = _clamp_int(args.get("limit"), 10, 1, 50)
    if limit is None:
        return _err("limit must be an integer between 1 and 50")
    base = _get("QUANTOS_QUANTGIT_URL", DEFAULT_QUANTGIT_URL).rstrip("/")
    params = urllib.parse.urlencode({"q": query, "limit": limit, "sort": "updated", "order": "desc"})
    res = _request(f"{base}/api/v1/repos/search?{params}", headers=_quantgit_headers())
    if res["status"] is None:
        return _err(f"QuantGit unreachable: {res['error']}")
    if res["status"] != 200:
        return _err(
            f"QuantGit API returned HTTP {res['status']}: {_api_message(res)}",
            hint="QuantGit requires a token with read:repository scope (QUANTGIT_TOKEN).",
        )
    payload = res["data"] if isinstance(res["data"], dict) else {}
    items = payload.get("data") if isinstance(payload.get("data"), list) else []
    repos = []
    for item in items[:limit]:
        owner = item.get("owner") or {}
        repos.append({
            "full_name": item.get("full_name"),
            "name": item.get("name"),
            "owner": owner.get("login") or owner.get("username") or "",
            "description": item.get("description") or "",
            "url": item.get("html_url") or f"{base}/{item.get('full_name', '')}",
            "private": bool(item.get("private")),
            "default_branch": item.get("default_branch") or "",
            "language": item.get("language") or "",
            "stars": item.get("stars_count", 0),
            "updated_at": item.get("updated_at") or "",
        })
    result: Dict[str, Any] = {
        "ok": True,
        "source": f"{base}/api/v1/repos/search",
        "query": query,
        "count": len(repos),
        "repos": repos,
    }
    if not repos:
        if not _get("QUANTGIT_TOKEN"):
            result["note"] = "QUANTGIT_TOKEN is not configured; the Gitea API requires authentication."
        else:
            result["note"] = (
                "QuantGit returned 0 repos for this token. The token may lack read:repository scope "
                "or access to the private repositories (QuantGit is invite-only)."
            )
    return json.dumps(result, ensure_ascii=False)


def quantos_quantgit_issues(args: Dict[str, Any], **kwargs: Any) -> str:
    owner = str(args.get("owner") or "").strip().strip("/")
    repo = str(args.get("repo") or "").strip().strip("/")
    state = str(args.get("state") or "open").strip().lower()
    limit = _clamp_int(args.get("limit"), 10, 1, 50)
    if not owner or not repo:
        return _err("owner and repo are required (e.g. owner='quantadmin', repo='Quant-Ecosystem')")
    if "/" in owner or "/" in repo:
        return _err("owner and repo must be single path segments, not a full path")
    if state not in ("open", "closed", "all"):
        return _err("state must be one of: open, closed, all")
    if limit is None:
        return _err("limit must be an integer between 1 and 50")
    base = _get("QUANTOS_QUANTGIT_URL", DEFAULT_QUANTGIT_URL).rstrip("/")
    url = (
        f"{base}/api/v1/repos/{urllib.parse.quote(owner, safe='')}/"
        f"{urllib.parse.quote(repo, safe='')}/issues?"
        + urllib.parse.urlencode({"state": state, "limit": limit, "type": "issues"})
    )
    res = _request(url, headers=_quantgit_headers())
    if res["status"] is None:
        return _err(f"QuantGit unreachable: {res['error']}")
    if res["status"] != 200:
        return _err(
            f"QuantGit API returned HTTP {res['status']}: {_api_message(res)}",
            owner=owner,
            repo=repo,
            hint="Check owner/repo spelling and that QUANTGIT_TOKEN has read:issue + repo access.",
        )
    items = res["data"] if isinstance(res["data"], list) else []
    issues = []
    for item in items:
        if not isinstance(item, dict) or item.get("pull_request"):
            continue
        user = item.get("user") or {}
        labels = [lbl.get("name") for lbl in item.get("labels") or [] if isinstance(lbl, dict) and lbl.get("name")]
        issues.append({
            "number": item.get("number"),
            "title": item.get("title") or "",
            "state": item.get("state") or state,
            "author": user.get("login") or "",
            "labels": labels,
            "comments": item.get("comments", 0),
            "created_at": item.get("created_at") or "",
            "updated_at": item.get("updated_at") or "",
            "url": item.get("html_url") or "",
        })
    return json.dumps({
        "ok": True,
        "source": url.split("?")[0],
        "owner": owner,
        "repo": repo,
        "state": state,
        "count": len(issues),
        "issues": issues,
    }, ensure_ascii=False)


def quantos_quantzing_feed(args: Dict[str, Any], **kwargs: Any) -> str:
    limit = _clamp_int(args.get("limit"), 10, 1, 50)
    if limit is None:
        return _err("limit must be an integer between 1 and 50")
    actor = str(args.get("actor") or _get("QUANTOS_QUANTZING_ACTOR", DEFAULT_QUANTZING_ACTOR)).strip().lstrip("@")
    if not actor:
        return _err("actor must not be empty")
    base = _get("QUANTOS_QUANTZING_URL", DEFAULT_QUANTZING_URL).rstrip("/")
    url = (
        f"{base}/xrpc/app.bsky.feed.getAuthorFeed?"
        + urllib.parse.urlencode({"actor": actor, "limit": limit})
    )
    res = _request(url)
    if res["status"] is None:
        return _err(f"QuantZing unreachable: {res['error']}")
    if res["status"] != 200:
        return _err(
            f"QuantZing XRPC returned HTTP {res['status']}: {_api_message(res)}",
            actor=actor,
            hint="QuantZing may require authentication for this actor; public feed was attempted.",
        )
    payload = res["data"] if isinstance(res["data"], dict) else {}
    feed = payload.get("feed") if isinstance(payload.get("feed"), list) else []
    posts = []
    for item in feed[:limit]:
        post = item.get("post") if isinstance(item, dict) else {}
        post = post if isinstance(post, dict) else {}
        record = post.get("record") if isinstance(post.get("record"), dict) else {}
        author = post.get("author") if isinstance(post.get("author"), dict) else {}
        handle = author.get("handle") or actor
        posts.append({
            "author": handle,
            "display_name": author.get("displayName") or "",
            "text": record.get("text") or "",
            "created_at": record.get("createdAt") or post.get("indexedAt") or "",
            "indexed_at": post.get("indexedAt") or "",
            "likes": post.get("likeCount", 0),
            "replies": post.get("replyCount", 0),
            "reposts": post.get("repostCount", 0),
            "uri": post.get("uri") or "",
            "url": f"{base}/profile/{urllib.parse.quote(handle, safe='.')}",
        })
    return json.dumps({
        "ok": True,
        "source": f"{base}/xrpc/app.bsky.feed.getAuthorFeed",
        "actor": actor,
        "count": len(posts),
        "posts": posts,
    }, ensure_ascii=False)


def _mask_email(value: str) -> str:
    if not value or "@" not in value:
        return ""
    local, _, domain = value.partition("@")
    head = local[0] if local else ""
    return f"{head}***@{domain}"


def quantos_quantmail_status(args: Dict[str, Any], **kwargs: Any) -> str:
    base = _get("QUANTOS_QUANTMAIL_API_BASE", DEFAULT_QUANTMAIL_API).rstrip("/")
    web = _get("QUANTOS_QUANTMAIL_WEB", DEFAULT_QUANTMAIL_WEB).rstrip("/")
    res = _request(f"{base}/health", timeout=6.0)
    if res["status"] is None:
        return _err(f"QuantMail API unreachable: {res['error']}", login_url=web, health_url=f"{base}/health")
    if res["status"] != 200:
        return _err(
            f"QuantMail /health returned HTTP {res['status']}: {_api_message(res)}",
            login_url=web,
            health_url=f"{base}/health",
        )
    health = res["data"] if isinstance(res["data"], dict) else {}
    outbound = health.get("outbound") if isinstance(health.get("outbound"), dict) else {}
    direct_mx = outbound.get("directMx") if isinstance(outbound.get("directMx"), dict) else {}
    result: Dict[str, Any] = {
        "ok": True,
        "service": health.get("service") or "quant-mail",
        "status": health.get("status") or "unknown",
        "version": health.get("version") or "",
        "health_url": f"{base}/health",
        "checked_at": health.get("timestamp") or _now(),
        "stats": health.get("stats") or {},
        "outbound": {
            "retry_queue": outbound.get("retryQueue", 0),
            "direct_mx_mode": direct_mx.get("mode") or "",
            "direct_mx_active": bool(direct_mx.get("active")),
            "sent_today": direct_mx.get("sentToday", 0),
            "daily_cap": direct_mx.get("dailyCap", 0),
        },
        "login_url": web,
    }
    token = _get("QUANTMAIL_SESSION_TOKEN")
    if not token:
        result["inbox"] = {
            "available": False,
            "reason": (
                "No server-side QuantMail session token configured (QUANTMAIL_SESSION_TOKEN). "
                "Public /health exposes aggregate service stats only; private inbox/threads need "
                "a QuantMail login session (QuantID) or API key."
            ),
        }
    else:
        me = _request(f"{base}/v1/auth/me", headers={"Authorization": f"Bearer {token}"}, timeout=6.0)
        if me["status"] == 200 and isinstance(me["data"], dict):
            data = me["data"]
            user = data.get("user") if isinstance(data.get("user"), dict) else data
            result["inbox"] = {
                "available": True,
                "authenticated": True,
                "account": {
                    "name": user.get("displayName") or user.get("name") or "",
                    "handle": user.get("handle") or user.get("username") or "",
                    "email_masked": _mask_email(str(user.get("email") or "")),
                },
                "note": "Session token accepted; inbox contents are not requested by this status tool.",
            }
        else:
            result["inbox"] = {
                "available": False,
                "authenticated": False,
                "reason": (
                    f"QUANTMAIL_SESSION_TOKEN was rejected (HTTP {me['status']}: {_api_message(me)}). "
                    "Re-authenticate with QuantID."
                    if me["status"] is not None else f"QuantMail auth check failed: {me['error']}"
                ),
            }
    return json.dumps(result, ensure_ascii=False)


def _status_one(app: Dict[str, str]) -> Dict[str, Any]:
    url = app.get("health_url") or app["url"]
    headers: Dict[str, str] = {}
    api_key = ""
    if app["id"] == "quanty-api":
        api_key = _get("QUANTY_API_KEY")
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
    started = time.monotonic()
    res = _request(url, headers=headers, timeout=5.0, accept="*/*")
    latency_ms = round((time.monotonic() - started) * 1000)
    status = res["status"]
    up = status is not None and status < 500
    note = ""
    if res["error"]:
        note = res["error"]
    elif status in (401, 403):
        note = "reachable (auth required)"
        if app["id"] == "quanty-api" and not api_key:
            note = "reachable (auth required: Bearer qk_live_...)"
    elif status is not None and status >= 500:
        note = "server error"
    elif status is not None and status == 404:
        note = "route not found"
    return {
        "id": app["id"],
        "name": app["name"],
        "url": app["url"],
        "checked_url": url,
        "http_status": status,
        "up": bool(up),
        "latency_ms": latency_ms,
        "note": note,
    }


def quantos_app_status(args: Dict[str, Any], **kwargs: Any) -> str:
    results: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(APPS)) as pool:
        futures = {pool.submit(_status_one, app): app for app in APPS}
        for future in concurrent.futures.as_completed(futures):
            app = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:  # pragma: no cover - defensive
                results.append({
                    "id": app["id"],
                    "name": app["name"],
                    "url": app["url"],
                    "checked_url": app.get("health_url") or app["url"],
                    "http_status": None,
                    "up": False,
                    "latency_ms": 0,
                    "note": f"{type(exc).__name__}: {exc}",
                })
    order = {app["id"]: index for index, app in enumerate(APPS)}
    results.sort(key=lambda item: order.get(item["id"], 999))
    up_count = sum(1 for item in results if item["up"])
    return json.dumps({
        "ok": True,
        "all_up": up_count == len(results),
        "up": up_count,
        "total": len(results),
        "checked_at": _now(),
        "apps": results,
    }, ensure_ascii=False)


def _email_list(value: Any) -> Optional[List[str]]:
    if isinstance(value, list):
        raw_items = [str(item).strip() for item in value]
    else:
        raw_items = [part.strip() for part in str(value or "").split(",")]
    items = [item for item in raw_items if item]
    for item in items:
        if not core.re.fullmatch(r"[^\s@<>\"']+@[^\s@<>\"']+\.[^\s@<>\"']+", item):
            return None
    return items


def _record_ticket(action: str, kind: str, title: str, summary: str, risk: str, payload: Dict[str, Any], actor: str) -> str:
    connection_error = core.action_connection_error(action)
    if connection_error:
        return json.dumps(connection_error, ensure_ascii=False)
    store = core.get_store()
    ticket = store.create(
        kind=kind,
        action=action,
        title=title,
        summary=summary,
        risk=risk,
        payload=payload,
        actor=actor,
    )
    return json.dumps({
        "ok": True,
        "status": "approval_required",
        "approval_id": ticket["id"],
        "kind": kind,
        "action": action,
        "title": title,
        "summary": summary,
        "risk": risk,
        "expires_at": ticket["expires_at"],
        "next": "Approve in the Quanty Decisions tab, or call this tool again with approval_id to execute once.",
    }, ensure_ascii=False)


def _safe_error(status: str, message: str, **extra: Any) -> str:
    payload: Dict[str, Any] = {"ok": False, "status": status, "error": core.redact_text(message)}
    payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


def _mail_sender(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("email") or value.get("address") or value.get("name") or "")
    return str(value or "")


def _normalize_mail_message(item: Dict[str, Any]) -> Dict[str, Any]:
    to_value = item.get("to")
    if isinstance(to_value, list):
        to_list = [str(x.get("email") if isinstance(x, dict) else x) for x in to_value]
    else:
        to_list = [str(to_value)] if to_value else []
    return {
        "id": item.get("id") or item.get("messageId") or item.get("message_id") or "",
        "thread_id": item.get("threadId") or item.get("thread_id") or item.get("thread") or "",
        "from": _mail_sender(item.get("from") if item.get("from") is not None else item.get("sender")),
        "to": to_list,
        "subject": str(item.get("subject") or ""),
        "snippet": str(item.get("snippet") or item.get("preview") or item.get("text") or "")[:300],
        "date": item.get("date") or item.get("receivedAt") or item.get("createdAt") or item.get("timestamp") or "",
        "unread": bool(item.get("unread")) if "unread" in item else (not bool(item.get("read")) if "read" in item else None),
        "folder": item.get("folder") or item.get("label") or "",
        "labels": item.get("labels") if isinstance(item.get("labels"), list) else [],
    }


def _mail_guard() -> Optional[str]:
    if not core.quantmail_token():
        return json.dumps(core.not_connected(
            "QuantMail",
            "QuantMail session token not configured (QUANTMAIL_SESSION_TOKEN). Sign in with QuantID to use inbox, calendar and mail tools.",
        ), ensure_ascii=False)
    return None


def quantmail_list_messages(args: Dict[str, Any], **kwargs: Any) -> str:
    guard = _mail_guard()
    if guard:
        return guard
    folder = core.re.sub(r"[^A-Za-z0-9_.-]", "", str(args.get("folder") or "inbox"))[:40] or "inbox"
    limit = _clamp_int(args.get("limit"), 10, 1, 50)
    if limit is None:
        return _err("limit must be an integer between 1 and 50")
    query = str(args.get("query") or "").strip()[:200]
    params: Dict[str, Any] = {"folder": folder, "limit": limit}
    if query:
        params["q"] = query
    base = core.quantmail_base()
    url = f"{base}/v1/messages?{urllib.parse.urlencode(params)}"
    res = core.http_json("GET", url, headers={"Authorization": f"Bearer {core.quantmail_token()}"})
    if res["status"] is None:
        return _safe_error("upstream_unavailable", f"QuantMail unreachable: {res['error']}", service="QuantMail")
    if res["status"] in (401, 403):
        return _safe_error("unauthorized", "QuantMail rejected the configured session token", service="QuantMail", http_status=res["status"])
    if res["status"] != 200:
        return _safe_error("upstream_error", f"QuantMail API returned HTTP {res['status']}: {core.api_message(res)}", service="QuantMail", http_status=res["status"])
    data = res["data"]
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("messages") or data.get("items") or data.get("data")
    else:
        items = None
    if not isinstance(items, list):
        return _safe_error("unexpected_response", "QuantMail messages response did not contain a list", service="QuantMail")
    messages = [_normalize_mail_message(item) for item in items[:limit] if isinstance(item, dict)]
    return json.dumps({
        "ok": True,
        "service": "QuantMail",
        "source": f"{base}/v1/messages",
        "folder": folder,
        "query": query,
        "count": len(messages),
        "messages": messages,
    }, ensure_ascii=False)


def quantmail_read_thread(args: Dict[str, Any], **kwargs: Any) -> str:
    guard = _mail_guard()
    if guard:
        return guard
    thread_id = str(args.get("thread_id") or "").strip()
    if not core.re.fullmatch(r"[A-Za-z0-9._-]{1,128}", thread_id):
        return _err("thread_id is required and must be 1-128 URL-safe characters")
    limit = _clamp_int(args.get("limit"), 50, 1, 100)
    if limit is None:
        return _err("limit must be an integer between 1 and 100")
    base = core.quantmail_base()
    url = f"{base}/v1/threads/{urllib.parse.quote(thread_id, safe='')}"
    res = core.http_json("GET", url, headers={"Authorization": f"Bearer {core.quantmail_token()}"})
    if res["status"] is None:
        return _safe_error("upstream_unavailable", f"QuantMail unreachable: {res['error']}", service="QuantMail")
    if res["status"] in (401, 403):
        return _safe_error("unauthorized", "QuantMail rejected the configured session token", service="QuantMail", http_status=res["status"])
    if res["status"] == 404:
        return _safe_error("not_found", "QuantMail thread not found", service="QuantMail", http_status=404, thread_id=thread_id)
    if res["status"] != 200:
        return _safe_error("upstream_error", f"QuantMail API returned HTTP {res['status']}: {core.api_message(res)}", service="QuantMail", http_status=res["status"])
    data = res["data"]
    thread = data.get("thread") if isinstance(data, dict) and isinstance(data.get("thread"), dict) else (data if isinstance(data, dict) else {})
    raw_messages = None
    if isinstance(data, dict):
        raw_messages = data.get("messages")
        if raw_messages is None and isinstance(data.get("thread"), dict):
            raw_messages = data["thread"].get("messages")
    if isinstance(data, list):
        raw_messages = data
    if not isinstance(raw_messages, list):
        return _safe_error("unexpected_response", "QuantMail thread response did not contain messages", service="QuantMail")
    messages = [_normalize_mail_message(item) for item in raw_messages[:limit] if isinstance(item, dict)]
    return json.dumps({
        "ok": True,
        "service": "QuantMail",
        "source": f"{base}/v1/threads",
        "thread_id": thread_id,
        "subject": str(thread.get("subject") or "") if isinstance(thread, dict) else "",
        "count": len(messages),
        "messages": messages,
    }, ensure_ascii=False)


def quantmail_calendar_list(args: Dict[str, Any], **kwargs: Any) -> str:
    guard = _mail_guard()
    if guard:
        return guard
    limit = _clamp_int(args.get("limit"), 20, 1, 100)
    if limit is None:
        return _err("limit must be an integer between 1 and 100")
    params: Dict[str, Any] = {"limit": limit}
    for key in ("start", "end"):
        value = str(args.get(key) or "").strip()
        if value:
            params[key] = value[:64]
    base = core.quantmail_base()
    url = f"{base}/v1/calendar/events?{urllib.parse.urlencode(params)}"
    res = core.http_json("GET", url, headers={"Authorization": f"Bearer {core.quantmail_token()}"})
    if res["status"] is None:
        return _safe_error("upstream_unavailable", f"QuantMail unreachable: {res['error']}", service="QuantMail")
    if res["status"] in (401, 403):
        return _safe_error("unauthorized", "QuantMail rejected the configured session token", service="QuantMail", http_status=res["status"])
    if res["status"] != 200:
        return _safe_error("upstream_error", f"QuantMail API returned HTTP {res['status']}: {core.api_message(res)}", service="QuantMail", http_status=res["status"])
    data = res["data"]
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("events") or data.get("items") or data.get("data")
    else:
        items = None
    if not isinstance(items, list):
        return _safe_error("unexpected_response", "QuantMail calendar response did not contain events", service="QuantMail")
    events = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        events.append({
            "id": item.get("id") or "",
            "title": str(item.get("title") or item.get("summary") or ""),
            "start": item.get("start") or item.get("startsAt") or "",
            "end": item.get("end") or item.get("endsAt") or "",
            "location": str(item.get("location") or ""),
            "all_day": bool(item.get("allDay")) if "allDay" in item else bool(item.get("all_day")),
            "attendees": item.get("attendees") if isinstance(item.get("attendees"), list) else [],
            "url": item.get("url") or item.get("htmlLink") or "",
        })
    return json.dumps({
        "ok": True,
        "service": "QuantMail",
        "source": f"{base}/v1/calendar/events",
        "count": len(events),
        "events": events,
    }, ensure_ascii=False)


def quantmail_create_draft(args: Dict[str, Any], **kwargs: Any) -> str:
    actor = core.tool_actor(kwargs)
    approval_id = str(args.get("approval_id") or "").strip()
    if approval_id:
        result = core.get_store().approve_and_execute(approval_id, actor=actor, expected_action="quantmail_create_draft")
        return json.dumps(result, ensure_ascii=False)
    to = _email_list(args.get("to"))
    cc = _email_list(args.get("cc"))
    bcc = _email_list(args.get("bcc"))
    if not to:
        return _err("to must contain at least one valid email address")
    if cc is None or bcc is None:
        return _err("cc and bcc must contain valid email addresses")
    subject = str(args.get("subject") or "").strip()[:500]
    if not subject:
        return _err("subject is required")
    body = str(args.get("body") or "")
    if len(body) > 200_000:
        return _err("body is too large")
    payload: Dict[str, Any] = {"to": ", ".join(to), "subject": subject, "body": body}
    if cc:
        payload["cc"] = ", ".join(cc)
    if bcc:
        payload["bcc"] = ", ".join(bcc)
    return _record_ticket(
        "quantmail_create_draft",
        "quantmail_draft",
        f"Create QuantMail draft: {subject[:120]}",
        f"Create draft to {', '.join(to)} with subject '{subject[:120]}'.",
        "medium",
        payload,
        actor,
    )


def quantmail_send_email(args: Dict[str, Any], **kwargs: Any) -> str:
    actor = core.tool_actor(kwargs)
    approval_id = str(args.get("approval_id") or "").strip()
    if approval_id:
        result = core.get_store().approve_and_execute(approval_id, actor=actor, expected_action="quantmail_send_email")
        return json.dumps(result, ensure_ascii=False)
    to = _email_list(args.get("to"))
    cc = _email_list(args.get("cc"))
    bcc = _email_list(args.get("bcc"))
    if not to:
        return _err("to must contain at least one valid email address")
    if cc is None or bcc is None:
        return _err("cc and bcc must contain valid email addresses")
    subject = str(args.get("subject") or "").strip()[:500]
    if not subject:
        return _err("subject is required")
    body = str(args.get("body") or "")
    if len(body) > 200_000:
        return _err("body is too large")
    payload: Dict[str, Any] = {"to": ", ".join(to), "subject": subject, "body": body}
    if cc:
        payload["cc"] = ", ".join(cc)
    if bcc:
        payload["bcc"] = ", ".join(bcc)
    return _record_ticket(
        "quantmail_send_email",
        "quantmail_send",
        f"Send email: {subject[:120]}",
        f"Send email to {', '.join(to)} with subject '{subject[:120]}'. This performs an outbound send.",
        "high",
        payload,
        actor,
    )


def quantgit_list_prs(args: Dict[str, Any], **kwargs: Any) -> str:
    owner = str(args.get("owner") or "").strip().strip("/")
    repo = str(args.get("repo") or "").strip().strip("/")
    state = str(args.get("state") or "open").strip().lower()
    limit = _clamp_int(args.get("limit"), 10, 1, 50)
    if not owner or not repo:
        return _err("owner and repo are required")
    if "/" in owner or "/" in repo:
        return _err("owner and repo must be single path segments")
    if state not in ("open", "closed", "all"):
        return _err("state must be one of: open, closed, all")
    if limit is None:
        return _err("limit must be an integer between 1 and 50")
    token = core.quantgit_token()
    if not token:
        return json.dumps(core.not_connected(
            "QuantGit",
            "QuantGit token not configured (QUANTGIT_TOKEN).",
        ), ensure_ascii=False)
    base = core.quantgit_base()
    url = (
        f"{base}/api/v1/repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(repo, safe='')}/pulls?"
        + urllib.parse.urlencode({"state": state, "limit": limit, "type": "pulls"})
    )
    res = core.http_json("GET", url, headers={"Authorization": f"token {token}"})
    if res["status"] is None:
        return _safe_error("upstream_unavailable", f"QuantGit unreachable: {res['error']}", service="QuantGit")
    if res["status"] in (401, 403):
        return _safe_error("unauthorized", "QuantGit rejected the configured token", service="QuantGit", http_status=res["status"])
    if res["status"] != 200:
        return _safe_error("upstream_error", f"QuantGit API returned HTTP {res['status']}: {core.api_message(res)}", service="QuantGit", http_status=res["status"])
    items = res["data"] if isinstance(res["data"], list) else []
    prs = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        user = item.get("user") if isinstance(item.get("user"), dict) else {}
        head = item.get("head") if isinstance(item.get("head"), dict) else {}
        base_ref = item.get("base") if isinstance(item.get("base"), dict) else {}
        prs.append({
            "number": item.get("number"),
            "title": str(item.get("title") or ""),
            "state": str(item.get("state") or state),
            "author": user.get("login") or "",
            "head": head.get("ref") or head.get("label") or "",
            "base": base_ref.get("ref") or base_ref.get("label") or "",
            "merged": bool(item.get("merged")),
            "draft": bool(item.get("draft")),
            "created_at": item.get("created_at") or "",
            "updated_at": item.get("updated_at") or "",
            "url": item.get("html_url") or "",
        })
    return json.dumps({
        "ok": True,
        "service": "QuantGit",
        "source": f"{base}/api/v1/repos/{owner}/{repo}/pulls",
        "owner": owner,
        "repo": repo,
        "state": state,
        "count": len(prs),
        "pull_requests": prs,
    }, ensure_ascii=False)


def quantgit_create_issue(args: Dict[str, Any], **kwargs: Any) -> str:
    actor = core.tool_actor(kwargs)
    approval_id = str(args.get("approval_id") or "").strip()
    if approval_id:
        result = core.get_store().approve_and_execute(approval_id, actor=actor, expected_action="quantgit_create_issue")
        return json.dumps(result, ensure_ascii=False)
    owner = str(args.get("owner") or "").strip().strip("/")
    repo = str(args.get("repo") or "").strip().strip("/")
    if not owner or not repo or "/" in owner or "/" in repo:
        return _err("owner and repo are required single path segments")
    title = str(args.get("title") or "").strip()[:300]
    if not title:
        return _err("title is required")
    body = str(args.get("body") or "")
    if len(body) > 100_000:
        return _err("body is too large")
    labels = args.get("labels")
    if isinstance(labels, list):
        labels = [str(label).strip()[:60] for label in labels if str(label).strip()][:20]
    else:
        labels = []
    payload: Dict[str, Any] = {"owner": owner, "repo": repo, "title": title, "body": body}
    if labels:
        payload["labels"] = labels
    return _record_ticket(
        "quantgit_create_issue",
        "quantgit_issue",
        f"Create QuantGit issue in {owner}/{repo}: {title[:120]}",
        f"Create issue '{title[:120]}' in {owner}/{repo}. This writes to the repository issue tracker.",
        "medium",
        payload,
        actor,
    )


def quantcooks_list_projects(args: Dict[str, Any], **kwargs: Any) -> str:
    limit = _clamp_int(args.get("limit"), 20, 1, 50)
    if limit is None:
        return _err("limit must be an integer between 1 and 50")
    base = core.quantcooks_base()
    path = core.get_config("QUANTCOOKS_PROJECTS_PATH", "/api/projects")
    if not path.startswith("/"):
        path = "/" + path
    headers: Dict[str, str] = {}
    token = core.get_config("QUANTCOOKS_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    res = core.http_json("GET", f"{base}{path}", headers=headers, timeout=6.0)
    if res["status"] is None:
        return _safe_error("upstream_unavailable", f"QuantCooks unreachable: {res['error']}", service="QuantCooks")
    if res["status"] == 404:
        return json.dumps(core.not_connected(
            "QuantCooks",
            f"QuantCooks has no project API at {path}",
            http_status=404,
            service_url=base,
            hint="The live QuantCooks web app exposes /api/ai/shotlist; use quantcooks_studio_health for live health.",
        ), ensure_ascii=False)
    if res["status"] in (401, 403):
        return _safe_error("unauthorized", "QuantCooks rejected the configured token", service="QuantCooks", http_status=res["status"])
    if res["status"] != 200:
        return _safe_error("upstream_error", f"QuantCooks API returned HTTP {res['status']}: {core.api_message(res)}", service="QuantCooks", http_status=res["status"])
    data = res["data"]
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("projects") or data.get("items") or data.get("data")
    else:
        items = None
    if not isinstance(items, list):
        return _safe_error("unexpected_response", "QuantCooks projects response did not contain a list", service="QuantCooks")
    projects = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        projects.append({
            "id": item.get("id") or "",
            "name": str(item.get("name") or item.get("title") or ""),
            "updated_at": item.get("updatedAt") or item.get("updated_at") or "",
            "created_at": item.get("createdAt") or item.get("created_at") or "",
            "status": item.get("status") or "",
            "url": item.get("url") or "",
        })
    return json.dumps({
        "ok": True,
        "service": "QuantCooks",
        "source": f"{base}{path}",
        "count": len(projects),
        "projects": projects,
    }, ensure_ascii=False)


def quantcooks_studio_health(args: Dict[str, Any], **kwargs: Any) -> str:
    base = core.quantcooks_base()
    checks: Dict[str, Any] = {}
    for key, url, accept in (
        ("web", f"{base}/", "text/html"),
        ("ai_shotlist", f"{base}/api/ai/shotlist", "application/json"),
    ):
        res = core.http_json("GET", url, timeout=5.0, accept=accept)
        status = res.get("status")
        checks[key] = {
            "url": url,
            "http_status": status,
            "latency_ms": res.get("latency_ms", 0),
            "up": bool(status is not None and status < 500),
            "error": res.get("error"),
        }
    up = all(check["up"] for check in checks.values())
    return json.dumps({
        "ok": True,
        "service": "QuantCooks",
        "status": "up" if up else "degraded",
        "up": up,
        "checked_at": _now(),
        "checks": checks,
    }, ensure_ascii=False)


def quantzing_create_draft(args: Dict[str, Any], **kwargs: Any) -> str:
    actor = core.tool_actor(kwargs)
    approval_id = str(args.get("approval_id") or "").strip()
    if approval_id:
        result = core.get_store().approve_and_execute(approval_id, actor=actor, expected_action="quantzing_create_draft")
        return json.dumps(result, ensure_ascii=False)
    text = str(args.get("text") or "").strip()
    if not text:
        return _err("text is required")
    if len(text) > 3000:
        return _err("text must be 3000 characters or fewer")
    reply_to = str(args.get("reply_to") or "").strip()[:500]
    repo = str(args.get("repo") or "").strip()[:200]
    payload: Dict[str, Any] = {"text": text}
    if reply_to:
        payload["reply_to"] = reply_to
    if repo:
        payload["repo"] = repo
    excerpt = text[:120] + ("..." if len(text) > 120 else "")
    return _record_ticket(
        "quantzing_create_draft",
        "quantzing_post",
        f"Publish QuantZing post: {excerpt}",
        f"Publish a QuantZing post ({len(text)} chars): {excerpt}",
        "medium",
        payload,
        actor,
    )

