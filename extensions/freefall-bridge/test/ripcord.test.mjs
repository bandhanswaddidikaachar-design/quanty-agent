import test from "node:test";
import assert from "node:assert/strict";
import { DoubleEscapeRipcord, createRunRipcord, isEscapeEvent } from "../src/ripcord.mjs";

test("single Escape does not trigger; two within window triggers once", () => {
  let now = 10_000;
  const fired = [];
  const hook = new DoubleEscapeRipcord({ windowMs: 1000, now: () => now, onRipcord: (d) => fired.push(d) });
  assert.equal(hook.handleKey({ key: "Escape" }), false);
  now += 300;
  assert.equal(hook.handleKey({ key: "Escape" }), true);
  assert.equal(fired.length, 1);
  assert.equal(fired[0].reason, "double-escape");
  assert.equal(hook.triggered, 1);
  now += 200;
  assert.equal(hook.handleKey({ key: "Escape" }), false);
  assert.equal(fired.length, 1);
});

test("two slow escapes outside window do not trigger", () => {
  let now = 0;
  const hook = new DoubleEscapeRipcord({ windowMs: 1000, now: () => now, onRipcord: () => { throw new Error("must not fire"); } });
  assert.equal(hook.handleKey("Escape"), false);
  now = 1001;
  assert.equal(hook.handleKey("Escape"), false);
  now = 2500;
  assert.equal(hook.handleKey("Escape"), false);
  assert.equal(hook.triggered, 0);
});

test("other keys are ignored and escape event shapes are recognized", () => {
  assert.equal(isEscapeEvent({ key: "a" }), false);
  assert.equal(isEscapeEvent({ key: "Escape" }), true);
  assert.equal(isEscapeEvent("ESC"), true);
  const hook = new DoubleEscapeRipcord();
  assert.equal(hook.handleKey({ key: "Enter" }), false);
  assert.equal(hook.handleKey({ key: "Enter" }), false);
  assert.equal(hook.triggered, 0);
});

test("createRunRipcord wires the hook to policyClient.ripcord", async () => {
  const calls = [];
  const policyClient = { ripcord: async (runId, reason) => { calls.push({ runId, reason }); return { ok: true, state: "cancelled" }; } };
  let now = 100;
  const hook = createRunRipcord({ policyClient, runId: "run-123", now: () => now });
  assert.equal(hook.handleKey("Escape"), false);
  now += 250;
  assert.equal(hook.handleKey("Escape"), true);
  const result = await hook.lastResult;
  assert.deepEqual(calls, [{ runId: "run-123", reason: "double-escape" }]);
  assert.equal(result.runId, "run-123");
  assert.equal(result.ripcord.ok, true);
  assert.equal(hook.triggered, 1);
});
