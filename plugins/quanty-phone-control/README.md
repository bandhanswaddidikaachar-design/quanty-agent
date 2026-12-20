# quanty-phone-control (Host 1 command queue)

Host 1 (`quanty-agent`) plugin that pairs Quanty Android phones, queues phone-control commands in a
durable SQLite store, gates destructive actions behind real HMAC-SHA256 single-use approval tickets,
and records a redacted audit trail. The phone never runs the agent: the Android app's background
relay worker (`QuantyRelayWorker`) claims commands, executes them through `QuantyAccessibilityService`
(fail-closed allowlist + OTP/PIN/password handoff), and posts results back.

Mirrors the `hermes-mobile-app-connector` layout: `plugin.yaml` + `__init__.py` + `tools.py` +
`schemas.py` + `store.py`, with a FastAPI `dashboard/plugin_api.py` mounted at
`/api/plugins/quanty-phone-control/`.

## Layout

```
quanty-phone-control/
├── plugin.yaml               name, label, provides_tools (16), optional_env
├── __init__.py               register(ctx) -> tools.register_tools(ctx)
├── tools.py                  phone_* agent tools (JSON responses, 0-20s wait then pending)
├── schemas.py                JSON schemas for every tool
├── store.py                  SQLite queue + pairing + policy + approvals + tickets + audit
├── dashboard/
│   ├── manifest.json         { "api": "plugin_api.py" }
│   └── plugin_api.py         FastAPI APIRouter
├── tests/
│   └── test_quanty_phone_control.py
└── README.md
```

## Database, secret and env vars

- Data directory: `$QUANTY_PHONE_DATA_DIR`, else `$HERMES_HOME/plugin-data/quanty-phone-control`,
  else `~/.hermes/plugin-data/quanty-phone-control` (0700 dir).
- Durable DB: `<data dir>/queue.db` (WAL, 0600), tables: `devices`, `pairing_codes`, `requests`,
  `approvals`, `used_nonces`, `audit`, `meta`.
- Device tokens are stored only as SHA-256 hex (`token_hash`); pairing codes only as SHA-256 hex and
  are single-use + short-lived (default 300 s).
- Approval ticket secret: `QUANTY_PHONE_TICKET_SECRET` env, else generated 256-bit hex stored in
  `<data dir>/ticket_secret` with 0600 permissions. At pairing the device receives this value as
  `hmac_secret` so it can verify server-signed tickets locally (stored on-device via Android
  Keystore AES-256-GCM).
- `QUANTY_PHONE_TICKET_TTL` (default 300 seconds).

## Approval ticket contract (must match Android `QuantyTicketVerifier.kt`)

Canonical payload string (UTF-8, exact, pipe-delimited, no spaces):

```
ticketId|action|target|expiresAt|nonce
```

- `action` ∈ `phone_type_text`, `phone_open_url`, `phone_share`
- `target`:
  - `phone_type_text` → `type:<nodeId>:<sha256hex(text)>`
  - `phone_open_url` → `url:<trimmed url>`
  - `phone_share` → `share:sha256:<sha256hex(text)>`
- `expiresAt`: integer epoch seconds (`now + ttl`)
- `nonce`: random 16-byte hex (lowercase), single-use

Signature: `HMAC-SHA256(secret_utf8, canonical_utf8)` rendered as lowercase hex, compared in constant
time (`hmac.compare_digest` on the server, `MessageDigest.isEqual` on Android).

Wire format (sent to Android as `approvalTicket`):

```
qt1.<base64url_nopad(JSON payload)>.<hex signature>
```

Payload JSON: `{"ticketId":"tkt_...","action":"phone_type_text","target":"type:n1:<sha256>","expiresAt":1790000000,"nonce":"<32 hex>"}`

Error codes: `APPROVAL_REQUIRED` (missing ticket / bare approvalId), `TICKET_INVALID` (malformed,
bad signature, wrong action or target), `TICKET_EXPIRED`, `TICKET_REPLAYED` (HTTP 409 on the server
route / error in tool JSON). Nonces are consumed in `used_nonces` server-side when a ticket is
verified or an approval dispatches a command; Android also keeps a single-use nonce replay cache.

Destructive tools (`phone_type_text`, `phone_open_url`, `phone_share`) without `approval_ticket`
create a pending approval and enqueue **nothing**; approving it issues a fresh signed ticket and
queues the command. Use `POST /approvals/{approval_id}/approve` (or `/deny`).

## Dashboard routes

