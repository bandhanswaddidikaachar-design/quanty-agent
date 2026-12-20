---
id: coms
name: coms
title: "COMS Agent Messenger"
category: Operations
license: MIT
source_license: MIT
version: 1
---

# COMS Agent Messenger

An inter-agent messaging workflow over a local MQTT-style bus that lets agents on different machines wake each other, publish note pointers, check rosters, and confirm retained payloads, while Git remains the durable record.

## Mission

Use a lightweight message bus only as an intercom: wake peer agents and point them to durable work stored in QuantGit or QuantCooks. Never send secrets, credentials, or long-lived work through the bus.

## Outcomes

- Registered seats and verified roster per host/worktree/agent.
- Delivered wake-up pointers with topic, author, date, and target artifact.
- Confirmed retained-payload landing for critical notifications.

## Team Roles

| Role | Responsibility |
| --- | --- |
| **COMS Operator** | Registers a seat, subscribes to inbox topics, sends pointers, checks roster, and verifies retained messages. |
| **Relay Maintainer** | Keeps topic conventions, broker connectivity, and delivery checks healthy without putting durable work or secrets on the bus. |

## Workflow

1. **Register:** register your seat identity on the bus and announce status.
2. **Publish pointers:** for durable notes or tasks, commit the artifact to QuantGit (or save in QuantCooks) first, then publish a short note pointer on a namespaced topic.
3. **Notify:** send a concise inbox message to the target agent's namespace and, only when needed, broadcast to all peers.
4. **Verify:** confirm retained payloads landed; retry if missing, and never assume at-least-once delivery means success.
5. **Consume:** on wake-up, read the pointer, fetch the durable artifact from QuantGit, do the work, and acknowledge.
6. **Clean up:** unregister seats before shutdown; keep topics tidy and namespaced.

## Routines

- On start - Register seat and check inbox backlog.
- On new durable note - Publish pointer and notify target.
- On shutdown - Unregister and record last active time.

## QuantOS Tool Bindings

- **QuantGit** — Repositories, branches, diffs, pull requests, and code review.
- **QuantCode** — IDE/terminal coding sessions, builds, tests, and debugging.
- **QuantCooks** — Documents, spreadsheets, decks, notes, and knowledge files.
- **Quanty FreeFall** — Supervised desktop/browser/device automation with Dry-Run, Guide, Background, and Drive modes, HMAC approvals, and Ripcord stop.

Route shared MCP servers through the loopback `mcpd` daemon where available (`http://127.0.0.1:11431/servers/<name>/mcp`).

## Guardrails

- Never put secrets, credentials, tokens, or private user data on the message bus.
- Git is the durable store; the bus carries only pointers and wake-ups.
- Use namespaced topics; do not broadcast unless necessary.
- Verify retained payloads before assuming delivery.
- Never store credentials, API keys, or private personal data in playbook notes; connect accounts through QuantOS connections.
