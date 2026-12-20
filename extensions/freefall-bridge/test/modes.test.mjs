import test from "node:test";
import assert from "node:assert/strict";
import { MODES, DEFAULT_MODE, normalizeMode, gateAction, planForMode, executeInMode } from "../src/modes.mjs";

test("four modes exist and default is dry-run", () => {
  assert.deepEqual([...MODES], ["dry-run", "guide", "background", "drive"]);
  assert.equal(DEFAULT_MODE, "dry-run");
  assert.equal(normalizeMode(undefined), "dry-run");
  assert.equal(normalizeMode("DRIVE"), "drive");
  assert.throws(() => normalizeMode("yolo"), /unknown execution mode/);
});

test("dry-run allows planning but executes no side effects", () => {
  const actions = [{ do: "click", target: "Save" }, { do: "type", text: "hello" }];
  const gate = gateAction("dry-run", actions[0]);
  assert.equal(gate.allowed, true);
  assert.equal(gate.postsInput, false);
  assert.equal(gate.sideEffects, false);
  const sinkCalls = [];
  const out = executeInMode("dry-run", actions, (a) => sinkCalls.push(a));
  assert.equal(out.executed, false);
  assert.equal(out.sideEffects, false);
  assert.equal(out.planned.length, 2);
  assert.equal(sinkCalls.length, 0);
});

test("guide never acts but allows point/draw/wait/observe", () => {
  for (const verb of ["click", "type", "key", "open", "scroll", "drag"]) {
    const gate = gateAction("guide", { do: verb });
    assert.equal(gate.allowed, false, `${verb} must be refused in guide`);
    assert.match(gate.reason, /guide mode never acts/);
  }
  for (const verb of ["point", "draw", "ink", "highlight", "wait", "observe"]) {
    assert.equal(gateAction("guide", { do: verb }).allowed, true, `${verb} should be allowed in guide`);
  }
  assert.throws(() => planForMode("guide", [{ do: "click" }]), /guide mode never acts/);
  const sinkCalls = [];
  const out = executeInMode("guide", [{ do: "point", target: "Save" }], (a) => sinkCalls.push(a));
  assert.equal(out.executed, false);
  assert.equal(sinkCalls.length, 0);
});

test("background refuses focus-stealing and drive-only actions", () => {
  assert.equal(gateAction("background", { do: "click", needsFocus: true }).allowed, false);
  assert.equal(gateAction("background", { do: "type", requiresDrive: true }).allowed, false);
  assert.equal(gateAction("background", { do: "click" }).allowed, true);
  const sinkCalls = [];
  const out = executeInMode("background", [{ do: "click" }], (a) => sinkCalls.push(a));
  assert.equal(out.executed, true);
  assert.equal(sinkCalls.length, 1);
  assert.equal(sinkCalls[0].sideEffects, true);
  assert.equal(sinkCalls[0].mode, "background");
});

test("drive permits all non-denied work including destructive (ticket enforced upstream)", () => {
  assert.equal(gateAction("drive", { do: "click", needsFocus: true }).allowed, true);
  assert.equal(gateAction("drive", { do: "type", destructive: true }).allowed, true);
  assert.equal(gateAction("background", { do: "type", destructive: true }).allowed, false);
  assert.equal(gateAction("dry-run", { do: "type", destructive: true }).allowed, false);
  const sinkCalls = [];
  const out = executeInMode("drive", [{ do: "type", text: "x" }], (a) => sinkCalls.push(a));
  assert.equal(out.executed, true);
  assert.equal(sinkCalls.length, 1);
});
