import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { TwoBrainRouter, routeRequest } from "../src/router.mjs";

function startMockBifrost() {
  const calls = [];
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      const parsed = JSON.parse(body || "{}");
      calls.push({ url: req.url, method: req.method, auth: req.headers.authorization, body: parsed });
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({
        model: parsed.model,
        choices: [{ message: { content: parsed.model === "quant-crust" ? "YES" : "1. Do it\n2. Verify" } }],
      }));
    });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, calls, port: server.address().port }));
  });
}

test("routeRequest tiers: fast -> crust, planner -> mantle/core", () => {
  assert.deepEqual([routeRequest({ brain: "fast" }).model, routeRequest({ brain: "fast" }).tier], ["quant-crust", "crust"]);
  assert.deepEqual([routeRequest({ brain: "planner" }).model, routeRequest({ brain: "planner" }).tier], ["quant-mantle", "mantle"]);
  assert.equal(routeRequest({ brain: "planner", complexity: "high" }).model, "quant-core");
  assert.equal(routeRequest({ brain: "planner", complexity: "high" }).tier, "core");
  assert.equal(routeRequest({ brain: "planner", stakes: "high" }).model, "quant-core");
  assert.equal(routeRequest({ brain: "planner", steps: 12 }).model, "quant-core");
  assert.throws(() => routeRequest({ brain: "other" }), /unknown brain/);
});

test("TwoBrainRouter sends decision brain to quant-crust and planner to quant-mantle/core via Bifrost", async (t) => {
  const mock = await startMockBifrost();
  t.after(() => mock.server.close());
  const router = new TwoBrainRouter({ baseUrl: `http://127.0.0.1:${mock.port}/v1`, apiKey: "vk-test" });

  const decision = await router.decide("Ship it?", "tests green");
  assert.equal(decision.tier, "crust");
  assert.equal(decision.model, "quant-crust");
  assert.equal(decision.content, "YES");

  const plan = await router.plan("Add caching", { complexity: "normal" });
  assert.equal(plan.tier, "mantle");
  assert.equal(plan.model, "quant-mantle");

  const hardPlan = await router.plan("Migrate billing", { complexity: "high", stakes: "high" });
  assert.equal(hardPlan.tier, "core");
  assert.equal(hardPlan.model, "quant-core");

  assert.equal(mock.calls.length, 3);
  for (const call of mock.calls) {
    assert.equal(call.url, "/v1/chat/completions");
    assert.equal(call.method, "POST");
    assert.equal(call.auth, "Bearer vk-test");
  }
  assert.deepEqual(mock.calls.map((c) => c.body.model), ["quant-crust", "quant-mantle", "quant-core"]);
  assert.equal(mock.calls[0].body.messages[0].role, "system");
  assert.match(mock.calls[0].body.messages[0].content, /Fast Decision Brain/);
  assert.match(mock.calls[1].body.messages[0].content, /Planner Brain/);
});

test("BIFROST_BASE_URL env override and default base", () => {
  const prev = process.env.BIFROST_BASE_URL;
  try {
    delete process.env.BIFROST_BASE_URL;
    const r1 = new TwoBrainRouter();
    assert.equal(r1.baseUrl, "http://127.0.0.1:8080/v1");
    process.env.BIFROST_BASE_URL = "http://127.0.0.1:9999/v1/";
    const r2 = new TwoBrainRouter();
    assert.equal(r2.baseUrl, "http://127.0.0.1:9999/v1");
  } finally {
    if (prev === undefined) delete process.env.BIFROST_BASE_URL;
    else process.env.BIFROST_BASE_URL = prev;
  }
});

test("TwoBrainRouter surfaces Bifrost errors", async (t) => {
  const server = http.createServer((req, res) => { res.writeHead(429); res.end('{"error":"quota"}'); });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  t.after(() => server.close());
  const router = new TwoBrainRouter({ baseUrl: `http://127.0.0.1:${server.address().port}/v1`, fetchImpl: fetch });
  await assert.rejects(() => router.decide("x"), /HTTP 429/);
});
