import { spawn, execFileSync } from "node:child_process";

const DEFAULT_IDLE_MS = 5 * 60 * 1000;

// One managed MCP server child, shared by many client sessions.
//
// The daemon performs the initialize handshake with the child exactly once;
// every client's own `initialize` is answered from that cached result and its
// `notifications/initialized` is swallowed. All other requests are forwarded
// with fresh daemon-side ids and the responses are remapped back to the id
// the client used.
export class ManagedServer {
  constructor(name, spec, log = () => {}) {
    this.name = name;
    this.spec = spec;
    this.log = log;
    this.child = null;
    this.initResult = null;
    this.pending = new Map(); // daemonId -> { resolve, reject }
    this.nextId = 1;
    this.buffer = "";
    this.lastUsed = 0;
    this.startedAt = 0;
    this.callCount = 0;
    this.starting = null;
    this.idleTimer = null;
  }

  get running() {
    return this.child !== null && this.child.exitCode === null;
  }

  async ensureStarted() {
    if (this.running && this.initResult) return;
    if (this.starting) return this.starting;
    this.starting = this.#start().finally(() => {
      this.starting = null;
    });
    return this.starting;
  }

  async #start() {
    const { command, args = [], env = {}, cwd } = this.spec;
    this.log(`[${this.name}] starting: ${command} ${args.join(" ")}`);
    this.child = spawn(command, args, {
      cwd,
      env: { ...process.env, ...env },
      stdio: ["pipe", "pipe", "pipe"],
    });
    this.buffer = "";
    this.startedAt = Date.now();
    this.child.stdout.on("data", (chunk) => this.#onData(chunk));
    this.child.stderr.on("data", (chunk) =>
      this.log(`[${this.name}] stderr: ${String(chunk).trimEnd()}`)
    );
    this.child.on("exit", (code, signal) => {
      this.log(`[${this.name}] exited (code=${code} signal=${signal})`);
      for (const { reject } of this.pending.values()) {
        reject(new Error(`server '${this.name}' exited`));
      }
      this.pending.clear();
      this.child = null;
      this.initResult = null;
    });

    this.initResult = await this.request("initialize", {
      protocolVersion: "2025-03-26",
      capabilities: {},
      clientInfo: { name: "mcpd", version: "0.1.0" },
    });
    this.#write({ jsonrpc: "2.0", method: "notifications/initialized" });
    this.log(`[${this.name}] ready (pid ${this.child.pid})`);
  }

  stop() {
    if (this.idleTimer) clearTimeout(this.idleTimer);
    this.idleTimer = null;
    if (this.running) {
      this.log(`[${this.name}] stopping (pid ${this.child.pid})`);
      this.child.kill("SIGTERM");
    }
  }

  #touch() {
    this.lastUsed = Date.now();
    if (this.idleTimer) clearTimeout(this.idleTimer);
    const idleMs = this.spec.idleMs ?? DEFAULT_IDLE_MS;
    if (idleMs > 0) {
      this.idleTimer = setTimeout(() => {
        if (this.pending.size === 0) {
          this.log(`[${this.name}] idle for ${idleMs}ms`);
          this.stop();
        }
      }, idleMs);
      this.idleTimer.unref();
    }
  }

  #write(msg) {
    this.child.stdin.write(JSON.stringify(msg) + "\n");
  }

  #onData(chunk) {
    this.buffer += chunk;
    let nl;
    while ((nl = this.buffer.indexOf("\n")) !== -1) {
      const line = this.buffer.slice(0, nl).trim();
      this.buffer = this.buffer.slice(nl + 1);
      if (!line) continue;
      let msg;
      try {
        msg = JSON.parse(line);
      } catch {
        this.log(`[${this.name}] unparseable stdout line: ${line.slice(0, 200)}`);
        continue;
      }
      this.#onMessage(msg);
    }
  }

  #onMessage(msg) {
    // Response to one of our forwarded requests.
    if (msg.id !== undefined && this.pending.has(msg.id)) {
      const { resolve, reject } = this.pending.get(msg.id);
      this.pending.delete(msg.id);
      if (msg.error) reject(Object.assign(new Error(msg.error.message), { rpc: msg.error }));
      else resolve(msg.result);
      return;
    }
    // Server-initiated request (sampling, roots, elicitation): mcpd cannot
    // route these to a single client, so decline politely.
    if (msg.id !== undefined && msg.method) {
      this.#write({
        jsonrpc: "2.0",
        id: msg.id,
        error: { code: -32601, message: `mcpd does not route server-initiated ${msg.method}` },
      });
      return;
    }
    // Notification from the server — dropped in v0 (no client push channel).
  }

  // Forward a request to the child, returns the result (throws on rpc error).
  request(method, params) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.#write({ jsonrpc: "2.0", id, method, params });
    });
  }

  // Handle one client JSON-RPC message. Returns the response object to send
  // back, or null for notifications.
  async handle(msg) {
    const { id, method, params } = msg;
    const isRequest = id !== undefined && method !== undefined;

    if (method === "notifications/initialized") return null;

    await this.ensureStarted();
    this.#touch();

    if (method === "initialize") {
      // Every client gets the handshake the daemon already performed.
      return { jsonrpc: "2.0", id, result: this.initResult };
    }
    if (!isRequest) return null; // other client notifications: swallow

    if (method === "ping") return { jsonrpc: "2.0", id, result: {} };

    this.callCount++;
    try {
      const result = await this.request(method, params);
      return { jsonrpc: "2.0", id, result };
    } catch (err) {
      const rpc = err.rpc || { code: -32603, message: String(err.message || err) };
      return { jsonrpc: "2.0", id, error: rpc };
    }
  }

  status() {
    let rssKb = 0;
    if (this.running) {
      try {
        rssKb = parseInt(execFileSync("ps", ["-o", "rss=", "-p", String(this.child.pid)], { encoding: "utf8" }), 10) || 0;
      } catch {}
    }
    return {
      name: this.name,
      command: [this.spec.command, ...(this.spec.args || [])].join(" "),
      running: this.running,
      pid: this.running ? this.child.pid : null,
      rssKb,
      lastUsed: this.lastUsed || null,
      startedAt: this.running ? this.startedAt : null,
      callCount: this.callCount,
      tools: this.initResult?.capabilities?.tools ? true : false,
    };
  }
}
