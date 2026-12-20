# quantcode-bridge

Standalone Quanty plugin that puts **QuantCode** inside Quanty: read-only QuantGit/Gitea repository
access, QuantCode task dispatch, durable runs, and HMAC-signed single-use Decision Card approvals.
Quanty **never auto-merges PRs** and never writes repositories.

## Layout

```
quantcode-bridge/
├── plugin.yaml               name, label, provides_tools, optional_env
├── __init__.py               register(ctx) -> tools.register_tools(ctx)
├── quantcode_tools.py        agent tools (JSON responses, fail-closed)
├── quantcode_schemas.py      JSON schemas for the tools
├── bridge_core.py            HTTP client, SQLite store, Decision Cards, approval/steer lifecycle
├── dashboard/
│   ├── manifest.json         { "api": "plugin_api.py" }
│   └── plugin_api.py         FastAPI APIRouter (mounted at /api/plugins/quantcode-bridge/)
└── env.example               placeholder-only env template
```

## Tools

| Tool | Purpose |
| --- | --- |
| `quantcode_list_repos` | List QuantGit repositories visible to the configured/session credential. |
| `quantcode_dispatch_task` | Queue a QuantCode analysis task for a repository issue. |
| `quantcode_run_status` | Read a durable run + Decision Card (refreshes from QuantCode when reachable). |
| `quantcode_request_pr_review` | Open a read-only PR-review approval ticket, or execute it once with `approval_id`. |

## Dashboard routes

Mounted under `/api/plugins/quantcode-bridge/`. Every route **fails closed** with `401 {"error":"unauthorized"}`
unless the dashboard auth middleware populated a verified caller (`request.state.session`,
`token_authenticated`, or `hosted_http_authenticated`). Raw `x-quant-*` / `x-quant-tenant` /
`x-quant-owner` / `Authorization` headers are **never** trusted as identity.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/health` | Plugin health; reports whether a credential is configured (never the value). |
| GET | `/repos?q=&limit=` | List QuantGit repos. |
| GET | `/runs?limit=` | List durable runs with attached Decision Cards. |
| POST | `/runs` | Body `{repo, task, issue_number?}` — dispatch a QuantCode analysis run. |
| GET | `/runs/{run_id}` | Get a run (refreshes upstream) with Decision Card. |
| POST | `/runs/{run_id}/pr-review` | Body `{files?, pr_url?, pr_number?, merge_requested?}` — create an approval ticket (202). |
| GET | `/approvals?all=1&kind=` | List approvals (`pending` by default). |
| POST | `/approvals/{id}/approve` | Approve + execute once (read-only PR review; merge is only recorded). |
| POST | `/approvals/{id}/reject` | Reject a pending approval. |
| POST | `/approvals/{id}/steer` | Body `{instruction}` — steer a pending approval once. |

### Approval / steer lifecycle

- Approval ids are public signed ids `apr_<id>.<hmac-signature>`; invalid/tampered/unknown ids return **404**.
- Statuses: `pending` → `approved` / `failed` / `rejected` / `expired` / `steered`.
- `POST /approvals/{id}/approve|reject|steer` are **single-use**: once an approval leaves `pending`,
  any replay (including approve/reject after steer, or a second steer) returns **409**.
- `steer` requires a non-empty trimmed `instruction` (else **400**); a pending expired ticket returns **410**.
- `steer` records `status='steered'`, the instruction, `steered_at`, `steered_by`, a `result` JSON
  snapshot and an `approval_steered` audit row. When the approval has a `run_id` and a credential is
  available, the instruction is also forwarded best-effort to
  `POST {QUANTCODE_BASE_URL}/v1/quantcode/runs/{run_id}/steer` (`{instruction}`); the recorded steer
  succeeds even if the upstream run does not accept it. The response is structured:
  `{ok, status:"steered", approval_id, approval:{id,status,instruction,steered_at,steered_by,...}, instruction, run_id, upstream}`.
- Approvals expire after `QUANTCODE_APPROVAL_TTL_SECONDS` (default 900 s, clamped 30–86400).

## Configuration

Env files are read at request/startup time from (first match wins, env vars first):
`/etc/quanty/quantcode-bridge.env`, `/etc/quanty/quantos-ecosystem.env`,
`$HERMES_HOME/secrets/quantcode-bridge.env`. See `env.example`.

| Key | Description |
| --- | --- |
| `QUANTCODE_BASE_URL` | QuantCode/QuantDev base URL (default `http://127.0.0.1:3110`). |
| `QUANTCODE_PUBLIC_URL` | Public QuantGit base for links (default `https://git.quantrinity.in`). |
| `QUANTCODE_TOKEN` (or `QUANTCODE_GITEA_TOKEN`, `QUANTOS_GITEA_TOKEN`, `QUANTGIT_TOKEN`) | QuantGit/Gitea token; optional if the verified dashboard session provides one. |
| `QUANTCODE_APPROVAL_SIGNING_KEY` | Optional approval signing key material (defaults to a generated 0600 key file). |
| `QUANTCODE_BRIDGE_DATA_DIR` | Override the data directory. |
| `QUANTCODE_APPROVAL_TTL_SECONDS` | Approval ticket lifetime (default 900). |

Storage: `$QUANTCODE_BRIDGE_DATA_DIR` else `$HERMES_HOME/plugin-data/quantcode-bridge/` (0700) with
`state.sqlite` (0600, WAL) containing `approvals`, `runs`, `audit`, plus `signing.key` (0600).
Secret values are redacted from responses, audit details and error messages.
