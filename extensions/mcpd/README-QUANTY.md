# Wiring Quanty MCP config to mcpd (127.0.0.1:11431)

Quanty routes **every shared MCP server** through the single loopback mcpd daemon on
Host 1, instead of letting each Hermes/Quanty session spawn its own copy.

- HTTP endpoint per server: `http://127.0.0.1:11431/servers/<name>/mcp`
- Streamable HTTP MCP (JSON-RPC over POST, `mcp-session-id: mcpd-shared`).
  Notifications return HTTP 202; requests return HTTP 200 JSON.
- Because mcpd binds `127.0.0.1` only, the Quanty agent process must run on Host 1
  (it does: `quanty-agent.service`). Remote clients must tunnel (SSH `-L 11431:127.0.0.1:11431`),
  never expose the port publicly.
- Idle children sleep after 5 minutes automatically; the first call after sleep pays
  the child start-up latency once.

## Hermes / Quanty `config.yaml` snippet (Agent 8 applies this; not modified by Agent 5)

```yaml
# /home/ubuntu/.hermes/config.yaml  (excerpt — merge into existing mcp servers block)
mcp_servers:
  filesystem:
    type: http
    url: http://127.0.0.1:11431/servers/filesystem/mcp
  memory:
    type: http
    url: http://127.0.0.1:11431/servers/memory/mcp
  github:
    type: http
    url: http://127.0.0.1:11431/servers/github/mcp
```

Register the underlying stdio commands once on Host 1 (these names must match the
`<name>` in the URL):

```bash
sudo -u ubuntu env MCPD_HOME=/opt/quanty-mcpd/state \
  /usr/bin/node /opt/quanty-mcpd/src/cli.js add filesystem -- npx -y @modelcontextprotocol/server-filesystem /home/ubuntu
sudo -u ubuntu env MCPD_HOME=/opt/quanty-mcpd/state \
  /usr/bin/node /opt/quanty-mcpd/src/cli.js add memory -- npx -y @modelcontextprotocol/server-memory
sudo systemctl restart quanty-mcpd
```

Or seed `/opt/quanty-mcpd/state/config.json` directly (changes require restart):

```json
{
  "port": 11431,
  "servers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/home/ubuntu"]
    },
    "memory": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-memory"],
      "idleMs": 300000
    }
  }
}
```

`idleMs` is optional per server; omitting it uses the 5-minute default.

## Stdio-only clients

Clients that cannot speak HTTP MCP use the built-in bridge:

```json
{ "command": "/usr/bin/node", "args": ["/opt/quanty-mcpd/src/cli.js", "connect", "<name>"],
  "env": { "MCPD_HOME": "/opt/quanty-mcpd/state" } }
```

## Client JSON (generic HTTP MCP clients)

```json
{
  "mcpServers": {
    "memory": { "type": "http", "url": "http://127.0.0.1:11431/servers/memory/mcp" }
  }
}
```

## Smoke check

```bash
curl -sS http://127.0.0.1:11431/api/status
curl -sS -X POST http://127.0.0.1:11431/servers/memory/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"smoke","version":"1"}}}'
```

## Notes / limits (from upstream README)

- Server-initiated requests (sampling/roots/elicitation) are declined with `-32601`;
  tools/resources/prompts work.
- Config changes need `systemctl restart quanty-mcpd`.
- Dashboard: `http://127.0.0.1:11431/` (on Host 1, or via SSH tunnel).