Mounted under `/api/plugins/quanty-phone-control/` (protected by the dashboard auth middleware).
Device execution routes additionally require `X-Quanty-Device-Token` (verified against the stored
token hash; 401 when missing, 403 when invalid).

| Method | Path | Purpose |
|---|---|---|
| GET | `/setup` | Plugin version/state/TTL/tool list |
| GET | `/devices` | `{devices:[...]}` (never exposes token, token hash or hmac secret) |
| GET | `/devices/{device_id}` | One device with policy |
| POST | `/pairing-code` | Mint short-lived one-time pairing code + `uri: quanty://pair?code=...` + `expires_in` |
| POST | `/pair` | Complete pairing `{code, name?, platform?, model?, capabilities?}` → one-time `device_token`, `device_id`, `hmac_secret`, default fail-closed `policy` |
| PUT | `/devices/{device_id}` | Register/update device info/capabilities |
| PUT | `/devices/{device_id}/policy` | Set `allowed_packages` (list) + options; enforced server-side (empty allowlist fails closed) |
| POST | `/devices/{device_id}/pending` | Device claims up to 4 queued commands under a 35 s lease (needs device token) |
| POST | `/devices/{device_id}/results/{request_id}` | Device posts `{result:{...}, lease?}` (needs device token) |
| GET | `/requests/{request_id}` | Request status/result |
| GET | `/audit?limit=100` | Redacted audit entries |
| GET | `/approvals?status=pending` | Approval requests |
| POST | `/approvals/{approval_id}/approve` | Approve + sign fresh ticket + enqueue command |
| POST | `/approvals/{approval_id}/deny` | Deny approval (nothing enqueued) |

## Agent tools (`quanty_phone` toolset)

`phone_devices`, `phone_list_apps`, `phone_open_app`, `phone_read_screen`, `phone_click_node`,
`phone_type_text`*, `phone_open_url`*, `phone_share`*, `phone_tap`, `phone_swipe`,
`phone_screenshot`, `phone_draw_guide_ink`, `phone_clear_guide_ink`, `phone_press_back`,
`phone_press_home`, `phone_press_recents`.

`*` = destructive, approval-ticket gated. Each tool enqueues a command and waits up to
`wait_seconds` (default 15, max 20); otherwise returns `{"ok":true,"status":"pending","request_id":...}`.
`phone_list_apps` and `phone_devices` are allowlist-exempt so the UI can discover packages; every
other tool requires a non-empty device allowlist, and `phone_open_app` requires the exact package to
be listed.

## Pairing (1-tap QR / deep link)

1. Dashboard/Agent 2 calls `POST /pairing-code` → gets `quanty://pair?code=<code>` and renders QR.
2. User scans/opens it on Android → `quanty://pair?code=...` → the app calls `POST /pair` (using its
   authenticated dashboard session, or native `QuantyControl.pairWithCode`) and then
   `QuantyControl.setPairing({baseUrl, deviceToken, deviceId, allowedPackages, hmacSecret})`.
3. `setPairing` encrypts token + hmac secret with Android Keystore AES-256-GCM, updates the
   fail-closed allowlist in the accessibility service, and schedules `QuantyRelayJobService`
   (periodic 15 min + immediate job) for background command polling.

## Deploy notes (Host 1)

- Place this folder at `~/.hermes/plugins/quanty-phone-control/` (or the bundled plugins dir used by
  Agent 8) and add to `config.yaml`:

  ```yaml
  plugins:
    enabled:
      - quanty-phone-control
  ```

- Set `QUANTY_PHONE_TICKET_SECRET` (long random string; optional — generated 0600 if unset) in the
  Host 1 environment. If you rotate it, re-pair devices (or push the new `hmac_secret` through pairing).
- Restart the gateway/dashboard after installing. Verify `GET /api/plugins/quanty-phone-control/setup`
  returns `state: ready`, then pair a device and set its policy allowlist before issuing commands.
- The dashboard API file is loaded standalone by Hermes; it loads `store.py`/`schemas.py`/`tools.py`
  from the plugin root by path (no package import required).

## Tests

```bash
C:\Python313\python.exe -m unittest discover -s plugins/quanty-phone-control/tests -v
# or with pytest installed:
python -m pytest -q plugins/quanty-phone-control/tests
```

Tests cover: pairing code one-time + hashed token, device token required/verified (401/403), queue
claim/lease/result flow (max 4, reclaim, lease mismatch), allowlist enforcement/fail-closed,
HMAC ticket issue/verify/replay/expired/invalid, approval-gated destructive tool creates approval
and no pending command until approved, and secret redaction in audit/devices/approvals. Route
functions are exercised directly (no ASGI server required).
