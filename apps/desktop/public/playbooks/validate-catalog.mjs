#!/usr/bin/env node
// Validate extensions/playbooks/playbooks-catalog.json and every referenced playbook.
// Run: node extensions/playbooks/validate-catalog.mjs
import { readFileSync, existsSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const catalogPath = join(here, "playbooks-catalog.json");
const errors = [];

const EXPECTED_IDS = [
  "ceo", "dev-team", "100x-marketing", "ai-media-studio", "competitor-watch",
  "daily-ai-news-report", "diagram-architect", "engineering", "inbox-follow-up",
  "jarvis", "jett-video-editor", "juno-csm", "atlas", "base-dev",
  "big4-consultant-for-bots", "coms", "game-dev", "clicky",
];
const ALLOWED_TOOLS = new Set(["QuantMail", "QuantGit", "QuantCode", "QuantCooks", "QuantZing", "Quanty FreeFall"]);
const BANNED = /openmausbot|mausbot|grok/i;

let catalog;
try {
  catalog = JSON.parse(readFileSync(catalogPath, "utf8"));
} catch (err) {
  console.error(`FAIL: cannot parse ${catalogPath}: ${err.message}`);
  process.exit(1);
}

if (catalog.version !== 1) errors.push(`version must be 1, got ${catalog.version}`);
if (!Array.isArray(catalog.playbooks)) errors.push("playbooks must be an array");
else {
  if (catalog.playbooks.length !== 18) errors.push(`expected 18 playbooks, got ${catalog.playbooks.length}`);
  const ids = new Set();
  for (const p of catalog.playbooks) {
    const id = p?.id;
    if (!id) { errors.push("entry missing id"); continue; }
    if (ids.has(id)) errors.push(`duplicate id ${id}`);
    ids.add(id);
    for (const field of ["name", "title", "description", "category", "icon", "file", "source_license"]) {
      if (typeof p[field] !== "string" || !p[field].trim()) errors.push(`${id}: missing ${field}`);
    }
    if (p.source_license !== "MIT") errors.push(`${id}: source_license must be MIT`);
    if (!Array.isArray(p.tools) || p.tools.length === 0) errors.push(`${id}: tools empty`);
    for (const t of p.tools || []) if (!ALLOWED_TOOLS.has(t)) errors.push(`${id}: unexpected tool ${t}`);
    if (!Array.isArray(p.roles) || p.roles.length === 0) errors.push(`${id}: roles empty`);
    if (p.file !== `playbooks/${id}/PLAYBOOK.md`) errors.push(`${id}: file should be playbooks/${id}/PLAYBOOK.md, got ${p.file}`);
    const target = resolve(here, p.file);
    if (!existsSync(target)) { errors.push(`${id}: missing file ${p.file}`); continue; }
    const body = readFileSync(target, "utf8");
    if (statSync(target).size < 1200) errors.push(`${id}: PLAYBOOK.md looks like a stub (${statSync(target).size} bytes)`);
    if (!/^## Workflow/m.test(body)) errors.push(`${id}: PLAYBOOK.md missing Workflow section`);
    if (!/^## Team Roles/m.test(body)) errors.push(`${id}: PLAYBOOK.md missing Team Roles section`);
    if (BANNED.test(body) || BANNED.test(JSON.stringify(p))) errors.push(`${id}: contains banned upstream branding`);
  }
  for (const want of EXPECTED_IDS) if (!ids.has(want)) errors.push(`missing expected playbook id ${want}`);
}

if (errors.length) {
  console.error(`FAIL: ${errors.length} error(s)`);
  for (const e of errors) console.error(` - ${e}`);
  process.exit(1);
}
console.log(`OK: ${catalog.playbooks.length} playbooks validated (${EXPECTED_IDS.length} expected ids, all files present, MIT, no banned branding)`);
