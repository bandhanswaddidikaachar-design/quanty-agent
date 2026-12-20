import test from "node:test";
import assert from "node:assert/strict";
import { createFreeFallMcpServer, SERVER_INFO } from "../src/mcp-server.mjs";

function parseToolResult(response) {
  const text = response.result.content[0].text;
  try { return JSON.parse(text); } catch { return text; }
}

function makeServer({ consumeCalls = [], actionCalls = [], ripcordCalls = [], routerCalls = [] } = {}) {
  const router = {
    decide: async (task, context) => { routerCalls.push(["decide", task]); return { tier: "crust", model: "quant-crust", content: "YES" }; },
    plan: async (task) => { routerCalls.push(["plan", task]); return { tier: "mantle", model: "quant-mantle", content: "plan" }; },
  };
  const policy = {
    createRun: async (input) => ({ id: "run-9", ...input }),
    getRun: async (id) => ({ id, state: "running" }),
    ripcord: async (runId, reason) => { ripcordCalls.push({ runId, reason }); return { ok: true, state: "cancelled" }; },
    consumeTicket: async (input) => { consumeCalls.push(input); return { ok: true, consumed: true }; },
  };
  const actionExecutor = async (args) => { actionCalls.push(args); return { performed: true, args }; };
  const server = createFreeFallMcpServer({ router, policy, actionExecutor });
  return { server, routerCalls, consumeCalls, actionCalls, ripcordCalls };
}

test("MCP initialize, tools/list, notifications and unknown methods", async () => {
  const { server } = makeServer();
  const init = server.handleMessage({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-03-26", capabilities: {}, clientInfo: { name: "t", version: "1" } } });
  assert.equal(init.result.protocolVersion, "2025-03-26");
  assert.equal(init.result.serverInfo.name, SERVER_INFO.name);
  assert.deepEqual(init.result.capabilities, { tools: {} });
  assert.equal(server.handleMessage({ jsonrpc: "2.0", method: "notifications/initialized" }), null);
  const list = server.handleMessage({ jsonrpc: "2.0", id: 2, method: "tools/list" });
  const names = list.result.tools.map((t) => t.name);
  for (const n of ["freefall_decide", "freefall_plan", "freefall_create_run", "freefall_execute", "freefall_ripcord", "freefall_run_status"]) {
    assert.ok(names.includes(n), `missing tool ${n}`);
  }
  const unknown = server.handleMessage({ jsonrpc: "2.0", id: 3, method: "bogus/method" });
  assert.equal(unknown.error.code, -32601);
});

test("freefall_decide and freefall_plan route to the two brains", async () => {
  const { server, routerCalls } = makeServer();
  const decideRes = await server.handleMessage({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "freefall_decide", arguments: { task: "Ship?" } } });
  assert.equal(parseToolResult(decideRes).model, "quant-crust");
  const planRes = await server.handleMessage({ jsonrpc: "2.0", id: 2, method: "tools/call", params: { name: "freefall_plan", arguments: { task: "Plan" } } });
  assert.equal(parseToolResult(planRes).tier, "mantle");
  assert.deepEqual(routerCalls, [["decide", "Ship?"], ["plan", "Plan"]]);
});

test("freefall_execute dry-run posts nothing and consumes no ticket", async () => {
  const { server, actionCalls, consumeCalls } = makeServer();
  const res = await server.handleMessage({
    jsonrpc: "2.0", id: 1, method: "tools/call",
    params: { name: "freefall_execute", arguments: { runId: "run-9", stepId: "s1", mode: "dry-run", actionKind: "click", toolName: "click", target: "Save", args: { x: 1 } } },
  });
  const body = parseToolResult(res);
  assert.equal(res.result.isError, undefined);
  assert.equal(body.executed, false);
  assert.equal(body.mode, "dry-run");
  assert.equal(actionCalls.length, 0);
  assert.equal(consumeCalls.length, 0);
});

test("freefall_execute drive destructive is gated on a server-issued ticket", async () => {
  const { server, actionCalls, consumeCalls } = makeServer();
  const baseArgs = { runId: "run-9", stepId: "s1", mode: "drive", actionKind: "phone_type_text", toolName: "phone_type_text", target: "com.app", risk: "destructive", destructive: true, args: { text: "hi" } };

  const denied = await server.handleMessage({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "freefall_execute", arguments: baseArgs } });
  assert.equal(denied.result.isError, true);
  assert.match(denied.result.content[0].text, /TICKET_REQUIRED/);
  assert.equal(actionCalls.length, 0);
  assert.equal(consumeCalls.length, 0);

  const ticket = { ticketId: "fft_1", runId: "run-9", signature: "abc" };
  const allowed = await server.handleMessage({ jsonrpc: "2.0", id: 2, method: "tools/call", params: { name: "freefall_execute", arguments: { ...baseArgs, ticket } } });
  const body = parseToolResult(allowed);
  assert.equal(allowed.result.isError, undefined);
  assert.equal(body.executed, true);
  assert.equal(body.ticketConsumed, true);
  assert.equal(consumeCalls.length, 1);
  assert.deepEqual(consumeCalls[0], { ticket, runId: "run-9", stepId: "s1", toolName: "phone_type_text", actionKind: "phone_type_text", target: "com.app" });
  assert.equal(actionCalls.length, 1);
  assert.deepEqual(actionCalls[0], { text: "hi" });
});

test("freefall_execute guide refuses acting commands", async () => {
  const { server, actionCalls } = makeServer();
  const res = await server.handleMessage({
    jsonrpc: "2.0", id: 1, method: "tools/call",
    params: { name: "freefall_execute", arguments: { runId: "run-9", stepId: "s1", mode: "guide", actionKind: "click", toolName: "click", target: "Save" } },
  });
  assert.equal(res.result.isError, true);
  assert.match(res.result.content[0].text, /guide mode never acts/);
  assert.equal(actionCalls.length, 0);
});

test("freefall_ripcord triggers hook and policy ripcord", async () => {
  const { server, ripcordCalls } = makeServer();
  const res = await server.handleMessage({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "freefall_ripcord", arguments: { runId: "run-9", reason: "user-stop" } } });
  const body = parseToolResult(res);
  assert.equal(body.ok, true);
  assert.deepEqual(ripcordCalls, [{ runId: "run-9", reason: "user-stop" }]);
  assert.equal(server.ripcord.triggered, 1);
});
