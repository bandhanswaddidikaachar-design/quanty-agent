#!/usr/bin/env node
// e2e: daemon multiplexes concurrent clients onto ONE server instance,
// lazy-starts it, answers cached initialize, remaps ids, idles it out,
// and bridges stdio clients through `mcpd connect`.
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import assert from "node:assert";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const home = mkdtempSync(join(tmpdir(), "mcpd-test-"));
const PORT = 11499;

writeFileSync(
  join(home, "config.json"),
  JSON.stringify({
    port: PORT,
    servers: {
      fixture: { command: process.execPath, args: [join(root, "test/fixtures/fake-server.js")], idleMs: 1500 },
    },
  })
);

const env = { ...process.env, MCPD_HOME: home };
const daemon = spawn(process.execPath, [join(root, "src/cli.js"), "start", "--foreground"], { env });
let daemonLog = "";
daemon.stderr.on("data", (c) => (daemonLog += c));
daemon.stdout.on("data", (c) => (daemonLog += c));

const base = `http://127.0.0.1:${PORT}`;
const endpoint = `${base}/servers/fixture/mcp`;

async function rpc(msg) {
  const r = await fetch(endpoint, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(msg) });
  if (r.status === 202) return null;
  return r.json();
}

async function waitFor(fn, ms = 5000, label = "condition") {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    if (await Promise.resolve().then(fn).catch(() => false)) return;
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`timeout waiting for ${label}\n--- daemon log ---\n${daemonLog}`);
}

let failed = false;
try {
  await waitFor(async () => (await fetch(`${base}/api/status`)).ok, 5000, "daemon up");

  // Two clients initialize concurrently; the server child must start once.
  const init = { jsonrpc: "2.0", method: "initialize", params: { protocolVersion: "2025-03-26", capabilities: {}, clientInfo: { name: "c", version: "1" } } };
  const [i1, i2] = await Promise.all([rpc({ ...init, id: 1 }), rpc({ ...init, id: 91 })]);
  assert.equal(i1.result.serverInfo.name, "fake-server");
  assert.equal(i2.result.serverInfo.name, "fake-server");
  assert.equal(i1.id, 1);
  assert.equal(i2.id, 91, "client ids must be preserved through remapping");
  console.log("ok: concurrent initialize, cached handshake, ids preserved");

  // Both clients call whoami — must be the SAME pid (one shared instance).
  const who = (n) => rpc({ jsonrpc: "2.0", id: n, method: "tools/call", params: { name: "whoami", arguments: {} } });
  const [w1, w2] = await Promise.all([who(2), who(92)]);
  const pid1 = w1.result.content[0].text;
  const pid2 = w2.result.content[0].text;
  assert.equal(pid1, pid2, "both clients must share one server instance");
  console.log(`ok: two clients share one child (pid ${pid1})`);

  // tools/list and a real call.
  const list = await rpc({ jsonrpc: "2.0", id: 3, method: "tools/list" });
  assert.equal(list.result.tools.length, 2);
  const sum = await rpc({ jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "add", arguments: { a: 2, b: 40 } } });
  assert.equal(sum.result.content[0].text, "42");
  console.log("ok: tools/list + tools/call through the daemon");

  // stdio shim: a legacy client speaks stdio through `mcpd connect`.
  const shim = spawn(process.execPath, [join(root, "src/cli.js"), "connect", "fixture"], { env });
  const shimLines = [];
  let shimBuf = "";
  shim.stdout.on("data", (c) => {
    shimBuf += c;
    let nl;
    while ((nl = shimBuf.indexOf("\n")) !== -1) {
      shimLines.push(JSON.parse(shimBuf.slice(0, nl)));
      shimBuf = shimBuf.slice(nl + 1);
    }
  });
  shim.stdin.write(JSON.stringify({ ...init, id: 10 }) + "\n");
  shim.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 11, method: "tools/call", params: { name: "whoami", arguments: {} } }) + "\n");
  await waitFor(() => shimLines.length >= 2, 5000, "shim responses");
  const shimWho = shimLines.find((l) => l.id === 11);
  assert.equal(shimWho.result.content[0].text, pid1, "stdio shim must reach the same shared instance");
  shim.kill();
  console.log("ok: stdio shim bridges to the same shared instance");

  // Idle stop: after idleMs with no traffic the child exits.
  await waitFor(async () => {
    const d = await (await fetch(`${base}/api/status`)).json();
    return d.servers[0].running === false;
  }, 6000, "idle stop");
  console.log("ok: idle server stopped automatically");

  // And lazy-restarts on the next call.
  const again = await rpc({ jsonrpc: "2.0", id: 5, method: "tools/call", params: { name: "whoami", arguments: {} } });
  assert.notEqual(again.result.content[0].text, pid1, "restart must be a fresh child");
  console.log("ok: lazy restart on next call");

  console.log("\nall e2e checks passed");
} catch (err) {
  failed = true;
  console.error("FAIL:", err.message);
} finally {
  daemon.kill("SIGTERM");
  await new Promise((r) => setTimeout(r, 300));
  rmSync(home, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
}
process.exit(failed ? 1 : 0);
