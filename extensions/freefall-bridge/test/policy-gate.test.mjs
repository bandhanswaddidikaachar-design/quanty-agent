import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { createHmac, randomBytes, randomUUID, timingSafeEqual } from "node:crypto";
import { FreeFallPolicyClient, PolicyError, executeWithPolicy, requiresApproval } from "../src/policy-client.mjs";

const HMAC_SECRET = "test-quanty-freefall-hmac-secret";

function signTicket(ticket) {
  const canonical = JSON.stringify([
    "freefall-approval:v1",
    ticket.keyId,
    ticket.ticketId,
    ticket.runId,
    ticket.stepId,
    ticket.tenantId,
    ticket.ownerId,
    ticket.actionKind,
    ticket.toolName,
    ticket.target,
    ticket.payloadDigestSha256,
    ticket.riskTier,
    ticket.scope,
    ticket.nonce,
    ticket.issuedAt,
    ticket.expiresAt,
  ]);
  return createHmac("sha256", HMAC_SECRET).update(canonical, "utf8").digest("hex");
}

function startMockQuantAi() {
  const state = { tickets: new Map(), consumed: new Set(), requests: [], ripcords: [] };
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      const parsed = body ? JSON.parse(body) : {};
      state.requests.push({ method: req.method, url: req.url, auth: req.headers.authorization, body: parsed });
      const send = (code, obj) => {
        res.writeHead(code, { "content-type": "application/json" });
        res.end(JSON.stringify(obj));
      };
      if (req.method === "POST" && req.url === "/v1/freefall/tickets/issue") {
        const now = Date.now();
        const ttl = typeof parsed.ttlMs === "number" ? parsed.ttlMs : 120_000;
        const ticket = {
          ticketId: `fft_${randomUUID()}`,
          runId: parsed.runId,
          stepId: parsed.stepId,
          tenantId: "tenant-1",
          ownerId: "owner-1",
          actionKind: parsed.actionKind,
          toolName: parsed.toolName,
          target: parsed.target,
          payloadDigestSha256: createHmac("sha256", "digest").update(JSON.stringify(parsed.payload || {})).digest("hex"),
          riskTier: parsed.riskTier || "destructive",
          scope: parsed.scope || "once",
          nonce: randomBytes(16).toString("hex"),
          issuedAt: now,
          expiresAt: now + ttl,
          keyId: "k1",
        };
        ticket.signature = signTicket(ticket);
        state.tickets.set(ticket.ticketId, ticket);
        return send(201, { ticket, publicTicket: { ...ticket, signature: undefined, nonce: undefined }, decision: "allow" });
      }
      if (req.method === "POST" && req.url === "/v1/freefall/tickets/consume") {
        const ticket = parsed.ticket;
        if (!ticket || typeof ticket !== "object" || Array.isArray(ticket)) {
          return send(400, { error: { code: "TICKET_INVALID", message: "Approval ticket object required" } });
        }
        const expected = signTicket(ticket);
        const a = Buffer.from(expected, "hex");
        let b;
        try { b = Buffer.from(String(ticket.signature || ""), "hex"); } catch { return send(400, { error: { code: "TICKET_INVALID", message: "bad signature" } }); }
        if (a.length !== b.length || !timingSafeEqual(a, b)) {
          return send(403, { error: { code: "TICKET_INVALID", message: "Approval ticket signature is invalid" } });
        }
        if (!state.tickets.has(ticket.ticketId)) {
          return send(403, { error: { code: "TICKET_INVALID", message: "unknown ticket" } });
        }
        if (state.consumed.has(ticket.ticketId)) {
          return send(409, { error: { code: "TICKET_REPLAYED", message: "Approval ticket already consumed" } });
        }
        if (ticket.expiresAt <= Date.now()) {
          return send(410, { error: { code: "TICKET_EXPIRED", message: "Approval ticket expired" } });
        }
        if (parsed.runId && parsed.runId !== ticket.runId) {
          return send(403, { error: { code: "TICKET_FORBIDDEN", message: "ticket bound to another run" } });
        }
        state.consumed.add(ticket.ticketId);
        return send(200, { ok: true, consumed: true, runId: ticket.runId, ticket: { ...ticket, signature: undefined, nonce: undefined }, consumedAt: Date.now() });
      }
      if (req.method === "POST" && /^\/v1\/freefall\/runs\/[^/]+\/ripcord$/.test(req.url)) {
        const runId = decodeURIComponent(req.url.split("/")[4]);
        state.ripcords.push({ runId, reason: parsed.reason });
        return send(200, { ok: true, runId, state: "cancelled", ticketsRevoked: 1 });
      }
      if (req.method === "POST" && req.url === "/v1/freefall/runs") {
        return send(201, { id: "run-1", ...parsed });
      }
      return send(404, { error: { code: "NOT_FOUND", message: "route not found" } });
    });
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve({ server, state, port: server.address().port })));
}

