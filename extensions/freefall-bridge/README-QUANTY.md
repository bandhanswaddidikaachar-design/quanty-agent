# Quanty FreeFall Two-Brain Bridge

Integrates the MIT `walidboulanouar/freefall` protocol (commit
`67d375713405aab12cea4bc5eadab121d822af71`) as a Node ESM extension:

- `protocol/freefall-protocol.v1.json` — upstream wire contract (JSON Schema
  draft 2020-12, envelope, modes, media header, commands), plus upstream
  `protocol/README.md` and `LICENSE`.
- `src/router.mjs` — **Two-Brain router**:
  - Fast Decision Brain -> `quant-crust`
  - Planner Brain -> `quant-mantle`, escalating to `quant-core` for
    `complexity: "high"`, `stakes: "high"`, or `steps > 8`
  - Calls Bifrost OpenAI-compatible `POST {BIFROST_BASE_URL}/chat/completions`
    (default `http://127.0.0.1:8080/v1`; bearer from `BIFROST_VIRTUAL_KEY`).
- `src/modes.mjs` — 4 execution modes (`dry-run` default, `guide`, `background`,
  `drive`). Dry-run plans only (no sink calls), Guide never acts (only
  point/draw/ink/label/answer/say/wait/observe/assert), Background refuses
  focus-stealing/drive-only actions, destructive actions require Drive (plus an
  approval ticket upstream).
- `src/ripcord.mjs` — **Double-Escape Ripcord** hook: two Escape events within
  1000 ms trigger the kill switch once; `createRunRipcord` wires it to
  `policyClient.ripcord(runId, "double-escape")`.
- `src/policy-client.mjs` — client for Agent 4's live `/v1/freefall/*` routes:
  `createRun`, `getRun`, `issueTicket`, `consumeTicket`, `pause`, `resume`,
  `steer`, `ripcord`, `blackbox`. Base URL from `QUANT_AI_BASE_URL` (default
  `https://ai.quantrinity.in`), bearer from `QUANT_AI_TOKEN`.
  `executeWithPolicy` fails closed: Dry-Run executes nothing and consumes no
  ticket; risky/destructive actions need a server-issued HMAC ticket object
  (client booleans rejected) consumed via `POST /v1/freefall/tickets/consume`
  before the action runs. A consumed ticket replayed returns 409, expired 410,
  invalid/forged 403.
- `src/mcp-server.mjs` — `quanty-freefall` MCP stdio server (`bin`:
  `quanty-freefall`). Tools: `freefall_decide`, `freefall_plan`,
  `freefall_create_run`, `freefall_execute` (mode-gated + ticket-gated),
  `freefall_ripcord`, `freefall_run_status`. The model can never self-issue a
  ticket: tickets must be supplied from the human approval UI / policy gate.

## MCP wiring sample

```json
{
  "mcpServers": {
    "quanty-freefall": {
      "command": "node",
      "args": ["/opt/quanty-agent/extensions/freefall-bridge/src/mcp-server.mjs"],
      "env": {
        "BIFROST_BASE_URL": "http://127.0.0.1:8080/v1",
        "QUANT_AI_BASE_URL": "https://ai.quantrinity.in",
        "QUANT_AI_TOKEN": "<session token from QuantID>"
      }
    }
  }
}
```

## Tests

```bash
cd quanty-agent/extensions/freefall-bridge
node --test
```

23 tests use local mocked Bifrost and quant-ai HTTP servers and prove:
two-brain routing tiers (crust/mantle/core + auth + errors), mode gating
(Dry-Run no side effects, Guide no acting, Background refusal, Drive allowed),
Double-Escape Ripcord timing and policy call, HMAC-SHA256 ticket issuance /
single-use consume / replay 409 / tampered signature 403 / expired 410 /
missing-ticket fail-closed, and the MCP JSON-RPC surface (initialize,
tools/list, tools/call gating, ripcord).
