#!/usr/bin/env node
import { spawn } from "node:child_process";
import { readFileSync, existsSync, openSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { HOME, loadConfig, saveConfig } from "./config.js";
import { startDaemon } from "./daemon.js";

const [, , cmd, ...rest] = process.argv;

const DAEMON_INFO = join(HOME, "daemon.json");

function daemonInfo() {
  try {
    return JSON.parse(readFileSync(DAEMON_INFO, "utf8"));
  } catch {
    return null;
  }
}

async function daemonAlive() {
  const info = daemonInfo();
  if (!info) return null;
  try {
    const r = await fetch(`http://127.0.0.1:${info.port}/api/status`, { signal: AbortSignal.timeout(1500) });
    if (r.ok) return info;
  } catch {}
  return null;
}

async function ensureDaemon() {
  let info = await daemonAlive();
  if (info) return info;
  // Spawn a detached daemon and wait for it to come up.
  const logFd = openSync("/dev/null", "a");
  const child = spawn(process.execPath, [new URL("cli.js", import.meta.url).pathname, "start", "--foreground"], {
    detached: true,
    stdio: ["ignore", logFd, logFd],
    env: process.env,
  });
  child.unref();
  for (let i = 0; i < 50; i++) {
    await new Promise((r) => setTimeout(r, 100));
    info = await daemonAlive();
    if (info) return info;
  }
  throw new Error("daemon failed to start (see ~/.mcpd/mcpd.log)");
}

function usage() {
  console.log(`mcpd — one host for all your MCP servers

usage:
  mcpd start [--foreground]     start the daemon
  mcpd stop                     stop the daemon (and all servers)
  mcpd status                   show servers, memory, last used
  mcpd add <name> -- <command> [args...]   register a server
  mcpd remove <name>            unregister a server
  mcpd url <name>               print the HTTP endpoint for a server
  mcpd connect <name>           stdio bridge (use as 'command' in legacy client configs)
  mcpd import <claude-code|claude-desktop|cursor>   copy servers from a client config

dashboard: http://127.0.0.1:<port>/  (default 11431)`);
}

async function main() {
  switch (cmd) {
    case "start": {
      if (rest.includes("--foreground")) {
        startDaemon({ foreground: true });
        return;
      }
      const info = await ensureDaemon();
      console.log(`mcpd running on http://127.0.0.1:${info.port}/ (pid ${info.pid})`);
      return;
    }

    case "stop": {
      const info = await daemonAlive();
      if (!info) return console.log("mcpd is not running");
      await fetch(`http://127.0.0.1:${info.port}/api/shutdown`, { method: "POST" });
      console.log("stopped");
      return;
    }

    case "status": {
      const info = await daemonAlive();
      if (!info) return console.log("mcpd is not running (mcpd start)");
      const d = await (await fetch(`http://127.0.0.1:${info.port}/api/status`)).json();
      console.log(`daemon pid ${d.pid} · port ${d.port} · ${d.servers.length} servers`);
      for (const s of d.servers) {
        const state = s.running ? `running pid ${s.pid} · ${(s.rssKb / 1024).toFixed(1)}MB` : "idle";
        const used = s.lastUsed ? `${Math.round((Date.now() - s.lastUsed) / 1000)}s ago` : "never";
        console.log(`  ${s.name.padEnd(20)} ${state.padEnd(28)} calls ${String(s.callCount).padEnd(5)} last used ${used}`);
      }
      const total = d.servers.reduce((a, s) => a + (s.rssKb || 0), 0);
      console.log(`  total server memory: ${(total / 1024).toFixed(1)}MB`);
      return;
    }

    case "add": {
      const name = rest[0];
      const sep = rest.indexOf("--");
      if (!name || sep === -1 || sep + 1 >= rest.length) {
        console.error("usage: mcpd add <name> -- <command> [args...]");
        process.exit(1);
      }
      const cfg = loadConfig();
      cfg.servers[name] = { command: rest[sep + 1], args: rest.slice(sep + 2) };
      saveConfig(cfg);
      console.log(`added '${name}'. endpoint: http://127.0.0.1:${cfg.port}/servers/${name}/mcp`);
      console.log("restart the daemon to pick it up: mcpd stop && mcpd start");
      return;
    }

    case "remove": {
      const cfg = loadConfig();
      if (!cfg.servers[rest[0]]) {
        console.error(`no server named '${rest[0]}'`);
        process.exit(1);
      }
      delete cfg.servers[rest[0]];
      saveConfig(cfg);
      console.log(`removed '${rest[0]}'`);
      return;
    }

    case "url": {
      const cfg = loadConfig();
      if (!cfg.servers[rest[0]]) {
        console.error(`no server named '${rest[0]}'`);
        process.exit(1);
      }
      console.log(`http://127.0.0.1:${cfg.port}/servers/${rest[0]}/mcp`);
      return;
    }

    case "connect":
      return connectShim(rest[0]);

    case "import":
      return importFrom(rest[0]);

    default:
      usage();
      process.exit(cmd ? 1 : 0);
  }
}

// stdio <-> HTTP bridge for clients that only speak stdio MCP.
async function connectShim(name) {
  if (!name) {
    console.error("usage: mcpd connect <name>");
    process.exit(1);
  }
  const info = await ensureDaemon();
  const endpoint = `http://127.0.0.1:${info.port}/servers/${name}/mcp`;
  const rl = createInterface({ input: process.stdin });
  rl.on("line", async (line) => {
    if (!line.trim()) return;
    try {
      const r = await fetch(endpoint, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: line,
      });
      if (r.status === 202) return; // notification, no response
      const text = await r.text();
      if (text) process.stdout.write(text + "\n");
    } catch (err) {
      let id = null;
      try {
        id = JSON.parse(line).id ?? null;
      } catch {}
      process.stdout.write(
        JSON.stringify({ jsonrpc: "2.0", id, error: { code: -32603, message: `mcpd: ${err.message}` } }) + "\n"
      );
    }
  });
  rl.on("close", () => process.exit(0));
}

