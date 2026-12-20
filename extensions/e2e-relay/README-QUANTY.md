# Quanty E2E Relay — OSS-only blind relay (Apache-2.0)

Sources extracted ONLY from Apache-2.0 OpenMausBot OSS folders (commit
`cb92e03f8a85a0213c9b12f530f21c0baa35006b`):

- `packages/phone-protocol/` — `src/wire.ts`, `package.json`
- `relay/` — `src/{wire,splice,token,limits,context,server,socket,phone,hosts,config}.ts`, `package.json`
- `companion/src/e2e/` — client handshake (`noise.ts`, `credentials.ts`, `yamux.ts`, `session.ts`, `descriptor.ts`, `direct.ts`, `phone.ts`, `ws-server.ts`, `origin.ts`, `registry.ts`, `README.md`, `vectors/v1.json`)
- `electron/android-transport.mjs`
- Upstream `LICENSE` and `NOTICE` (kept verbatim)

The commercial source-available folder of the upstream repository was **never
checked out, cloned, copied, or referenced**. A recursive grep for the excluded
commercial folder path over this directory returns 0 hits (verified in Wave 48
Agent 5 / firewall gate).

## What is added for Quanty

- `src/blind-relay.mjs` — runnable Node ESM blind relay port of the upstream
  relay wire/splice contract: validates `{t:"phone"}` admission (stores only
  `SHA256(adm)`), validates host token/data messages, splices binary frames
  byte-for-byte, enforces max frame size, and records only metadata
  (`ev`, `sid`, `from`, `bytes`) in the audit log. It never holds session keys
  and never parses or logs E2E frame payloads.
- `test/e2e-relay.test.mjs` — proves:
  1. Real `Noise_NKpsk0_P256_AESGCM_SHA256` handshake between phone and computer.
  2. Encrypting a plaintext message yields ciphertext; forwarding it through
     `BlindRelay` delivers identical bytes; relay-forwarded bytes and audit log
     contain no plaintext substring (utf8/base64/hex); computer decrypts back to
     the original plaintext; reverse direction likewise.
  3. Wrong PSK, tampered handshake messages, and tampered record ciphertext fail
     closed (`NoiseError`).
  4. Non-admitted phones, bad hello, bad host token, unspliced frames, and
     oversized frames are rejected with the upstream close codes.
  5. Upstream wire vectors `V2` (relay), `V3` (direct), and `V4` transport
     records match byte-for-byte.

## Run

Requires Node >= 22.18 (native TypeScript type stripping; verified on Node 24).

```bash
cd quanty-agent/extensions/e2e-relay
npm.cmd test        # or: node --test test/*.test.mjs
```

## License

Apache-2.0 (upstream LICENSE + NOTICE preserved). `src/blind-relay.mjs` and the
tests are derivative work of the Apache-2.0 relay protocol and are distributed
under the same license.
