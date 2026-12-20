"""Tool schemas for the quantos-ecosystem plugin — what the model sees."""

QUANTOS_APPS = {
    "name": "quantos_apps",
    "description": (
        "List the QuantOS ecosystem directory: every Quantrinity app (QuantMail, QuantID, "
        "QuantGit, QuantZing, QuantCooks, QuantAdmin, Quanty API), its URL, what it does, "
        "how to sign in (one QuantID account) and the Quanty model tiers (Crust/Mantle/Core). "
        "Use when the user asks what apps exist, where to find an app, or how the ecosystem fits together."
    ),
    "parameters": {"type": "object", "properties": {}},
}

QUANTOS_QUANTGIT_REPOS = {
    "name": "quantos_quantgit_repos",
    "description": (
        "Search or list repositories on QuantGit (https://git.quantrinity.in, Gitea fork) via the "
        "real Gitea API GET /api/v1/repos/search. Returns repo names, descriptions, URLs, privacy and "
        "last-updated time. Read-only. Use for questions like 'list QuantGit repos' or 'find a repo'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Optional search text (repo name or description). Empty lists all visible repos.",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum repos to return (1-50). Default 10.",
                "minimum": 1,
                "maximum": 50,
            },
        },
    },
}

QUANTOS_QUANTGIT_ISSUES = {
    "name": "quantos_quantgit_issues",
    "description": (
        "List issues for a QuantGit repository via GET /api/v1/repos/{owner}/{repo}/issues. "
        "Read-only. Pull requests are excluded from the result. Returns issue numbers, titles, "
        "states, authors and links. Use for 'open issues in <repo>' or 'bugs on QuantGit'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "owner": {
                "type": "string",
                "description": "Repository owner or organization, e.g. 'quantadmin' or 'qg-smoketest'.",
            },
            "repo": {
                "type": "string",
                "description": "Repository name, e.g. 'Quant-Ecosystem' or 'quant-ecosystem-wip'.",
            },
            "state": {
                "type": "string",
                "enum": ["open", "closed", "all"],
                "description": "Issue state filter. Default 'open'.",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum issues to return (1-50). Default 10.",
                "minimum": 1,
                "maximum": 50,
            },
        },
        "required": ["owner", "repo"],
    },
}

QUANTOS_QUANTZING_FEED = {
    "name": "quantos_quantzing_feed",
    "description": (
        "Read the latest QuantZing posts via the public ATProto XRPC endpoint "
        "app.bsky.feed.getAuthorFeed on https://quantzing.quantrinity.in. Returns post text, "
        "author, timestamps and engagement counts. Read-only. Use for 'what's new on QuantZing'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "Maximum posts to return (1-50). Default 10.",
                "minimum": 1,
                "maximum": 50,
            },
            "actor": {
                "type": "string",
                "description": "Optional QuantZing handle/DID. Default 'quantrinity.quantzing.com'.",
            },
        },
    },
}

QUANTOS_QUANTMAIL_STATUS = {
    "name": "quantos_quantmail_status",
    "description": (
        "Check QuantMail health via GET https://api.quantmail.in/health (service status, version, "
        "aggregate counts and outbound queue). If a server-side QuantMail session token is configured, "
        "also verifies the authenticated account via /v1/auth/me. Does not read private inbox contents "
        "unless a token is configured; reports the gap and login link honestly when it cannot."
    ),
    "parameters": {"type": "object", "properties": {}},
}

QUANTOS_APP_STATUS = {
    "name": "quantos_app_status",
    "description": (
        "Check live HTTP status of all QuantOS apps in parallel (QuantMail, QuantID, QuantGit, "
        "QuantZing, QuantCooks, QuantAdmin, Quanty API) with a 5-second timeout each. Returns status "
        "codes, latency and one line per app. Use for 'are all apps up?' or 'is QuantGit down?'."
    ),
    "parameters": {"type": "object", "properties": {}},
}

_APPROVAL_ID = {
    "type": "string",
    "description": (
        "Single-use approval ticket id returned by a previous call. When provided, the approved action "
        "is executed exactly once. Leave empty to create a pending approval instead."
    ),
}

QUANTMAIL_LIST_MESSAGES = {
    "name": "quantmail_list_messages",
    "description": (
        "List messages in a QuantMail folder using the authenticated QuantMail session token "
        "(GET /v1/messages). Read-only. Returns senders, subjects, snippets and ids. Fails closed with "
        "status 'not_connected' when no QuantMail session token is configured."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "folder": {"type": "string", "description": "Folder name such as 'inbox' or 'sent'. Default 'inbox'."},
            "limit": {"type": "integer", "description": "Maximum messages (1-50). Default 10.", "minimum": 1, "maximum": 50},
            "query": {"type": "string", "description": "Optional search text."},
        },
    },
}

QUANTMAIL_READ_THREAD = {
    "name": "quantmail_read_thread",
    "description": "Read one QuantMail thread and its messages by thread id (GET /v1/threads/{id}). Read-only.",
    "parameters": {
        "type": "object",
        "properties": {
            "thread_id": {"type": "string", "description": "QuantMail thread id."},
            "limit": {"type": "integer", "description": "Maximum messages to return (1-100). Default 50.", "minimum": 1, "maximum": 100},
        },
        "required": ["thread_id"],
    },
}

