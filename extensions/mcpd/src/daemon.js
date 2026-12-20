import { createServer } from "node:http";
import { appendFileSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { HOME, loadConfig } from "./config.js";
import { ManagedServer } from "./server.js";
import { dashboardHtml } from "./dashboard.js";

export function startDaemon({ foreground = false } = {}) {
  const cfg = loadConfig();
  mkdirSync(HOME, { recursive: true });
  const logPath = join(HOME, "mcpd.log");
  const log = (line) => {
    const entry = `${new Date().toISOString()} ${line}\n`;
    try {
      appendFileSync(logPath, entry);
    } catch {}
    if (foreground) process.stderr.write(entry);
  };

  const servers = new Map();
  for (const [name, spec] of Object.entries(cfg.servers)) {
    servers.set(name, new ManagedServer(name, spec, log));
  }

  const started = Date.now();

  const http = createServer(async (req, res) => {
    const url = new URL(req.url, "http://localhost");
    const parts = url.pathname.split("/").filter(Boolean);

    try {
      // POST /servers/:name/mcp — streamable-HTTP MCP endpoint
      if (parts[0] === "servers" && parts[2] === "mcp") {
        const server = servers.get(parts[1]);
        if (!server) return sendJson(res, 404, { error: `unknown server '${parts[1]}'` });
        if (req.method === "DELETE") return void res.writeHead(200).end();
        if (req.method !== "POST") return void res.writeHead(405).end();

        const body = await readBody(req);
        let msg;
        try {
          msg = JSON.parse(body);
        } catch {
          return sendJson(res, 400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "parse error" } });
        }
        const messages = Array.isArray(msg) ? msg : [msg];
        const responses = [];
        for (const m of messages) {
          const r = await server.handle(m);
          if (r) responses.push(r);
        }
        if (responses.length === 0) return void res.writeHead(202).end();
        const payload = Array.isArray(msg) ? responses : responses[0];
        res.writeHead(200, {
          "content-type": "application/json",
          "mcp-session-id": "mcpd-shared",
        });
        return void res.end(JSON.stringify(payload));
      }

      // Control API
      if (parts[0] === "api" && parts[1] === "status") {
        return sendJson(res, 200, {
          pid: process.pid,
          uptimeMs: Date.now() - started,
          port: cfg.port,
          servers: [...servers.values()].map((s) => s.status()),
        });
      }
      if (parts[0] === "api" && parts[1] === "servers" && parts[3] === "stop" && req.method === "POST") {
        const server = servers.get(parts[2]);
        if (!server) return sendJson(res, 404, { error: "unknown server" });
        server.stop();
        return sendJson(res, 200, { ok: true });
      }
      if (parts[0] === "api" && parts[1] === "shutdown" && req.method === "POST") {
        sendJson(res, 200, { ok: true });
        setTimeout(() => shutdown("api"), 50);
        return;
      }

      // Dashboard
      if (parts.length === 0) {
        res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
        return void res.end(dashboardHtml());
      }

      res.writeHead(404).end();
    } catch (err) {
      log(`http error: ${err.stack || err}`);
      if (!res.headersSent) sendJson(res, 500, { error: String(err.message || err) });
    }
  });

  const shutdown = (why) => {
    log(`daemon shutting down (${why})`);
    for (const s of servers.values()) s.stop();
    try {
      rmSync(join(HOME, "daemon.json"), { force: true });
    } catch {}
    http.close();
    setTimeout(() => process.exit(0), 200).unref();
  };
  process.on("SIGTERM", () => shutdown("SIGTERM"));
  process.on("SIGINT", () => shutdown("SIGINT"));

  http.listen(cfg.port, "127.0.0.1", () => {
    writeFileSync(join(HOME, "daemon.json"), JSON.stringify({ pid: process.pid, port: cfg.port }) + "\n");
    log(`mcpd listening on http://127.0.0.1:${cfg.port} (${servers.size} servers)`);
    if (foreground) {
      console.log(`mcpd on http://127.0.0.1:${cfg.port} — dashboard: http://127.0.0.1:${cfg.port}/`);
      for (const name of servers.keys()) {
        console.log(`  ${name}: http://127.0.0.1:${cfg.port}/servers/${name}/mcp`);
      }
    }
  });

  return http;
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let data = "";
    req.on("data", (c) => (data += c));
    req.on("end", () => resolve(data));
    req.on("error", reject);
  });
}

function sendJson(res, code, obj) {
  res.writeHead(code, { "content-type": "application/json" });
  res.end(JSON.stringify(obj));
}