test("requiresApproval classifies risky/destructive actions", () => {
  assert.equal(requiresApproval({ risk: "risky" }), true);
  assert.equal(requiresApproval({ actionKind: "destructive" }), true);
  assert.equal(requiresApproval({ actionKind: "phone_type_text" }), true);
  assert.equal(requiresApproval({ risk: "safe", actionKind: "read" }), false);
});

test("dry-run executes no side effects and consumes no ticket", async () => {
  let actionCalls = 0;
  const result = await executeWithPolicy({
    client: { consumeTicket: () => { throw new Error("must not consume in dry-run"); } },
    mode: "dry-run", runId: "run-1", actionKind: "destructive", risk: "risky",
    action: () => { actionCalls += 1; return "done"; },
  });
  assert.equal(result.executed, false);
  assert.equal(result.ok, true);
  assert.equal(actionCalls, 0);
});

test("HMAC ticket gating: issue -> consume -> execute; missing/replay/tampered/expired fail closed", async (t) => {
  const mock = await startMockQuantAi();
  t.after(() => mock.server.close());
  const client = new FreeFallPolicyClient({ baseUrl: `http://127.0.0.1:${mock.port}`, token: "test-bearer" });
  const ticketInput = {
    runId: "run-1", stepId: "step-2", toolName: "phone_type_text", actionKind: "phone_type_text",
    target: "com.example.app", riskTier: "destructive", scope: "once", payload: { text: "hello" },
  };

  const issued = await client.issueTicket(ticketInput);
  assert.ok(issued.ticket.signature);
  assert.equal(issued.decision, "allow");
  assert.equal(mock.state.requests[0].auth, "Bearer test-bearer");

  let actionCalls = 0;
  const ok = await executeWithPolicy({
    client, mode: "drive", runId: "run-1", stepId: "step-2", toolName: "phone_type_text",
    actionKind: "phone_type_text", target: "com.example.app", risk: "destructive",
    ticket: issued.ticket, args: { text: "hello" },
    action: (args) => { actionCalls += 1; return args; },
  });
  assert.equal(ok.executed, true);
  assert.equal(ok.ticketConsumed, true);
  assert.equal(actionCalls, 1);

  // Replay of the already-consumed ticket -> 409, action does not run again.
  await assert.rejects(
    () => executeWithPolicy({
      client, mode: "drive", runId: "run-1", stepId: "step-2", toolName: "phone_type_text",
      actionKind: "phone_type_text", target: "com.example.app", risk: "destructive",
      ticket: issued.ticket, action: () => { actionCalls += 1; },
    }),
    (err) => err instanceof PolicyError && err.status === 409 && err.code === "TICKET_REPLAYED",
  );
  assert.equal(actionCalls, 1);

  // Missing ticket -> fail closed before any consume or action.
  await assert.rejects(
    () => executeWithPolicy({ client, mode: "drive", runId: "run-1", actionKind: "phone_type_text", risk: "risky", action: () => { actionCalls += 1; } }),
    (err) => err instanceof PolicyError && err.code === "TICKET_REQUIRED" && err.status === 428,
  );
  assert.equal(actionCalls, 1);

  // Tampered signature -> rejected.
  const issued2 = await client.issueTicket({ ...ticketInput, target: "com.example.app" });
  const tampered = { ...issued2.ticket, signature: issued2.ticket.signature.replace(/^./, issued2.ticket.signature[0] === "a" ? "b" : "a") };
  await assert.rejects(() => client.consumeTicket({ ticket: tampered, runId: "run-1" }),
    (err) => err instanceof PolicyError && err.status === 403 && err.code === "TICKET_INVALID");

  // Expired ticket -> 410.
  const expired = await client.issueTicket({ ...ticketInput, ttlMs: -1000 });
  await assert.rejects(() => client.consumeTicket({ ticket: expired.ticket, runId: "run-1" }),
    (err) => err instanceof PolicyError && err.status === 410 && err.code === "TICKET_EXPIRED");

  // Client boolean approval is never a ticket.
  await assert.rejects(async () => { await client.consumeTicket({ ticket: true, runId: "run-1" }); },
    (err) => err instanceof PolicyError && err.code === "TICKET_INVALID");

  const rip = await client.ripcord("run-1", "double-escape");
  assert.equal(rip.ok, true);
  assert.deepEqual(mock.state.ripcords, [{ runId: "run-1", reason: "double-escape" }]);
  const run = await client.createRun({ mode: "dry-run" });
  assert.equal(run.id, "run-1");
});

test("QUANT_AI_BASE_URL default is https://ai.quantrinity.in", () => {
  const prev = process.env.QUANT_AI_BASE_URL;
  try {
    delete process.env.QUANT_AI_BASE_URL;
    assert.equal(new FreeFallPolicyClient().baseUrl, "https://ai.quantrinity.in");
  } finally {
    if (prev !== undefined) process.env.QUANT_AI_BASE_URL = prev;
  }
});
