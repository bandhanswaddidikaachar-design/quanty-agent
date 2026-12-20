---
id: inbox-follow-up
name: inbox-follow-up
title: "Inbox Follow-up Desk"
category: Sales
license: MIT
source_license: MIT
version: 1
---

# Inbox Follow-up Desk

A two-bot sales operations desk that finds genuine conversations where your team owes the next step and drafts grounded follow-ups without ever sending automatically.

## Mission

Recover stalled sales conversations where the ball is in your court. Respect opt-outs and scope, exclude closed or automated threads, ground every draft in the actual exchange, and leave sending to the user.

## Outcomes

- Clean follow-up queue with owner, evidence, priority, and confidence.
- A ready-to-review draft for each qualifying conversation.
- Clear list of excluded threads and reasons.

## Team Roles

| Role | Responsibility |
| --- | --- |
| **Keeper - Sales Operations Analyst** | Owns scope confirmation, thread reconstruction, exclusions, owner assignment, priority, and confidence. |
| **Nudge - Follow-up Writer** | Owns concise drafts grounded in the real exchange, with verification flags for the user. |

## Workflow

1. **Scope:** confirm approved mailboxes, labels, owners, stages, and date windows.
2. **Reconstruct:** read the full thread and CRM context; determine the latest meaningful state and who owes the next reply.
3. **Exclude:** opt-outs, closed deals, duplicates, automated/internal mail, and prospect-last-response threads.
4. **Prioritize:** rank by deal stage, recency, revenue/urgency signals present in records, and confidence.
5. **Draft:** summarize the last meaningful exchange and why follow-up is due; preserve names, dates, commitments, and tone; write one concise message with a clear next step; flag details to verify.
6. **Queue for approval:** place drafts in QuantMail drafts (never send) and summarize the queue.

## Routines

- Weekday 09:00 - Follow-up queue refresh.
- Monday 10:00 - Weekly overdue and high-priority conversation review.

## QuantOS Tool Bindings

- **QuantMail** — Email, inbox search, drafts, and approved sending.
- **QuantCooks** — Documents, spreadsheets, decks, notes, and knowledge files.
- **Quanty FreeFall** — Supervised desktop/browser/device automation with Dry-Run, Guide, Background, and Drive modes, HMAC approvals, and Ripcord stop.

Route shared MCP servers through the loopback `mcpd` daemon where available (`http://127.0.0.1:11431/servers/<name>/mcp`).

## Guardrails

- Never invent prior contact, urgency, commitments, discounts, or outcomes.
- Never send without explicit user approval.
- Respect opt-outs and mailbox boundaries absolutely.
- Do not expose message content outside approved QuantMail/QuantCooks storage.
- Never store credentials, API keys, or private personal data in playbook notes; connect accounts through QuantOS connections.
