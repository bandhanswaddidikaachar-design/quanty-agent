import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { randomBytes } from "node:crypto";

import {
  PROTOCOL_NAME,
  TRANSPORT_DIRECT,
  TRANSPORT_RELAY,
  NoiseError,
  b64uKeyId,
  computerAccept,
  encodePayload1,
  generateKeyPair,
  keyPairFromPrivate,
  newConn,
  phoneHello,
} from "./helpers.mjs";
import {
  admission,
  admissionHash,
  b64u,
  credentialHash,
  keyId,
  psk,
} from "../companion/src/e2e/credentials.ts";
import { BlindRelay, RelayError, Close, makeEndpoint, sha256Base64url } from "../src/blind-relay.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const VECTORS = JSON.parse(readFileSync(join(HERE, "..", "companion", "src", "e2e", "vectors", "v1.json"), "utf8"));

function establishSession({ transport = TRANSPORT_RELAY } = {}) {
  const deviceToken = "omb_test_device_token_for_quanty";
  const credHash = credentialHash(deviceToken);
  const hostId = randomBytes(16);
  const transportKey = generateKeyPair();
  const kId = keyId(transportKey.publicKey);
  const sessionPsk = psk(credHash, kId);
  const adm = admission(credHash, hostId);
  const conn = newConn();
  const hello = phoneHello(
    { remoteStatic: transportKey.publicKey, psk: sessionPsk, transport },
    encodePayload1(conn, "QuantyPhone/1"),
    b64u(conn),
  );
  const accepted = computerAccept(
    { staticKey: transportKey, transport, candidates: [{ id: "device-1", psk: sessionPsk }] },
    hello.message1,
  );
  assert.ok(accepted, "computer must accept a valid phone hello");
  const phoneKeys = hello.finish(accepted.message2);
  const computerKeys = accepted.keys;
  assert.deepEqual(phoneKeys.handshakeHash, computerKeys.handshakeHash);
  return { deviceToken, credHash, hostId, transportKey, kId, psk: sessionPsk, adm, conn, hello, accepted, phoneKeys, computerKeys, transport };
}

test("E2E handshake over relay transport: ciphertext never leaks plaintext on the blind relay", () => {
  const s = establishSession({ transport: TRANSPORT_RELAY });
  const admHashText = admissionHash(s.adm);
  const relay = new BlindRelay({ admitted: [admHashText], hostTokens: ["host-token-1"] });

  const hid = randomBytes(16);
  const opened = relay.phoneOpen({ t: "phone", v: 1, hid: b64u(hid), adm: b64u(s.adm) });
  assert.equal(opened.session.state, "pending");
  // Relay stores only SHA256(adm), never the admission value itself.
  assert.equal(opened.admHash, admHashText);
  assert.equal(sha256Base64url(s.adm), admHashText);

  const attached = relay.hostAuth({ t: "data", v: 1, sid: opened.sid, token: "host-token-1" });
  assert.equal(attached.session.state, "spliced");
  assert.equal(opened.phone.messages.at(-1).t, "ready");
  assert.equal(attached.host.messages.at(-1).t, "ready");

  const plaintext = Buffer.from("Quanty E2E secret: card=4111-1111-1111-1111 NEVER-ON-THE-RELAY-7f3a9c", "utf8");
  const ciphertext = s.phoneKeys.send.seal(plaintext);
  assert.equal(ciphertext.includes(plaintext), false);

  relay.phoneBinary(opened.sid, ciphertext);
  assert.equal(attached.host.frames.length, 1);
  const delivered = attached.host.frames[0];
  assert.deepEqual(delivered, ciphertext);

  // The relay's observable view: forwarded bytes and audit log.
  const relayView = Buffer.concat([delivered, Buffer.from(JSON.stringify(relay.audit))]);
  assert.equal(relayView.toString("utf8").includes("NEVER-ON-THE-RELAY"), false);
  assert.equal(relayView.toString("base64").includes(plaintext.toString("base64")), false);
  assert.equal(relayView.toString("hex").includes(plaintext.toString("hex")), false);
  assert.equal(relayView.toString("utf8").includes("4111-1111"), false);
  assert.equal(relayView.includes(plaintext), false);
  assert.deepEqual(Object.keys(relay.audit.at(-1)).sort(), ["bytes", "ev", "from", "sid"]);
  assert.equal(relay.audit.at(-1).bytes, ciphertext.length);

  const decrypted = s.computerKeys.receive.open(delivered);
  assert.deepEqual(decrypted, plaintext);

  // Reverse direction: computer -> phone is also opaque on the relay.
  const reply = Buffer.from("ACK: received securely on the phone", "utf8");
  const replyCipher = s.computerKeys.send.seal(reply);
  attached.session.fromHost(replyCipher);
  assert.equal(opened.session.forwardedToPhone.length, 1);
  const phoneDelivered = opened.phone.frames[0];
  assert.deepEqual(phoneDelivered, replyCipher);
  assert.equal(phoneDelivered.includes(reply), false);
  assert.equal(phoneDelivered.toString("utf8").includes("ACK: received"), false);
  assert.deepEqual(s.phoneKeys.receive.open(phoneDelivered), reply);
  // Relay audit only saw frame counts/lengths.
  const auditBefore = relay.audit.filter((e) => e.ev === "frame");
  assert.deepEqual(auditBefore.map((e) => e.from), ["phone", "host"]);
  assert.deepEqual(auditBefore.map((e) => e.bytes), [ciphertext.length, replyCipher.length]);
});

