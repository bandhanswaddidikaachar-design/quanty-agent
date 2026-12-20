// Client for Agent 4's live quant-ai Free Fall policy gate and HMAC tickets.
// Base URL: QUANT_AI_BASE_URL (default https://ai.quantrinity.in).
// Fail-closed: risky/destructive actions require a server-issued single-use
// approval ticket that is consumed before the action executes.

export const DEFAULT_QUANT_AI_BASE_URL = "https://ai.quantrinity.in";

export class PolicyError extends Error {
  constructor(message, { status = 0, code = "POLICY_ERROR", body = null } = {}) {
    super(message);
    this.name = "PolicyError";
    this.status = status;
    this.code = code;
    this.body = body;
  }
}

export class FreeFallPolicyClient {
  constructor({ baseUrl, token, fetchImpl, timeoutMs = 20_000 } = {}) {
    this.baseUrl = (baseUrl || process.env.QUANT_AI_BASE_URL || DEFAULT_QUANT_AI_BASE_URL).replace(/\/+$/, "");
    this.token = token ?? process.env.QUANT_AI_TOKEN ?? null;
    this.fetchImpl = fetchImpl || ((...args) => fetch(...args));
    this.timeoutMs = timeoutMs;
  }

  async request(method, path, body) {
    const headers = { accept: "application/json" };
    if (body !== undefined) headers["content-type"] = "application/json";
    if (this.token) headers.authorization = `Bearer ${this.token}`;
    let response;
    try {
      response = await this.fetchImpl(`${this.baseUrl}${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(this.timeoutMs),
      });
    } catch (err) {
      throw new PolicyError(`quant-ai request failed: ${err.message}`, { code: "NETWORK_ERROR" });
    }
    const text = await response.text().catch(() => "");
    let payload = null;
    try { payload = text ? JSON.parse(text) : null; } catch { payload = null; }
    if (!response.ok) {
      const err = payload?.error || {};
      throw new PolicyError(err.message || `HTTP ${response.status} ${path}`, {
        status: response.status,
        code: err.code || `HTTP_${response.status}`,
        body: payload,
      });
    }
    return payload;
  }

  createRun(input) {
    return this.request("POST", "/v1/freefall/runs", input);
  }

  getRun(runId) {
    return this.request("GET", `/v1/freefall/runs/${encodeURIComponent(runId)}`);
  }

  async issueTicket(input) {
    const result = await this.request("POST", "/v1/freefall/tickets/issue", input);
    if (!result?.ticket || typeof result.ticket !== "object") {
      throw new PolicyError("ticket issue returned no ticket", { code: "TICKET_INVALID" });
    }
    return result;
  }

  consumeTicket({ ticket, runId, stepId, toolName, actionKind, target } = {}) {
    if (ticket === true || ticket === false || typeof ticket !== "object" || ticket === null) {
      throw new PolicyError("approval ticket object required; a client boolean is never a ticket", {
        status: 400,
        code: "TICKET_INVALID",
      });
    }
    return this.request("POST", "/v1/freefall/tickets/consume", {
      ticket,
      ...(runId ? { runId } : {}),
      ...(stepId ? { stepId } : {}),
      ...(toolName ? { toolName } : {}),
      ...(actionKind ? { actionKind } : {}),
      ...(target !== undefined ? { target } : {}),
    });
  }

  pause(runId, reason) {
    return this.request("POST", `/v1/freefall/runs/${encodeURIComponent(runId)}/pause`, reason ? { reason } : {});
  }

  resume(runId, note) {
    return this.request("POST", `/v1/freefall/runs/${encodeURIComponent(runId)}/resume`, note ? { note } : {});
  }

  steer(runId, instruction) {
    return this.request("POST", `/v1/freefall/runs/${encodeURIComponent(runId)}/steer`, { instruction });
  }

  ripcord(runId, reason = "double-escape") {
    return this.request("POST", `/v1/freefall/runs/${encodeURIComponent(runId)}/ripcord`, { reason });
  }

  blackbox(runId) {
    return this.request("GET", `/v1/freefall/runs/${encodeURIComponent(runId)}/blackbox`);
  }
}

const DESTRUCTIVE_KINDS = new Set(["send", "delete", "purchase", "payment", "execute", "write", "destructive", "risky", "phone_type_text", "phone_open_url", "phone_share"]);

export function requiresApproval({ risk, actionKind, destructive } = {}) {
  if (destructive === true) return true;
  if (typeof risk === "string" && /^(risky|destructive|high|write)$/i.test(risk)) return true;
  if (typeof actionKind === "string" && DESTRUCTIVE_KINDS.has(actionKind.toLowerCase())) return true;
  return false;
}

// Executes `action(args)` only after the server verifies and consumes a
// single-use HMAC ticket. Dry-run never executes or consumes a ticket.
export async function executeWithPolicy({ client, runId, stepId, toolName, actionKind, target, risk, destructive, mode = "dry-run", ticket, args, action }) {
  if (mode === "dry-run") {
    return { ok: true, executed: false, mode, reason: "dry-run posts nothing and consumes no ticket" };
  }
  const needsTicket = requiresApproval({ risk, actionKind, destructive });
  if (!needsTicket) {
    const result = typeof action === "function" ? await action(args) : args;
    return { ok: true, executed: true, mode, ticketConsumed: false, result };
  }
  if (!ticket) {
    throw new PolicyError("approval ticket required for this action", { status: 428, code: "TICKET_REQUIRED" });
  }
  if (!client || typeof client.consumeTicket !== "function") {
    throw new PolicyError("policy client unavailable: cannot consume approval ticket", { status: 503, code: "POLICY_UNAVAILABLE" });
  }
  const consumed = await client.consumeTicket({ ticket, runId, stepId, toolName, actionKind, target });
  const result = typeof action === "function" ? await action(args) : args;
  return { ok: true, executed: true, mode, ticketConsumed: true, consumed, result };
}
