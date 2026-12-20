#!/usr/bin/env node
// Minimal stdio MCP server used by the e2e test. Its `whoami` tool returns
// the process pid, which is how the test proves that multiple clients share
// one instance.
import { createInterface } from "node:readline";

const rl = createInterface({ input: process.stdin });

function send(obj) {
  process.stdout.write(JSON.stringify(obj) + "\n");
}

rl.on("line", (line) => {
  if (!line.trim()) return;
  const msg = JSON.parse(line);
  const { id, method, params } = msg;
  if (method === "initialize") {
    send({
      jsonrpc: "2.0",
      id,
      result: {
        protocolVersion: "2025-03-26",
        capabilities: { tools: {} },
        serverInfo: { name: "fake-server", version: "1.0.0" },
      },
    });
  } else if (method === "tools/list") {
    send({
      jsonrpc: "2.0",
      id,
      result: {
        tools: [
          { name: "whoami", description: "Return this server's pid", inputSchema: { type: "object", properties: {} } },
          {
            name: "add",
            description: "Add two numbers",
            inputSchema: {
              type: "object",
              properties: { a: { type: "number" }, b: { type: "number" } },
              required: ["a", "b"],
            },
          },
        ],
      },
    });
  } else if (method === "tools/call") {
    if (params.name === "whoami") {
      send({ jsonrpc: "2.0", id, result: { content: [{ type: "text", text: String(process.pid) }] } });
    } else if (params.name === "add") {
      const { a, b } = params.arguments;
      send({ jsonrpc: "2.0", id, result: { content: [{ type: "text", text: String(a + b) }] } });
    } else {
      send({ jsonrpc: "2.0", id, error: { code: -32602, message: "unknown tool" } });
    }
  } else if (id !== undefined) {
    send({ jsonrpc: "2.0", id, error: { code: -32601, message: "method not found" } });
  }
});