test("handshake and tamper failures: wrong PSK, tampered message, tampered ciphertext", () => {
  const s = establishSession();
  const wrongPsk = randomBytes(32);
  assert.equal(
    computerAccept(
      { staticKey: s.transportKey, transport: s.transport, candidates: [{ id: "x", psk: wrongPsk }] },
      s.hello.message1,
    ),
    null,
    "wrong PSK must not accept",
  );

  const tamperedMsg1 = Buffer.from(s.hello.message1);
  tamperedMsg1[tamperedMsg1.length - 20] ^= 0x01;
  assert.equal(
    computerAccept(
      { staticKey: s.transportKey, transport: s.transport, candidates: [{ id: "d", psk: s.psk }] },
      tamperedMsg1,
    ),
    null,
    "tampered message1 must not accept",
  );

  const badMsg2 = Buffer.from(s.accepted.message2);
  badMsg2[badMsg2.length - 5] ^= 0x80;
  const other = establishSession();
  assert.throws(() => other.hello.finish(badMsg2), (err) => err instanceof NoiseError);

  // Correct handshake, then tamper the record ciphertext.
  const record = s.phoneKeys.send.seal(Buffer.from("authentic message", "utf8"));
  const flipped = Buffer.from(record);
  flipped[3] ^= 0x01;
  assert.throws(() => s.computerKeys.receive.open(flipped), (err) => err instanceof NoiseError && err.reason === "aead");
  assert.equal(s.computerKeys.receive.open(record).toString("utf8"), "authentic message");
});

test("relay admission and host token checks fail closed", () => {
  const s = establishSession();
  const relay = new BlindRelay({ admitted: [admissionHash(s.adm)], hostTokens: ["host-token-1"] });
  assert.throws(
    () => relay.phoneOpen({ t: "phone", v: 1, hid: b64u(randomBytes(16)), adm: b64u(randomBytes(32)) }),
    (err) => err instanceof RelayError && err.code === Close.NotFound,
  );
  assert.throws(
    () => relay.phoneOpen({ t: "phone", v: 1, hid: "short", adm: "bad" }),
    (err) => err instanceof RelayError && err.code === Close.Malformed,
  );
  assert.throws(
    () => relay.hostAuth({ t: "auth", v: 1, token: "wrong-token" }),
    (err) => err instanceof RelayError && err.code === Close.TokenInvalid,
  );
  const opened = relay.phoneOpen({ t: "phone", v: 1, hid: b64u(randomBytes(16)), adm: b64u(s.adm) });
  assert.throws(
    () => relay.phoneBinary(opened.sid, Buffer.from([1, 2, 3])),
    (err) => err instanceof RelayError && err.code === Close.NoDataSocket,
  );
  const oversize = new BlindRelay({ admitted: [admissionHash(s.adm)], hostTokens: ["host-token-1"], maxFrameBytes: 8 });
  const o2 = oversize.phoneOpen({ t: "phone", v: 1, hid: b64u(randomBytes(16)), adm: b64u(s.adm) });
  oversize.hostAuth({ t: "data", v: 1, sid: o2.sid, token: "host-token-1" });
  assert.throws(() => oversize.phoneBinary(o2.sid, Buffer.alloc(9)), (err) => err instanceof RelayError && err.code === Close.Malformed);
});

