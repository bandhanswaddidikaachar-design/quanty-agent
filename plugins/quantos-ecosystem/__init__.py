"""QuantOS ecosystem plugin — registers the quantos_* and ecosystem write tools with Hermes."""

from __future__ import annotations

from . import ecosystem_schemas as schemas, ecosystem_tools as tools

_TOOLS = (
    ("quantos_apps", schemas.QUANTOS_APPS, tools.quantos_apps),
    ("quantos_quantgit_repos", schemas.QUANTOS_QUANTGIT_REPOS, tools.quantos_quantgit_repos),
    ("quantos_quantgit_issues", schemas.QUANTOS_QUANTGIT_ISSUES, tools.quantos_quantgit_issues),
    ("quantos_quantzing_feed", schemas.QUANTOS_QUANTZING_FEED, tools.quantos_quantzing_feed),
    ("quantos_quantmail_status", schemas.QUANTOS_QUANTMAIL_STATUS, tools.quantos_quantmail_status),
    ("quantos_app_status", schemas.QUANTOS_APP_STATUS, tools.quantos_app_status),
    ("quantmail_list_messages", schemas.QUANTMAIL_LIST_MESSAGES, tools.quantmail_list_messages),
    ("quantmail_read_thread", schemas.QUANTMAIL_READ_THREAD, tools.quantmail_read_thread),
    ("quantmail_create_draft", schemas.QUANTMAIL_CREATE_DRAFT, tools.quantmail_create_draft),
    ("quantmail_send_email", schemas.QUANTMAIL_SEND_EMAIL, tools.quantmail_send_email),
    ("quantmail_calendar_list", schemas.QUANTMAIL_CALENDAR_LIST, tools.quantmail_calendar_list),
    ("quantgit_list_prs", schemas.QUANTGIT_LIST_PRS, tools.quantgit_list_prs),
    ("quantgit_create_issue", schemas.QUANTGIT_CREATE_ISSUE, tools.quantgit_create_issue),
    ("quantcooks_list_projects", schemas.QUANTCOOKS_LIST_PROJECTS, tools.quantcooks_list_projects),
    ("quantcooks_studio_health", schemas.QUANTCOOKS_STUDIO_HEALTH, tools.quantcooks_studio_health),
    ("quantzing_create_draft", schemas.QUANTZING_CREATE_DRAFT, tools.quantzing_create_draft),
)


def register(ctx) -> None:
    """Wire schemas to handlers and register the quantos toolset."""
    for name, schema, handler in _TOOLS:
        ctx.register_tool(
            name=name,
            toolset="quantos",
            schema=schema,
            handler=handler,
            description=schema["description"],
        )
