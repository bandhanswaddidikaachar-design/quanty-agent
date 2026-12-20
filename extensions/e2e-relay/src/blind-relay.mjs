// Blind relay for OpenMausBot OSS E2E wire v1 (Apache-2.0 sources only).
// The relay validates admission/token control messages and splices binary
// frames byte-for-byte. It never has session keys and never parses, decrypts,
// or logs frame payloads.

import { randomBytes } from "node:crypto";
import { Close, SUBPROTOCOL, decodeB64u, parseAuth, parseData, parsePhoneHello, sha256 } from "../relay/src/wire.ts";
import { admissionHash } from "../companion/src/e2e/credentials.ts";

export { SUBPROTOCOL, Close };

export class RelayError extends Error {
  constructor(message, code = Close.Malformed) {
    super(message);
    this.name = "RelayError";
    this.code = code;
  }
}

function asObject(message) {
  if (message && typeof message === "object" && !Buffer.isBuffer(message) && !ArrayBuffer.isView(message)) return message;
  try {
    return JSON.parse(Buffer.from(message).toString("utf8"));
  } catch {
    throw new RelayError("malformed JSON control message", Close.Malformed);
  }
}

export class BlindRelaySession {
  constructor({ relay, hid, admHash, phone }) {
    this.relay = relay;
    this.sid = randomBytes(16).toString("base64url");
    this.hid = hid;
    this.admHash = admHash;
    this.phone = phone;
    this.host = null;
    this.state = "pending";
    this.upBytes = 0;
    this.downBytes = 0;
    this.forwardedToHost = [];
    this.forwardedToPhone = [];
  }

  attachHost(host) {
    if (this.state !== "pending") throw new RelayError("session already spliced or closed", Close.Malformed);
    this.host = host;
    this.state = "spliced";
    this.host.receive({ t: "ready", sid: this.sid });
    this.phone.receive({ t: "ready", sid: this.sid });
    this.relay.audit.push({ ev: "session.spliced", sid: this.sid, hid8: this.hid.slice(0, 8) });
    return { t: "ready", sid: this.sid };
  }

  fromPhone(frame) {
    if (this.state !== "spliced") throw new RelayError("session not spliced", Close.NoDataSocket);
    const bytes = Buffer.from(frame);
    if (bytes.length > this.relay.maxFrameBytes) {
      this.close(Close.Malformed);
      throw new RelayError("frame exceeds max size", Close.Malformed);
    }
    if (!this.host || !this.host.active) throw new RelayError("host data socket gone", Close.NoDataSocket);
    this.upBytes += bytes.length;
    this.forwardedToHost.push(bytes);
    this.relay.audit.push({ ev: "frame", sid: this.sid, from: "phone", bytes: bytes.length });
    this.host.receiveBytes(bytes);
    return bytes;
  }

  fromHost(frame) {
    if (this.state !== "spliced") throw new RelayError("session not spliced", Close.NoDataSocket);
    const bytes = Buffer.from(frame);
    if (bytes.length > this.relay.maxFrameBytes) {
      this.close(Close.Malformed);
      throw new RelayError("frame exceeds max size", Close.Malformed);
    }
    if (!this.phone || !this.phone.active) throw new RelayError("phone socket gone", Close.NoDataSocket);
    this.downBytes += bytes.length;
    this.forwardedToPhone.push(bytes);
    this.relay.audit.push({ ev: "frame", sid: this.sid, from: "host", bytes: bytes.length });
    this.phone.receiveBytes(bytes);
    return bytes;
  }

  close(code = Close.normal, reason = "") {
    if (this.state === "closed") return;
    this.state = "closed";
    this.phone?.close(code, reason);
    this.host?.close(code, reason);
    this.relay.sessions.delete(this.sid);
    this.relay.audit.push({ ev: "session.closed", sid: this.sid, code, up: this.upBytes, down: this.downBytes });
  }
}

