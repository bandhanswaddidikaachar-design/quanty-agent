"""Tool schemas for the quantcode-bridge plugin."""

QUANTCODE_LIST_REPOS = {
    "name": "quantcode_list_repos",
    "description": (
        "List QuantGit repositories visible to the authenticated user for QuantCode. Calls the real "
        "Gitea API GET /api/v1/user/repos using the verified dashboard session, Gitea session cookie, "
        "or configured server credential; fails closed with unauthorized when no credential exists. "
        "Never trusts raw identity headers."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Optional filter over repo name/description."},
            "limit": {"type": "integer", "description": "Maximum repos (1-100). Default 20.", "minimum": 1, "maximum": 100},
        },
    },
}

QUANTCODE_DISPATCH_TASK = {
    "name": "quantcode_dispatch_task",
    "description": (
        "Dispatch a read-only QuantCode analysis task on a QuantGit repository via quant-dev "
        "POST /quantcode/api/dispatch (X-QuantCode-Request: analyze). Requires an authenticated "
        "QuantID/Gitea session or configured server credential; fails closed otherwise. Returns the "
        "mapped run with id, status, repo, task and an Infinitary Decision Card payload."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "repo": {"type": "string", "description": "Repository full name owner/name."},
            "task": {"type": "string", "description": "Coding/analysis instruction for QuantCode."},
            "issue_number": {
                "type": "integer",
                "description": "QuantGit issue number the analysis targets. Default 1 when omitted.",
                "minimum": 1,
                "maximum": 1000000,
            },
        },
        "required": ["repo", "task"],
    },
}

QUANTCODE_RUN_STATUS = {
    "name": "quantcode_run_status",
    "description": (
        "Get the live status of a QuantCode run and its Infinitary Decision Card payload: branch, "
        "changed_files, test_summary, diff_url, risk level and review. Polls quant-dev "
        "GET /quantcode/api/status or GET /v1/quantcode/runs/{id}."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "run_id": {"type": "string", "description": "Run id returned by quantcode_dispatch_task."},
        },
        "required": ["run_id"],
    },
}

QUANTCODE_REQUEST_PR_REVIEW = {
    "name": "quantcode_request_pr_review",
    "description": (
        "Create a pending single-use Decision Card approval for a PR review or prepared manual merge "
        "on a QuantCode run. Quanty NEVER auto-merges PRs: approval only triggers a read-only "
        "quant-dev POST /v1/review/pr request (or records manual merge approval, executed=false). "
        "Pass approval_id back to execute once; replay returns 409 and expired tickets return 410."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "run_id": {"type": "string", "description": "QuantCode run id."},
            "approval_id": {"type": "string", "description": "Optional approval ticket id to execute once."},
            "pr_url": {"type": "string", "description": "Optional QuantGit PR URL."},
            "pr_number": {"type": "integer", "description": "Optional PR number."},
            "merge_requested": {
                "type": "boolean",
                "description": "Record an explicit manual merge approval only (never auto-merges).",
            },
            "files": {
                "type": "array",
                "description": "Optional diff files [{file, addedLines:[{line, content}]}] for the read-only review.",
                "items": {"type": "object"},
            },
        },
        "required": ["run_id"],
    },
}