const IMPORT_SOURCES = {
  "claude-desktop": () => join(homedir(), "Library", "Application Support", "Claude", "claude_desktop_config.json"),
  cursor: () => join(homedir(), ".cursor", "mcp.json"),
  "claude-code": () => join(homedir(), ".claude.json"),
};

function importFrom(source) {
  const pathFn = IMPORT_SOURCES[source];
  if (!pathFn) {
    console.error(`usage: mcpd import <${Object.keys(IMPORT_SOURCES).join("|")}>`);
    process.exit(1);
  }
  const path = pathFn();
  if (!existsSync(path)) {
    console.error(`config not found: ${path}`);
    process.exit(1);
  }
  const theirs = JSON.parse(readFileSync(path, "utf8"));
  const entries = Object.entries(theirs.mcpServers || {});
  const cfg = loadConfig();
  let imported = 0;
  const skipped = [];
  for (const [name, spec] of entries) {
    if (!spec.command) {
      skipped.push(`${name} (not a stdio server)`);
      continue;
    }
    if (spec.command === "mcpd") {
      skipped.push(`${name} (already mcpd)`);
      continue;
    }
    cfg.servers[name] = { command: spec.command, args: spec.args || [], ...(spec.env ? { env: spec.env } : {}) };
    imported++;
  }
  saveConfig(cfg);
  console.log(`imported ${imported} server(s) from ${source}${skipped.length ? `, skipped: ${skipped.join(", ")}` : ""}`);
  if (imported > 0) {
    console.log(`\nnow point ${source} at mcpd instead. for each server, replace its entry with:`);
    console.log(`  HTTP clients:  { "type": "http", "url": "http://127.0.0.1:${cfg.port}/servers/<name>/mcp" }`);
    console.log(`  stdio clients: { "command": "mcpd", "args": ["connect", "<name>"] }`);
    console.log(`\nmcpd does not edit ${source}'s config for you (yet) — your originals are untouched.`);
  }
}

main().catch((err) => {
  console.error(err.message || err);
  process.exit(1);
});
