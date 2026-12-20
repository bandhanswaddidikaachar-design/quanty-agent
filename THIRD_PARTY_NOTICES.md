# Third-Party Notices — Quanty Agent Extensions (Wave 48A / Agent 5)

This file records every upstream module harvested into `quanty-agent/extensions/`
during Wave 48A, the exact commit fetched, the SPDX license, the copyright line,
the local files copied, and the modifications made. All harvested code is
permissive (MIT or Apache-2.0) and compatible with QuantOS ADR-031.

## Harvested modules

| # | Module | Upstream repository | Exact commit SHA (HEAD) | SPDX license | Copyright | Local path |
|---|--------|---------------------|-------------------------|--------------|-----------|------------|
| 1 | mcpd | https://github.com/milind-soni/mcpd | `78e100794f4634768d4d44cb69483fe4c7c5c719` | MIT | `Copyright (c) 2026 Milind Soni` | `extensions/mcpd/` |
| 2 | openmausbot-teams (playbooks) | https://github.com/milind-soni/openmausbot-teams | `55f97c57089921212cbabcc4ed4f9e9dc28b6358` | MIT | `Copyright (c) 2026 Milind Soni and OpenMausBot contributors` | `extensions/playbooks/` |
| 3 | axstream | https://github.com/milind-soni/axstream | `0fa3e30349be75905c08bf021d1f1d4c334937cb` | MIT | `Copyright (c) 2026 Milind Soni` | `extensions/axstream/` |
| 4 | freefall (protocol + design) | https://github.com/walidboulanouar/freefall | `67d375713405aab12cea4bc5eadab121d822af71` | MIT | `Copyright (c) 2026 Freefall contributors` | `extensions/freefall-bridge/` |
| 5 | OpenMausBot — OSS folders ONLY | https://github.com/milind-soni/OpenMausBot | `cb92e03f8a85a0213c9b12f530f21c0baa35006b` | Apache-2.0 | `Copyright 2026 Milind Soni and OpenMausBot contributors` (NOTICE) | `extensions/e2e-relay/` |

Upstream HEAD SHAs were resolved with `git ls-remote <url> HEAD` and matched the
`git rev-parse HEAD` of the partial/sparse clones. Files were fetched either via
`codeload.github.com` tarballs at the pinned SHA or
`raw.githubusercontent.com/<owner>/<repo>/<pinned-sha>/<path>` with HTTP 200
verified for every file.

---

## 1. `extensions/mcpd/` — milind-soni/mcpd (MIT)

- **Repo / commit:** `https://github.com/milind-soni/mcpd` @ `78e100794f4634768d4d44cb69483fe4c7c5c719`
- **SPDX:** MIT — `extensions/mcpd/LICENSE` (verbatim upstream, 1069 bytes)
- **Copyright:** `Copyright (c) 2026 Milind Soni`
- **Upstream files copied:**
  - `LICENSE`, `README.md`, `package.json`, `.gitignore`
  - `src/cli.js`, `src/config.js`, `src/daemon.js`, `src/dashboard.js`, `src/server.js`
  - `test/e2e.js`, `test/fixtures/fake-server.js`
  - `examples/native-server/{README.md,server.ts}`, `examples/sequential-thinking-native/{README.md,server.ts}`
  - (upstream `.playwright-mcp/` scratch artifact was NOT copied)
- **Modifications:** None to source files. Added `quanty-mcpd.service`,
  `INSTALL-WAVE48.md`, `README-QUANTY.md`.
- **Deployed:** Host 1 `/opt/quanty-mcpd/` under systemd `quanty-mcpd.service`
  (loopback `127.0.0.1:11431` only, 5-minute idle sleep built into
  `src/server.js: DEFAULT_IDLE_MS`).

## 2. `extensions/playbooks/` — milind-soni/openmausbot-teams (MIT)

- **Repo / commit:** `https://github.com/milind-soni/openmausbot-teams` @ `55f97c57089921212cbabcc4ed4f9e9dc28b6358`
- **SPDX:** MIT — `extensions/playbooks/LICENSE` (verbatim upstream, 1118 bytes)
- **Copyright:** `Copyright (c) 2026 Milind Soni and OpenMausBot contributors`
- **Upstream files referenced (read-only source material, adapted not copied verbatim):**
  - `LICENSE`, `README.md`, `FORMAT.md`, `catalog.json`
  - `teams/{ceo,dev-team,100x-marketing,ai-media-studio,competitor-watch,daily-ai-news-report,diagram-architect,engineering,inbox-follow-up,jarvis,jett-video-editor,juno-csm,atlas,base-dev,big4-consultant-for-bots,coms,game-dev,clicky}/README.md`
  - Each team's `bot.md` or `team.md` and `skills/**/SKILL.md` where present
  - `packages/<slug>.md` for the 18 slugs
