#!/usr/bin/env node
// quanty-freefall — MCP server wrapper for the FreeFall Two-Brain bridge.
// Tools are gated by the four execution modes and Agent 4's /v1/freefall/*
// Policy Gate & server-issued HMAC approval tickets.

import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { TwoBrainRouter } from "./router.mjs";
import { normalizeMode, planForMode, MODE_RULES } from "./modes.mjs";
import { DoubleEscapeRipcord } from "./ripcord.mjs";
import { FreeFallPolicyClient, executeWithPolicy, requiresApproval, PolicyError } from "./policy-client.mjs";

export const SERVER_INFO = Object.freeze({ name: "quanty-freefall", version: "1.0.0" });

export const TOOL_DEFINITIONS = Object.freeze([
  {
    name: "freefall_decide",
    description: "Fast Decision Brain (quant-crust via Bifrost). Use for quick classify/choose/yes-no decisions.",
    inputSchema: { type: "object", required: ["task"], properties: { task: { type: "string" }, context: { type: "string" } } },
  },
  {
    name: "freefall_plan",
    description: "Planner Brain (quant-mantle, escalating to quant-core for hard/high-stakes tasks) via Bifrost.",
    inputSchema: {
      type: "object",
      required: ["task"],
      properties: {
        task: { type: "string" },
        context: { type: "string" },
        complexity: { type: "string", enum: ["normal", "high"] },
        stakes: { type: "string", enum: ["normal", "high"] },
        steps: { type: "number" },
      },
    },
  },
  {
    name: "freefall_create_run",
    description: "Create a Free Fall run on quant-ai with permission tier, drop zone, and budget caps.",
    inputSchema: { type: "object", required: ["input"], properties: { input: { type: "object" } } },
  },
  {
    name: "freefall_execute",
    description: "Plan or execute an action under a Free Fall mode. Dry-Run plans only; Guide never acts; risky/destructive actions require a server-issued HMAC approval ticket that is consumed before execution.",
    inputSchema: {
      type: "object",
      required: ["runId", "stepId", "mode", "actionKind", "toolName", "target"],
      properties: {
        runId: { type: "string" },
        stepId: { type: "string" },
        mode: { type: "string", enum: ["dry-run", "guide", "background", "drive"] },
        actionKind: { type: "string" },
        toolName: { type: "string" },
        target: { type: "string" },
        risk: { type: "string" },
        destructive: { type: "boolean" },
        args: { type: "object" },
        ticket: { type: "object" },
        actions: { type: "array", items: { type: "object" } },
      },
    },
  },
  {
    name: "freefall_ripcord",
    description: "Immediately stop a Free Fall run and revoke its active approval tickets.",
    inputSchema: { type: "object", required: ["runId"], properties: { runId: { type: "string" }, reason: { type: "string" } } },
  },
  {
    name: "freefall_run_status",
    description: "Fetch a Free Fall run snapshot (state, steps, altitude).",
    inputSchema: { type: "object", required: ["runId"], properties: { runId: { type: "string" } } },
  },
]);

function textResult(payload, isError = false) {
  return {
    content: [{ type: "text", text: typeof payload === "string" ? payload : JSON.stringify(payload, null, 2) }],
    ...(isError ? { isError: true } : {}),
  };
}

