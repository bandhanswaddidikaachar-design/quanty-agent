"""Owner allowlist for Quanty dashboard sign-in.

Quanty runs single-owner: every identity a dashboard sign-in admits acts as the owner (same
chats, memory, agent and terminal). Restrict sign-in to an explicit allowlist of owner emails
from the ``QUANTY_ALLOWED_EMAILS`` environment variable (comma-separated, case-insensitive).
A missing or empty allowlist fails closed: every sign-in is refused.
"""
from __future__ import annotations

import os
from typing import Any, Iterable

ENV_VAR = "QUANTY_ALLOWED_EMAILS"
DENIED_MESSAGE = "This Quanty workspace is private to its owner."

_DENIED_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Private workspace \u2014 Quanty</title>
<style>
  html, body { height: 100%; margin: 0; }
  body { display: flex; align-items: center; justify-content: center; background: #0b0f14;
         color: #e6edf3; font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  main { max-width: 30rem; padding: 2rem; text-align: center; }
  h1 { font-size: 1.35rem; font-weight: 600; margin: 0 0 .75rem; letter-spacing: .01em; }
  p { margin: 0; color: #9fb0c0; }
</style>
</head>
<body>
<main>
  <h1>Quanty</h1>
  <p>This Quanty workspace is private to its owner.</p>
</main>
</body>
</html>
"""


def render_denied_html() -> str:
    """Static 403 body for a refused sign-in (no user-controlled content)."""
    return _DENIED_HTML


def allowed_emails() -> frozenset[str]:
    """Owner allowlist from ``QUANTY_ALLOWED_EMAILS`` (trimmed, lowercased). Empty = deny all."""
    raw = os.environ.get(ENV_VAR, "") or ""
    return frozenset(part.strip().lower() for part in raw.split(",") if part.strip())


def session_email(session: Any) -> str:
    """The identity to check for *session*: ``email``, else username-like claim fallbacks."""
    email = str(getattr(session, "email", "") or "").strip().lower()
    if email:
        return email
    for attr in ("preferred_username", "username"):
        value = str(getattr(session, attr, "") or "").strip().lower()
        if value:
            return value
    # Hermes' self-hosted provider maps preferred_username/username into display_name when the
    # ID token carries no email claim.
    display_name = str(getattr(session, "display_name", "") or "").strip().lower()
    return display_name if "@" in display_name else ""


def is_email_allowed(email: str, allowlist: Iterable[str] | None = None) -> bool:
    entries = frozenset(e.strip().lower() for e in allowlist if e and e.strip()) if allowlist is not None else allowed_emails()
    if not entries:
        return False
    return bool(email and email.strip().lower() in entries)


def is_session_allowed(session: Any, allowlist: Iterable[str] | None = None) -> bool:
    """True only when the allowlist is non-empty and the session identity is on it."""
    return is_email_allowed(session_email(session), allowlist)