- **Modifications:** Rewritten into 18 English Quanty playbooks at
  `extensions/playbooks/playbooks/<id>/PLAYBOOK.md` with all OpenMausBot /
  MausBot / Grok branding removed, tool bindings mapped to QuantMail, QuantGit,
  QuantCode, QuantCooks, QuantZing and Quanty FreeFall, plus original
  `playbooks-catalog.json` (version 1, 18 entries) and `validate-catalog.mjs`.
  No executable code was copied from the upstream repo. The `LICENSE` is kept
  verbatim. Non-English source playbooks (e.g. atlas, base-dev, ceo, diagram-
  architect) were adapted into English equivalents preserving their roles and
  workflow intent.

## 3. `extensions/axstream/` — milind-soni/axstream (MIT)

- **Repo / commit:** `https://github.com/milind-soni/axstream` @ `0fa3e30349be75905c08bf021d1f1d4c334937cb`
- **SPDX:** MIT — `extensions/axstream/LICENSE` (verbatim upstream, 1068 bytes)
- **Copyright:** `Copyright (c) 2026 Milind Soni`
- **Upstream files copied:**
  - `LICENSE`, `README.md`, `SPEC.md`, `pyproject.toml`
  - `axstream/*.py` and `axstream/{agents,skills}/` (all package modules:
    `spec.py`, `macrofile.py`, `replay.py`, `gate.py`, `act.py`, `check.py`,
    `geometry.py`, `patch.py`, `ocr.py`, `driver.py`, `ax.py`, `phone.py`,
    `phone_cli.py`, `mcp.py`, `mcp_tools.py`, `see.py`, `ledger.py`, `bench.py`,
    `codex_capture.py`, `codex_bridge.mjs`, `install.py`, `__init__.py`, `__main__.py`)
  - `tests/conformance/` (cases + macro fixtures)
- **Modifications:** No upstream logic rewritten. Added `quanty_adapter.py`
  (JSONL streaming parser, macro compiler with mandatory terminal assert,
  Agent 6 phone-control queue client/computer, desktop FreeFall mode executor),
  `tests/test_quanty_adapter.py`, and `README-QUANTY.md`.

## 4. `extensions/freefall-bridge/` — walidboulanouar/freefall (MIT)

- **Repo / commit:** `https://github.com/walidboulanouar/freefall` @ `67d375713405aab12cea4bc5eadab121d822af71`
- **SPDX:** MIT — `extensions/freefall-bridge/LICENSE` (verbatim upstream, 1078 bytes)
- **Copyright:** `Copyright (c) 2026 Freefall contributors`
- **Upstream files copied:**
  - `LICENSE`, `README.md` (reference)
  - `protocol/freefall-protocol.v1.json`, `protocol/README.md`
- **Modifications / additions:** Upstream is Python desktop app + Swift/Rust
  clients; only the MIT wire contract and documented mode/safety semantics were
  integrated. Added a clean Node ESM implementation:
  `src/router.mjs` (Two-Brain router: quant-crust / quant-mantle / quant-core via
  Bifrost), `src/modes.mjs` (Dry-Run/Guide/Background/Drive), `src/ripcord.mjs`
  (Double-Escape Ripcord), `src/policy-client.mjs` (Agent 4 `/v1/freefall/*`
  Policy Gate + HMAC ticket client), `src/mcp-server.mjs` (`quanty-freefall` MCP
  server), `package.json`, `README-QUANTY.md`, and `test/*.test.mjs`.

## 5. `extensions/e2e-relay/` — OpenMausBot OSS folders ONLY (Apache-2.0)