QUANTMAIL_CREATE_DRAFT = {
    "name": "quantmail_create_draft",
    "description": (
        "Create a QuantMail draft (POST /v1/drafts). This is an outbound write: the first call only "
        "creates a pending approval ticket and returns status 'approval_required' with an approval_id. "
        "Call again with approval_id (or approve in the Quanty Decisions tab) to execute once."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "to": {"type": "string", "description": "Recipient email address(es), comma separated."},
            "cc": {"type": "string", "description": "Optional cc recipients."},
            "bcc": {"type": "string", "description": "Optional bcc recipients."},
            "subject": {"type": "string", "description": "Draft subject."},
            "body": {"type": "string", "description": "Draft body text."},
            "approval_id": _APPROVAL_ID,
        },
        "required": ["to", "subject"],
    },
}

QUANTMAIL_SEND_EMAIL = {
    "name": "quantmail_send_email",
    "description": (
        "Send an email through QuantMail (POST /v1/send). ALWAYS approval-gated: the first call never "
        "sends — it creates a pending single-use approval ticket and returns status 'approval_required'. "
        "Pass approval_id back (or approve the Decision Card) to send exactly once; replay returns 409."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "to": {"type": "string", "description": "Recipient email address(es), comma separated."},
            "cc": {"type": "string", "description": "Optional cc recipients."},
            "bcc": {"type": "string", "description": "Optional bcc recipients."},
            "subject": {"type": "string", "description": "Email subject."},
            "body": {"type": "string", "description": "Email body text."},
            "approval_id": _APPROVAL_ID,
        },
        "required": ["to", "subject"],
    },
}

QUANTMAIL_CALENDAR_LIST = {
    "name": "quantmail_calendar_list",
    "description": "List QuantMail calendar events (GET /v1/calendar/events). Read-only.",
    "parameters": {
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "description": "Maximum events (1-100). Default 20.", "minimum": 1, "maximum": 100},
            "start": {"type": "string", "description": "Optional ISO start bound."},
            "end": {"type": "string", "description": "Optional ISO end bound."},
        },
    },
}

QUANTGIT_LIST_PRS = {
    "name": "quantgit_list_prs",
    "description": "List pull requests for a QuantGit repository (GET /api/v1/repos/{owner}/{repo}/pulls). Read-only.",
    "parameters": {
        "type": "object",
        "properties": {
            "owner": {"type": "string", "description": "Repository owner."},
            "repo": {"type": "string", "description": "Repository name."},
            "state": {"type": "string", "enum": ["open", "closed", "all"], "description": "PR state filter. Default 'open'."},
            "limit": {"type": "integer", "description": "Maximum PRs (1-50). Default 10.", "minimum": 1, "maximum": 50},
        },
        "required": ["owner", "repo"],
    },
}

QUANTGIT_CREATE_ISSUE = {
    "name": "quantgit_create_issue",
    "description": (
        "Create an issue on QuantGit (POST /api/v1/repos/{owner}/{repo}/issues). ALWAYS approval-gated: "
        "the first call only creates a pending approval ticket; pass approval_id back or approve in the "
        "Quanty Decisions tab to create the issue exactly once."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "owner": {"type": "string", "description": "Repository owner."},
            "repo": {"type": "string", "description": "Repository name."},
            "title": {"type": "string", "description": "Issue title."},
            "body": {"type": "string", "description": "Issue body."},
            "labels": {"type": "array", "items": {"type": "string"}, "description": "Optional label names."},
            "approval_id": _APPROVAL_ID,
        },
        "required": ["owner", "repo", "title"],
    },
}

QUANTCOOKS_LIST_PROJECTS = {
    "name": "quantcooks_list_projects",
    "description": (
        "List QuantCooks creative projects via the configured QuantCooks API (GET /api/projects by default). "
        "If the live QuantCooks deployment does not expose a projects API, returns an honest "
        "'not_connected' status instead of fabricating data."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "description": "Maximum projects (1-50). Default 20.", "minimum": 1, "maximum": 50},
        },
    },
}

QUANTCOOKS_STUDIO_HEALTH = {
    "name": "quantcooks_studio_health",
    "description": (
        "Probe live QuantCooks studio health: GET / (web app) and GET /api/ai/shotlist (AI shotlist proxy) "
        "with short timeouts. Returns status codes, latency and an honest one-line status."
    ),
    "parameters": {"type": "object", "properties": {}},
}

QUANTZING_CREATE_DRAFT = {
    "name": "quantzing_create_draft",
    "description": (
        "Publish a QuantZing post draft via ATProto XRPC com.atproto.repo.createRecord. ALWAYS "
        "approval-gated: the first call only creates a pending approval ticket; pass approval_id back "
        "or approve in the Quanty Decisions tab to publish exactly once."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Post text (max 3000 characters)."},
            "reply_to": {"type": "string", "description": "Optional AT URI to reply to."},
            "repo": {"type": "string", "description": "Optional repo DID/handle; defaults to QUANTZING_DID or configured actor."},
            "approval_id": _APPROVAL_ID,
        },
        "required": ["text"],
    },
}
