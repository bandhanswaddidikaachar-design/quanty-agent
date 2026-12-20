"""quantcode-bridge plugin — registers the QuantCode bridge tools with Hermes."""

from __future__ import annotations

from . import quantcode_schemas as schemas, quantcode_tools as tools

_TOOLS = (
    ("quantcode_list_repos", schemas.QUANTCODE_LIST_REPOS, tools.quantcode_list_repos),
    ("quantcode_dispatch_task", schemas.QUANTCODE_DISPATCH_TASK, tools.quantcode_dispatch_task),
    ("quantcode_run_status", schemas.QUANTCODE_RUN_STATUS, tools.quantcode_run_status),
    ("quantcode_request_pr_review", schemas.QUANTCODE_REQUEST_PR_REVIEW, tools.quantcode_request_pr_review),
)


def register(ctx) -> None:
    """Wire schemas to handlers and register the quantcode toolset."""
    for name, schema, handler in _TOOLS:
        ctx.register_tool(
            name=name,
            toolset="quantcode",
            schema=schema,
            handler=handler,
            description=schema["description"],
        )
