# Wave 48B Agent C3 — live mcpd wiring (Host 1)

Two shared MCP servers are registered in `/opt/quanty-mcpd/state/config.json` (127.0.0.1:11431):

```json
{
  "port": 11431,
  "servers": {
    "quanty-freefall": {
      "command": "/usr/bin/node",
      "args": ["/opt/quanty-mcpd/servers/freefall-bridge/src/mcp-server.mjs"],
      "env": {
        "QUANT_AI_BASE_URL": "http://127.0.0.1:9130",
        "BIFROST_BASE_URL": "http://127.0.0.1:8080/v1"
      },
      "idleMs": 300000
    },
    "quantos-status": {
      "command": "/usr/bin/node",
      "args": ["/opt/quanty-mcpd/servers/quantos-status/quantos-status-mcp.mjs"],
      "idleMs": 300000
    }
  }
}
```

- `quanty-freefall` is a copy of `extensions/freefall-bridge/` (`src/`, `protocol/`, `package.json`)
  under `/opt/quanty-mcpd/servers/freefall-bridge/`. Tools: `freefall_decide`, `freefall_plan`,
  `freefall_create_run`, `freefall_execute`, `freefall_ripcord`, `freefall_run_status`.
- `quantos-status` (`extensions/mcpd/quantos-status-mcp.mjs`) is a stdlib-only, read-only,
  no-filesystem, no-secret MCP server probing fixed public ecosystem health URLs plus loopback
  `quant-ai` / `mcpd` health. Tools: `quantos_status_overview`, `quantos_connections_status`,
  `quantos_mcpd_status`.
- Hermes `/home/ubuntu/.hermes/config.yaml` uses the real Hermes MCP schema (`url` → HTTP,
  `transport: http` → Streamable HTTP; raw client `type` is informational):

```yaml
mcp_servers:
  quanty-freefall:
    type: http
    transport: http
    url: "http://127.0.0.1:11431/servers/quanty-freefall/mcp"
  quantos-status:
    type: http
    transport: http
    url: "http://127.0.0.1:11431/servers/quantos-status/mcp"
```

Endpoints: `http://127.0.0.1:11431/servers/<name>/mcp` (streamable HTTP JSON-RPC 2.0; notifications
return 202; mcpd caches the initialize handshake and forwards requests). Loopback-only.

Verification (Host 1):

```bash
systemctl is-active quanty-mcpd
curl -sS http://127.0.0.1:11431/api/status
curl -sS -X POST http://127.0.0.1:11431/servers/quanty-freefall/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'
curl -sS -X POST http://127.0.0.1:11431/servers/quantos-status/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"quantos_mcpd_status","arguments":{}}}'
```

Backup + rollback for the Wave 48B C3 change: `/var/backups/wave48b-c3/20261220T215710Z/`
(contains `mcpd-config.json`, `hermes-config.yaml`, `quantos-ecosystem.env`, `ROLLBACK.txt`).

After any change to `/opt/quanty-mcpd/state/config.json`, restart only `quanty-mcpd`:
`sudo systemctl restart quanty-mcpd`.
