// Four execution modes from the Free Fall protocol: dry-run (default),
// guide, background, drive. Fail-closed: unknown modes are rejected and
// dry-run never produces side effects.

export const MODES = Object.freeze(["dry-run", "guide", "background", "drive"]);
export const DEFAULT_MODE = "dry-run";

export const MODE_RULES = Object.freeze({
  "dry-run": Object.freeze({
    postsInput: false,
    sideEffects: false,
    description: "Plans every command and reports what it would do; posts nothing.",
    allow: null,
  }),
  guide: Object.freeze({
    postsInput: false,
    sideEffects: false,
    description: "Explains, points and draws on screen; never clicks, types or opens anything.",
    allow: Object.freeze(["point", "draw", "ink", "highlight", "circle", "arrow", "label", "answer", "say", "wait", "observe", "assert"]),
  }),
  background: Object.freeze({
    postsInput: true,
    sideEffects: true,
    description: "Acts inside the target app without moving the user's pointer or stealing focus.",
    allow: null,
    deny: Object.freeze(["focus", "drive_only", "move_pointer"]),
  }),
  drive: Object.freeze({
    postsInput: true,
    sideEffects: true,
    description: "Uses the real mouse and keyboard; the user can take over at any time.",
    allow: null,
  }),
});

export const GUIDE_VERBS = MODE_RULES.guide.allow;

export function normalizeMode(mode) {
  if (mode === undefined || mode === null || mode === "") return DEFAULT_MODE;
  const value = String(mode).toLowerCase();
  if (!MODES.includes(value)) throw new Error(`unknown execution mode '${mode}' (expected ${MODES.join(", ")})`);
  return value;
}

export function gateAction(mode, action = {}) {
  const normalized = normalizeMode(mode);
  const rules = MODE_RULES[normalized];
  const verb = String(action.do || action.action || action.verb || "").toLowerCase();
  const needsFocus = action.needsFocus === true;
  const requiresDrive = action.requiresDrive === true || action.driveOnly === true;

  if (normalized === "guide" && !rules.allow.includes(verb)) {
    return { allowed: false, mode: normalized, reason: `guide mode never acts: refused '${verb}'` };
  }
  if (normalized === "background" && (needsFocus || requiresDrive)) {
    return { allowed: false, mode: normalized, reason: `background mode refuses focus-stealing/drive-only action '${verb}'` };
  }
  if (action.destructive === true && normalized !== "drive") {
    return { allowed: false, mode: normalized, reason: `destructive action '${verb}' requires drive mode and an approval ticket` };
  }
  return { allowed: true, mode: normalized, postsInput: rules.postsInput, sideEffects: rules.sideEffects };
}

export function planForMode(mode, actions) {
  const normalized = normalizeMode(mode);
  const planned = [];
  for (const action of actions) {
    const gate = gateAction(normalized, action);
    if (!gate.allowed) throw new Error(gate.reason);
    planned.push({ ...action, mode: normalized, sideEffects: MODE_RULES[normalized].sideEffects });
  }
  return { mode: normalized, sideEffects: MODE_RULES[normalized].sideEffects, planned };
}

// Executes actions only when the mode permits side effects. Dry-run and guide
// return the plan without ever invoking `sink`.
export function executeInMode(mode, actions, sink) {
  const normalized = normalizeMode(mode);
  const plan = planForMode(normalized, actions);
  const rules = MODE_RULES[normalized];
  if (!rules.sideEffects || typeof sink !== "function") {
    return { ...plan, executed: false };
  }
  const results = plan.planned.map((action) => sink(action));
  return { ...plan, executed: true, results };
}
