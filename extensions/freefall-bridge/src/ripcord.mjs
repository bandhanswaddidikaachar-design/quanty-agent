// Double-Escape Ripcord hook: two Escape presses inside the window trigger
// the kill switch once. Mirrors the protocol rule "Esc twice stops everything".

export const DEFAULT_RIPCORD_WINDOW_MS = 1000;

export function isEscapeEvent(event) {
  if (typeof event === "string") return /^(escape|esc)$/i.test(event);
  if (!event || typeof event !== "object") return false;
  return event.key === "Escape" || event.key === "Esc" || event.code === "Escape" || event.type === "escape";
}

export class DoubleEscapeRipcord {
  constructor({ windowMs = DEFAULT_RIPCORD_WINDOW_MS, onRipcord, now = () => Date.now() } = {}) {
    this.windowMs = windowMs;
    this.onRipcord = onRipcord;
    this.now = now;
    this.lastEscapeAt = null;
    this.triggered = 0;
  }

  handleKey(event) {
    if (!isEscapeEvent(event)) return false;
    const t = this.now();
    if (this.lastEscapeAt !== null && t - this.lastEscapeAt <= this.windowMs && t >= this.lastEscapeAt) {
      this.lastEscapeAt = null;
      this.trigger();
      return true;
    }
    this.lastEscapeAt = t;
    return false;
  }

  trigger(detail = {}) {
    this.triggered += 1;
    this.lastEscapeAt = null;
    const info = { reason: "double-escape", at: this.now(), triggerCount: this.triggered, ...detail };
    this.lastResult = typeof this.onRipcord === "function" ? this.onRipcord(info) : info;
    return this.lastResult;
  }

  reset() {
    this.lastEscapeAt = null;
  }
}

// Wires the ripcord hook to a policy client's run cancel endpoint.
export function createRunRipcord({ policyClient, runId, windowMs, now } = {}) {
  const hook = new DoubleEscapeRipcord({
    windowMs,
    now,
    onRipcord: async (detail) => {
      if (!policyClient || typeof policyClient.ripcord !== "function") return detail;
      const response = await policyClient.ripcord(runId, detail.reason);
      return { ...detail, runId, ripcord: response };
    },
  });
  return hook;
}
