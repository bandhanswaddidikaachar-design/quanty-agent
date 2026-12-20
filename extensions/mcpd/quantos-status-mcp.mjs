#!/usr/bin/env node
// quantos-status — lightweight read-only MCP stdio server for Quantrinity ecosystem status.
// Strictly stdlib-only, no filesystem access, no secrets, and fixed allowlisted HTTP health URLs.
// Exposes: quantos_status_overview, quantos_connections_status, quantos_mcpd_status.

import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

export const SERVER_INFO = Object.freeze({ name: "quantos-status", version: "1.0.0" });

export const PUBLIC_CONNECTIONS = Object.freeze([
  { id: "quantmail", name: "QuantMail", url: "https://api.quantmail.in/health" },
  { id: "quantid", name: "QuantID", url: "https://id.quantmail.in/oidc/.well-known/openid-configuration" },
  { id: "quantgit", name: "QuantGit", url: "https://git.quantrinity.in/api/healthz" },
  { id: "quantzing", name: "QuantZing", url: "https://quantzing.quantrinity.in/health" },
  { id: "quantcooks", name: "QuantCooks", url: "https://cooks.quantrinity.in/" },
  { id: "quanty", name: "Quanty", url: "https://quanty.quantrinity.in/login" },
]);

export const LOCAL_SERVICES = Object.freeze([
  { id: "quant-ai-engine", name: "quant-ai engine", url: "http://127.0.0.1:9130/health" },
  { id: "quanty-mcpd", name: "quanty-mcpd", url: "http://127.0.0.1:11431/api/status" },
]);

export const TOOL_DEFINITIONS = Object.freeze([
  {
    name: "quantos_status_overview",
    description: "Read-only health overview of public Quantrinity ecosystem apps and local loopback services (quant-ai engine, mcpd). No secrets, no filesystem access.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "quantos_connections_status",
    description: "Read-only health probe of the public Quantrinity ecosystem apps (QuantMail, QuantID, QuantGit, QuantZing, QuantCooks, Quanty).",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "quantos_mcpd_status",
    description: "Read-only summary of the local quanty-mcpd daemon: registered MCP server names, running state and call counts.",
    inputSchema: { type: "object", properties: {} },
  },
]);

function textResult(payload, isError = false) {
  return {
    content: [{ type: "text", text: typeof payload === "string" ? payload : JSON.stringify(payload, null, 2) }],
    ...(isError ? { isError: true } : {}),
  };
}

async function probeService(service, fetchImpl) {
  const started = Date.now();
  try {
    const response = await fetchImpl(service.url, {
      method: "GET",
      headers: { accept: "*/*" },
      signal: AbortSignal.timeout(4000),
      redirect: "manual",
    });
    const latencyMs = Date.now() - started;
    let body = null;
    try {
      const text = await response.text();
      if (text && text.length <= 20000 && (text.trim().startsWith("{") || text.trim().startsWith("["))) {
        body = JSON.parse(text);
      }
    } catch {
      body = null;
    }
    return {
      id: service.id,
      name: service.name,
      url: service.url,
      httpStatus: response.status,
      up: response.status < 500,
      latencyMs,
      body,
    };
  } catch (err) {
    return {
      id: service.id,
      name: service.name,
      url: service.url,
      httpStatus: null,
      up: false,
      latencyMs: Date.now() - started,
      error: String(err?.name || "Error"),
      body: null,
    };
  }
}

function sanitizeService(probe) {
  const out = {
    id: probe.id,
    name: probe.name,
    url: probe.url,
    httpStatus: probe.httpStatus,
    up: probe.up,
    latencyMs: probe.latencyMs,
  };
  if (probe.error) out.error = probe.error;
  if (probe.id === "quant-ai-engine" && probe.body && typeof probe.body === "object") {
    out.serviceStatus = typeof probe.body.status === "string" ? probe.body.status : undefined;
    out.service = typeof probe.body.service === "string" ? probe.body.service : undefined;
  }
  if (probe.id === "quanty-mcpd" && probe.body && typeof probe.body === "object") {
    const servers = Array.isArray(probe.body.servers) ? probe.body.servers : [];
    out.serverCount = servers.length;
    out.servers = servers.map((s) => ({
      name: s?.name,
      running: Boolean(s?.running),
      tools: Boolean(s?.tools),
      callCount: Number(s?.callCount || 0),
    }));
  }
  return out;
}

export function createQuantosStatusMcpServer({ fetchImpl = (...args) => fetch(...args) } = {}) {
  async function callTool(name, args = {}) {
    try {
      void args;
      if (name === "quantos_status_overview") {
        const probes = await Promise.all(
          [...PUBLIC_CONNECTIONS, ...LOCAL_SERVICES].map((svc) => probeService(svc, fetchImpl)),
        );
        const services = probes.map(sanitizeService);
        const up = services.filter((s) => s.up).length;
        return textResult({
          ok: true,
          checkedAt: new Date().toISOString(),
          up,
          total: services.length,
          allUp: up === services.length,
          services,
        });
      }
      if (name === "quantos_connections_status") {
        const probes = await Promise.all(PUBLIC_CONNECTIONS.map((svc) => probeService(svc, fetchImpl)));
        const connections = probes.map(sanitizeService);
        const up = connections.filter((s) => s.up).length;
        return textResult({
          ok: true,
          checkedAt: new Date().toISOString(),
          up,
          total: connections.length,
          allUp: up === connections.length,
          connections,
        });
      }
      if (name === "quantos_mcpd_status") {
        const svc = LOCAL_SERVICES.find((s) => s.id === "quanty-mcpd");
        const probe = await probeService(svc, fetchImpl);
        const summary = sanitizeService(probe);
        return textResult({
          ok: Boolean(summary.up),
          checkedAt: new Date().toISOString(),
          ...summary,
        });
      }
      return textResult({ ok: false, error: `unknown tool: ${name}` }, true);
    } catch (err) {
      return textResult({ ok: false, error: String(err?.message || err) }, true);
    }
  }

  function handleMessage(msg) {
    if (!msg || typeof msg !== "object") {
      return { jsonrpc: "2.0", id: null, error: { code: -32600, message: "Invalid Request" } };
    }
    const { id, method, params } = msg;
    if (method === "notifications/initialized" || (id === undefined && String(method || "").startsWith("notifications/"))) {
      return null;
    }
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

  return { handleMessage, callTool };
}

export async function runStdio(server = createQuantosStatusMcpServer(), { input = process.stdin, output = process.stdout } = {}) {
  const rl = createInterface({ input, crlfDelay: Infinity });
  for await (const line of rl) {
    if (!line.trim()) continue;
    let msg;
    try {
      msg = JSON.parse(line);
    } catch {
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