export function makeEndpoint() {
  const endpoint = {
    active: true,
    messages: [],
    frames: [],
    closed: null,
    receive(msg) { this.messages.push(msg); },
    receiveBytes(bytes) { this.frames.push(Buffer.from(bytes)); },
    close(code, reason) { this.active = false; this.closed = { code, reason }; },
  };
  return endpoint;
}

export class BlindRelay {
  constructor({ admitted = [], hostTokens = new Set(), maxFrameBytes = 65_535, now = () => Date.now() } = {}) {
    this.admitted = new Set(admitted);
    this.hostTokens = hostTokens instanceof Set ? hostTokens : new Set(hostTokens);
    this.maxFrameBytes = maxFrameBytes;
    this.sessions = new Map();
    this.sessionsByHid = new Map();
    this.audit = [];
    this.now = now;
  }

  // Relay validates the phone hello and checks SHA256(adm) against the
  // admission set. The plaintext adm value is never stored or logged.
  phoneOpen(rawHello) {
    const hello = asObject(rawHello);
    const parsed = parsePhoneHello(hello);
    if (!parsed) {
      this.audit.push({ ev: "phone.rejected", reason: "malformed" });
      throw new RelayError("malformed phone hello", Close.Malformed);
    }
    const admHash = Buffer.from(admissionHash(parsed.adm), "base64url");
    const admitted = this.admitted.has(admissionHash(parsed.adm));
    if (!admitted) {
      this.audit.push({ ev: "phone.rejected", reason: "not_admitted" });
      throw new RelayError("phone not admitted", Close.NotFound);
    }
    const phone = makeEndpoint();
    const session = new BlindRelaySession({ relay: this, hid: parsed.hidText, admHash, phone });
    this.sessions.set(session.sid, session);
    const list = this.sessionsByHid.get(parsed.hidText) || [];
    list.push(session);
    this.sessionsByHid.set(parsed.hidText, list);
    this.audit.push({ ev: "phone.waiting", hid8: parsed.hidText.slice(0, 8) });
    return { sid: session.sid, session, phone, admHash: Buffer.from(admHash).toString("base64url") };
  }

  phoneBinary(sid, frame) {
    const session = this.sessions.get(sid);
    if (!session) throw new RelayError("session not found", Close.NotFound);
    return session.fromPhone(frame);
  }

  hostAuth(rawAuth) {
    const msg = asObject(rawAuth);
    if (msg.t === "auth") {
      const token = parseAuth(msg);
      if (!token || !this.hostTokens.has(token)) throw new RelayError("host token invalid", Close.TokenInvalid);
      return { ok: true };
    }
    if (msg.t === "data") {
      const parsed = parseData(msg);
      if (!parsed || !this.hostTokens.has(parsed.token)) throw new RelayError("host token invalid", Close.TokenInvalid);
      const session = this.sessions.get(parsed.sid);
      if (!session) throw new RelayError("session not found", Close.NotFound);
      const host = makeEndpoint();
      session.attachHost(host);
      return { sid: session.sid, session, host };
    }
    throw new RelayError("unknown host control message", Close.Malformed);
  }

  admit(rawAdmit) {
    const msg = asObject(rawAdmit);
    if (msg.t !== "admit" || !Array.isArray(msg.set)) throw new RelayError("malformed admit", Close.Malformed);
    const next = new Set();
    for (const entry of msg.set) {
      const bytes = decodeB64u(entry, 32);
      if (!bytes) throw new RelayError("malformed admit entry", Close.Malformed);
      next.add(entry);
    }
    this.admitted = next;
    return { ok: true, count: next.size };
  }

  closeAll(code = 1001) {
    for (const session of [...this.sessions.values()]) session.close(code, "relay shutdown");
  }
}

export function sha256Base64url(bytes) {
  return Buffer.from(sha256(Buffer.from(bytes))).toString("base64url");
}
