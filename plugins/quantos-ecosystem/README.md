# quantos-ecosystem

QuantOS ecosystem connector for Quanty: read-only service tools, approval-gated outbound writes,
and authenticated same-origin proxy routes to the loopback `quant-ai` engine (Notebooks, FreeFall,
Model Council).

## Layout

```
quantos-ecosystem/
├── plugin.yaml               name, label, provides_tools, optional_env
├── __init__.py               register(ctx) -> tools.register_tools(ctx)
├── ecosystem_tools.py        agent tools (JSON responses, never raises/leaks secrets)
├── ecosystem_schemas.py      JSON schemas for the tools
├── ecosystem_core.py         config, HTTP transport, SQLite approval store, engine token minting
├── dashboard/
│   ├── manifest.json         { "api": "plugin_api.py" }
│   └── plugin_api.py         FastAPI APIRouter (mounted at /api/plugins/quantos-ecosystem/)
└── env.example               placeholder-only env template
```

## Tools

- Directory/status: `quantos_apps`, `quantos_app_status`, `quantos_quantmail_status`,
  `quantcooks_studio_health`.
- Read-only ecosystem: `quantos_quantgit_repos`, `quantos_quantgit_issues`,
  `quantos_quantzing_feed`, `quantmail_list_messages`, `quantmail_read_thread`,
  `quantmail_calendar_list`, `quantgit_list_prs`, `quantcooks_list_projects`.
- Approval-gated writes (single-use HMAC tickets): `quantmail_send_email`,
  `quantmail_create_draft`, `quantgit_create_issue`, `quantzing_create_draft`.

## Dashboard routes

Mounted under `/api/plugins/quantos-ecosystem/`. All routes **fail closed** with
`401 {"error":"unauthorized"}` unless the dashboard auth middleware populated a verified caller
(`request.state.session`, `token_authenticated`, or `hosted_http_authenticated`). Raw client
headers (`x-quant-*`, `x-quant-tenant`, `x-quant-owner`, `Authorization`) are never accepted as
identity.

### Connections + approvals

| Method | Path | Description |
| --- | --- | --- |
| GET | `/connections` | Live health probe of QuantMail, QuantGit, QuantCooks, QuantZing, Quanty. |
| GET | `/approvals?all=1&kind=` | List approvals (`pending` by default). |
| POST | `/approvals/{id}/approve` | Execute a pending approval once. |
| POST | `/approvals/{id}/reject` | Reject a pending approval. |
| POST | `/approvals/{id}/steer` | Body `{instruction}` — steer a pending approval once. |

Approval ids are `apr_<id>.<hmac-signature>`; unknown/tampered ids → **404**, non-empty trimmed
`instruction` required → **400**, non-pending → **409**, expired pending → **410**. `steer` records
`status='steered'`, `steered_at`, `steered_by`, `result` JSON and an `approval_steered` audit row,
and returns `{ok, status:"steered", approval_id, approval:{id,status,instruction,...}, instruction}`.
Steer/approve/reject are single-use: repeat calls and approve/reject after steer return **409**.

### `quant-ai` engine proxies

Proxied to loopback `{QUANT_AI_ENGINE_URL}` (default `http://127.0.0.1:9130`) with a server-minted
HS256 session token. Each request authenticates the dashboard caller, derives
`tenantId="quanty"` and `ownerId` = the verified user's email (or `user_id`) **server-side**, and
signs `base64url(JSON {tenantId,ownerId,iat,exp}) + "." + base64url(HMAC-SHA256(secret,payloadB64))`
(12 h TTL, unpadded base64url). The secret is read lazily from `QUANT_MUSE_SESSION_SECRET` or
`/etc/quanty/quant-ai-engine.env`. If no secret is configured the route returns
**503 `{"error":"engine not configured"}`** (fail-closed). Tokens are never echoed in responses,
logs or error messages.

| Method | Proxy route (`/api/plugins/quantos-ecosystem/...`) | Upstream (`quant-ai`) |
| --- | --- | --- |
| GET / POST | `/notebooks` | `/v1/knowledge/notebooks` |
| GET / POST / PUT / DELETE | `/notebooks/{path:path}` | `/v1/knowledge/notebooks/{path}` |
| GET / POST | `/freefall/runs` | `/v1/freefall/runs` |
| GET | `/freefall/runs/{id}` | `/v1/freefall/runs/{id}` |
| GET (SSE) | `/freefall/runs/{id}/events` | `/v1/freefall/runs/{id}/events?token=...` |
| GET | `/freefall/runs/{id}/blackbox` | `/v1/freefall/runs/{id}/blackbox` |
| POST | `/freefall/runs/{id}/pause\|resume\|steer\|ripcord` | same `/v1/freefall/...` path |
| POST | `/freefall/tickets/issue`, `/freefall/tickets/consume` | `/v1/freefall/tickets/...` |
| GET | `/freefall/health` | `/health` |
| POST | `/council/deliberate` | `/v1/council/deliberate` |

Query strings and JSON bodies are forwarded (client `token` query params are stripped).
JSON requests use a 30 s upstream timeout and return the upstream status/JSON. The `/events` route
streams `text/event-stream` bytes through a `StreamingResponse`, passes the minted token upstream as
`?token=` (EventSource cannot set headers, also sends `Authorization: Bearer`), and closes the
upstream connection on completion/disconnect. Route ordering keeps `/freefall/runs/{id}/events` and
`/notebooks/{path:path}` from colliding with other handlers.

## Configuration

Env files are read lazily at request/startup time (env vars first):
`/etc/quanty/quantos-ecosystem.env`, `/etc/quanty/quant-ai-engine.env`,
`$HERMES_HOME/secrets/quantos-ecosystem.env`. See `env.example`.

| Key | Description |
| --- | --- |
| `QUANT_AI_ENGINE_URL` | Loopback quant-ai engine (default `http://127.0.0.1:9130`). |
| `QUANT_MUSE_SESSION_SECRET` | Shared HS256 session secret minted into `/etc/quanty/quant-ai-engine.env` (0600) by the engine provisioning. |
| `QUANTCOOKS_URL`, `QUANTZING_URL`, `QUANTMAIL_URL`, `QUANTY_URL` | Service URLs (defaults `https://cooks.quantrinity.in`, `https://quantzing.quantrinity.in`, `https://api.quantmail.in`, `https://quanty.quantrinity.in`). |
| `QUANTOS_QUANTGIT_URL` / `QUANTGIT_TOKEN` | QuantGit base + token. |
| `QUANTMAIL_SESSION_TOKEN` / `QUANTMAIL_API_TOKEN` | QuantMail bearer session token. |
| `QUANTZING_ACCESS_TOKEN` / `QUANTZING_TOKEN` | QuantZing ATProto session token. |
| `QUANTCOOKS_TOKEN`, `QUANTY_API_KEY` | Optional QuantCooks/Quanty API keys. |
| `QUANTOS_APPROVAL_SIGNING_KEY` | Optional approval signing key material. |
| `QUANTOS_ECOSYSTEM_DATA_DIR` | Override data directory. |
| `QUANTOS_APPROVAL_TTL_SECONDS` | Approval ticket lifetime (default 900). |

Storage: `$QUANTOS_ECOSYSTEM_DATA_DIR` else `$HERMES_HOME/plugin-data/quantos-ecosystem/` (0700)
with `state.sqlite` (0600, WAL) containing `approvals` and `audit`, plus `signing.key` (0600).