export function createFreeFallMcpServer({ router, policy, ripcord, actionExecutor } = {}) {
  const brain = router || new TwoBrainRouter();
  const gate = policy || new FreeFallPolicyClient();
  const killSwitch = ripcord || new DoubleEscapeRipcord();

  async function callTool(name, args = {}) {
    try {
      switch (name) {
        case "freefall_decide": {
          const r = await brain.decide(args.task, args.context || "");
          return textResult({ tier: r.tier, model: r.model, decision: r.content });
        }
        case "freefall_plan": {
          const r = await brain.plan(args.task, args);
          return textResult({ tier: r.tier, model: r.model, plan: r.content });
        }
        case "freefall_create_run": {
          const r = await gate.createRun(args.input || {});
          return textResult(r);
        }
        case "freefall_execute": {
          const mode = normalizeMode(args.mode);
          const actions = Array.isArray(args.actions) && args.actions.length > 0
            ? args.actions
            : [{ do: args.toolName, actionKind: args.actionKind, target: args.target, risk: args.risk, destructive: args.destructive, needsFocus: args.needsFocus, requiresDrive: args.requiresDrive }];
          const plan = planForMode(mode, actions);
          if (mode === "dry-run" || mode === "guide") {
            return textResult({ ok: true, executed: false, mode, sideEffects: MODE_RULES[mode].sideEffects, plan: plan.planned, reason: MODE_RULES[mode].description });
          }
          if (mode === "background") {
            const blocked = actions.find((a) => a.needsFocus || a.requiresDrive || a.driveOnly);
            if (blocked) return textResult({ ok: false, error: "background mode refuses focus-stealing/drive-only action" }, true);
          }
          if (args.actionKind === "destructive" || requiresApproval({ risk: args.risk, actionKind: args.actionKind, destructive: args.destructive })) {
            if (!args.ticket) {
              return textResult({ ok: false, error: "TICKET_REQUIRED: an approval ticket issued by the Free Fall policy gate is required" }, true);
            }
          }
          const result = await executeWithPolicy({
            client: gate,
            runId: args.runId,
            stepId: args.stepId,
            toolName: args.toolName,
            actionKind: args.actionKind,
            target: args.target,
            risk: args.risk,
            destructive: args.destructive,
            mode,
            ticket: args.ticket,
            args: args.args || {},
            action: actionExecutor || (async (input) => ({ accepted: true, mode, input })),
          });
          return textResult({ mode, plan: plan.planned, ...result });
        }
        case "freefall_ripcord": {
          killSwitch.trigger({ runId: args.runId, reason: args.reason || "mcp-ripcord" });
          let response;
          try {
            response = await gate.ripcord(args.runId, args.reason || "mcp-ripcord");
          } catch (err) {
            if (err instanceof PolicyError && err.status === 404) {
              return textResult({ ok: false, error: `run not found: ${args.runId}` }, true);
            }
            throw err;
          }
          return textResult({ ok: true, runId: args.runId, ripcord: response });
        }
        case "freefall_run_status": {
          const r = await gate.getRun(args.runId);
          return textResult(r);
        }
        default:
          return textResult({ error: `unknown tool: ${name}` }, true);
      }
    } catch (err) {
      if (err instanceof PolicyError) {
        return textResult({ ok: false, error: err.message, status: err.status, code: err.code }, true);
      }
      return textResult({ ok: false, error: String(err?.message || err) }, true);
    }
  }

  function handleMessage(msg) {
    if (!msg || typeof msg !== "object") return { jsonrpc: "2.0", id: null, error: { code: -32600, message: "Invalid Request" } };
    const { id, method, params } = msg;
    if (method === "notifications/initialized" || (id === undefined && String(method || "").startsWith("notifications/"))) return null;
    if (method === "initialize") {
      return {
        jsonrpc: "2.0",
        id,
        result: {
          protocolVersion: params?.protocolVersion || "2025-03-26",
          capabilities: { tools: {} },
          serverInfo: SERVER_INFO,
        },
      };
    }
    if (method === "ping") return { jsonrpc: "2.0", id, result: {} };
    if (method === "tools/list") return { jsonrpc: "2.0", id, result: { tools: TOOL_DEFINITIONS } };
    if (method === "tools/call") {
      return callTool(params?.name, params?.arguments || {}).then((result) => ({ jsonrpc: "2.0", id, result }));
    }
    if (id === undefined) return null;
    return { jsonrpc: "2.0", id, error: { code: -32601, message: `Method not found: ${method}` } };
  }

  return { handleMessage, callTool, router: brain, policy: gate, ripcord: killSwitch };
}

export async function runStdio(server = createFreeFallMcpServer(), { input = process.stdin, output = process.stdout } = {}) {
  const rl = createInterface({ input, crlfDelay: Infinity });
  for await (const line of rl) {
    if (!line.trim()) continue;
    let msg;
    try { msg = JSON.parse(line); } catch {
      output.write(JSON.stringify({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } }) + "\n");
      continue;
    }
    const response = await server.handleMessage(msg);
    if (response) output.write(JSON.stringify(response) + "\n");
  }
}

const isMain = process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1];
if (isMain) {
  runStdio().catch((err) => {
    process.stderr.write(`${err?.stack || err}\n`);
    process.exit(1);
  });
}