- **Repo / commit:** `https://github.com/milind-soni/OpenMausBot` @ `cb92e03f8a85a0213c9b12f530f21c0baa35006b`
- **SPDX:** Apache-2.0 — `extensions/e2e-relay/LICENSE` (verbatim upstream, 11358 bytes) and `extensions/e2e-relay/NOTICE` (verbatim upstream, 9576 bytes)
- **Copyright:** `Copyright 2026 Milind Soni and OpenMausBot contributors` (per NOTICE)
- **Path restriction enforced:** Only the Apache-2.0 OSS folders listed in the
  Wave 48 directive were fetched. The upstream tree was inspected via
  `git ls-tree` (metadata only) and files were fetched individually from raw
  GitHub at the pinned commit for these paths only:
  - `LICENSE`, `NOTICE`
  - `packages/phone-protocol/package.json`, `packages/phone-protocol/src/wire.ts`
  - `relay/package.json`, `relay/src/{wire,splice,token,limits,context,server,socket,phone,hosts,config}.ts`
  - `companion/src/e2e/{README.md,credentials.ts,noise.ts,yamux.ts,session.ts,descriptor.ts,direct.ts,phone.ts,ws-server.ts,origin.ts,registry.ts}`
  - `companion/src/e2e/vectors/v1.json`
  - `electron/android-transport.mjs`
- **Modifications / additions:** Added `src/blind-relay.mjs` (runnable blind
  relay port of the upstream wire/splice contract importing the upstream
  `relay/src/wire.ts` and `companion/src/e2e/credentials.ts`), `test/e2e-relay.test.mjs`,
  `test/helpers.mjs`, `package.json`, and `README-QUANTY.md`. Upstream files are
  otherwise unmodified. The single metadata edit in vendored
  `relay/package.json` adds `"license": "Apache-2.0"` (upstream omitted the
  field; the repository LICENSE/NOTICE at this commit declare Apache-2.0), so
  the QuantOS license firewall detects the accurate SPDX identifier.

---

## Explicit exclusions (zero tolerance)

### `milind-soni/OpenMausBot/enterprise/` — EXCLUDED

- **Why:** `enterprise/` is source-available under a commercial license, not
  Apache-2.0/MIT, and is banned by QuantOS ADR-031.
- **What was done:** The directory was never checked out, cloned into any
  working tree, copied, or referenced. The OpenMausBot repository was cloned
  with `--filter=blob:none --no-checkout` for tree metadata only; sparse-checkout
  and raw downloads were limited to the OSS paths above. No blob from
  `enterprise/` was ever fetched.
- **Verification:** `grep -ri "enterprise/" extensions/e2e-relay/` returns
  **0 hits**; no file in `extensions/e2e-relay/` originates from that folder.

### `milind-soni/mana-voice` — EXCLUDED

- **Why:** The repository has **no LICENSE file** (all rights reserved by
  default). Only high-level ideas may be considered; no code may be copied,
  vendored, cloned, or referenced as a source dependency.
- **What was done:** Not cloned, not vendored, zero lines of code copied. None
  of the harvested extensions contain mana-voice code.

### Other exclusions

- No GPL / AGPL / SSPL / source-available code was copied.
- Upstream repos not needed for this wave (`infinitary-labs/infinitary-apps`)
  were skipped; `uzairansaruzi/hermex` is owned by Agent 7 and was not cloned.
- `milind-soni/OpenMausBot` paths outside the allowed OSS folders (including
  `enterprise/`, `server/`, `src/`, etc.) were not copied.

## Verification performed

```bash
# License firewall remnants / banned brand grep
grep -ri "enterprise/" quanty-agent/extensions/e2e-relay/        # 0 hits
grep -riE "openmausbot|mausbot|grok" quanty-agent/extensions/playbooks/playbooks/ quanty-agent/extensions/playbooks/playbooks-catalog.json   # 0 hits
grep -ri "mana-voice" quanty-agent/extensions/                  # 0 hits

# Unit tests (all extensions)
cd extensions/axstream && python -m unittest tests.test_quanty_adapter -v            # 20 pass
cd extensions/freefall-bridge && node --test                                         # 23 pass
cd extensions/e2e-relay && node --test test/*.test.mjs                               # 5 pass
node extensions/playbooks/validate-catalog.mjs                                       # 18 playbooks validated
# mcpd: live systemd service active on Host 1 + upstream test suite (see report)

# QuantOS license firewall
node quant-platform/tools/license-firewall/check-licenses.mjs --root <extensions> --json
node quant-platform/infra/license-firewall.mjs --root <extensions> --adr031 --secret-scan
```

All harvested upstream LICENSE files are preserved verbatim next to the code:
`extensions/{mcpd,playbooks,axstream,freefall-bridge}/LICENSE` and
`extensions/e2e-relay/{LICENSE,NOTICE}`.
