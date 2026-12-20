// Two-Brain router for Quanty FreeFall.
// Fast Decision Brain -> quant-crust
// Planner Brain       -> quant-mantle (default) / quant-core (hard or high-stakes planning)
// All model calls go through Bifrost's OpenAI-compatible /v1 surface.

export const DEFAULT_BIFROST_BASE_URL = "http://127.0.0.1:8080/v1";

export const BRAIN_TIERS = Object.freeze({
  crust: Object.freeze({ tier: "crust", model: "quant-crust", brain: "fast", role: "Fast Decision Brain" }),
  mantle: Object.freeze({ tier: "mantle", model: "quant-mantle", brain: "planner", role: "Planner Brain" }),
  core: Object.freeze({ tier: "core", model: "quant-core", brain: "planner", role: "Planner Brain (deep)" }),
});

export function routeRequest({ brain = "fast", complexity = "normal", stakes = "normal", steps = 1 } = {}) {
  if (brain === "fast" || brain === "decision") {
    return { ...BRAIN_TIERS.crust };
  }
  if (brain === "planner" || brain === "plan") {
    const hard = complexity === "high" || complexity === "complex" || stakes === "high" || steps > 8;
    return hard ? { ...BRAIN_TIERS.core } : { ...BRAIN_TIERS.mantle };
  }
  throw new Error(`unknown brain '${brain}' (expected 'fast' or 'planner')`);
}

export class TwoBrainRouter {
  constructor({ baseUrl, apiKey, fetchImpl, timeoutMs = 60_000 } = {}) {
    this.baseUrl = (baseUrl || process.env.BIFROST_BASE_URL || DEFAULT_BIFROST_BASE_URL).replace(/\/+$/, "");
    this.apiKey = apiKey ?? process.env.BIFROST_VIRTUAL_KEY ?? process.env.QUANT_AI_API_KEY ?? null;
    this.fetchImpl = fetchImpl || ((...args) => fetch(...args));
    this.timeoutMs = timeoutMs;
  }

  async complete(messages, { brain = "fast", complexity, stakes, steps, temperature = 0.2, maxTokens = 700 } = {}) {
    const route = routeRequest({ brain, complexity, stakes, steps });
    const headers = { "content-type": "application/json" };
    if (this.apiKey) headers.authorization = `Bearer ${this.apiKey}`;
    const response = await this.fetchImpl(`${this.baseUrl}/chat/completions`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        model: route.model,
        messages,
        temperature,
        max_tokens: maxTokens,
      }),
      signal: AbortSignal.timeout(this.timeoutMs),
    });
    if (!response.ok) {
      const text = await response.text().catch(() => "");
      throw new Error(`bifrost ${route.model} failed: HTTP ${response.status} ${text.slice(0, 300)}`);
    }
    const data = await response.json();
    const content = data?.choices?.[0]?.message?.content ?? "";
    return { ...route, model: data.model || route.model, content, raw: data };
  }

  // Fast Decision Brain: quick, low-latency decision / classification / yes-no.
  async decide(task, context = "") {
    const messages = [
      { role: "system", content: "You are the Quanty Fast Decision Brain. Answer briefly with a decision and one-line reason." },
      { role: "user", content: context ? `${task}\n\nContext:\n${context}` : task },
    ];
    return this.complete(messages, { brain: "fast", maxTokens: 300, temperature: 0 });
  }

  // Planner Brain: step-by-step plan; escalates to quant-core for hard/high-stakes work.
  async plan(task, { context = "", complexity = "normal", stakes = "normal", steps = 1 } = {}) {
    const messages = [
      { role: "system", content: "You are the Quanty Planner Brain. Produce a concise, ordered plan with explicit verification for each step." },
      { role: "user", content: context ? `${task}\n\nContext:\n${context}` : task },
    ];
    return this.complete(messages, { brain: "planner", complexity, stakes, steps, maxTokens: 1200, temperature: 0.2 });
  }
}