function runVector(vectorKey, transport, tokenKey) {
  const inputs = VECTORS.inputs;
  const expected = VECTORS[vectorKey];
  const transportKey = keyPairFromPrivate(Buffer.from(inputs.transportPrivate, "hex"));
  const credHash = credentialHash(inputs[tokenKey]);
  const kId = keyId(transportKey.publicKey);
  const sessionPsk = psk(credHash, kId);
  const phoneEphemeral = keyPairFromPrivate(Buffer.from(inputs.phoneEphemeralPrivate, "hex"));
  const computerEphemeral = keyPairFromPrivate(Buffer.from(inputs.computerEphemeralPrivate, "hex"));
  assert.equal(expected.transport, transport);
  assert.equal(kId.toString("hex"), VECTORS.V1.keyId);

  const hello = phoneHello(
    { remoteStatic: transportKey.publicKey, psk: sessionPsk, transport, ephemeral: phoneEphemeral },
    Buffer.from(inputs.payload1, "utf8"),
    inputs.connB64u,
  );
  assert.equal(hello.message1.toString("hex"), expected.message1);
  assert.equal(hello.message1.toString("hex").length, expected.message1.length);

  const accepted = computerAccept(
    {
      staticKey: transportKey,
      transport,
      candidates: [{ id: "device", psk: sessionPsk }],
      ephemeral: computerEphemeral,
    },
    hello.message1,
  );
  assert.ok(accepted);
  assert.equal(accepted.message2.toString("hex"), expected.message2);
  const phoneKeys = hello.finish(accepted.message2);
  assert.equal(phoneKeys.kPc.toString("hex"), expected.kPc);
  assert.equal(phoneKeys.kCp.toString("hex"), expected.kCp);
  assert.equal(phoneKeys.handshakeHash.toString("hex"), expected.handshakeHash);
  assert.equal(accepted.keys.kPc.toString("hex"), expected.kPc);
  assert.equal(accepted.keys.kCp.toString("hex"), expected.kCp);
  return { phoneKeys, computerKeys: accepted.keys };
}

test("upstream wire vectors V2 (relay) and V3 (direct) handshakes match byte-for-byte", () => {
  runVector("V2", TRANSPORT_RELAY, "deviceToken");
  runVector("V3", TRANSPORT_DIRECT, "pairingToken");
});

test("upstream wire vector V4 transport records match and decrypt", () => {
  const { phoneKeys, computerKeys } = runVector("V2", TRANSPORT_RELAY, "deviceToken");
  const v4 = VECTORS.V4;
  assert.equal(v4.session, "V2");
  assert.equal(phoneKeys.kPc.toString("hex"), v4.kPc);
  assert.equal(phoneKeys.kCp.toString("hex"), v4.kCp);
  const pc = v4.records.filter((r) => r.direction === "pc");
  assert.ok(pc.length >= 2);
  for (const rec of pc) {
    const frame = Buffer.from(rec.frame, "hex");
    assert.equal(phoneKeys.send.nonce, rec.n);
    const sealed = phoneKeys.send.seal(frame);
    assert.equal(sealed.toString("hex"), rec.record);
    const opened = computerKeys.receive.open(Buffer.from(rec.record, "hex"));
    assert.deepEqual(opened, frame);
  }
  const cp = v4.records.filter((r) => r.direction === "cp");
  for (const rec of cp) {
    const frame = Buffer.from(rec.frame, "hex");
    const sealed = computerKeys.send.seal(frame);
    assert.equal(sealed.toString("hex"), rec.record);
    assert.deepEqual(phoneKeys.receive.open(Buffer.from(rec.record, "hex")), frame);
  }
});
