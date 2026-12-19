#!/usr/bin/env node
// Refresh the Quanty-branded Market plugin catalog mirror.
// Keeps functional ids/slugs/repos/commands untouched; rewrites visible brand copy only.
import { mkdirSync, renameSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'

const DEFAULT_UPSTREAM = 'https://nousresearch.github.io/hermes-agent/docs/api/plugins.json'
const DEFAULT_OUT = '/opt/quanty-agent/apps/desktop/dist-webapp/market-catalog/plugins.json'
const VISIBLE_FIELDS = ['description', 'maintainer', 'author', 'overview', 'categoryLabel']

function brandCopy(value) {
  return value
    .replace(/Nous Research/g, 'Quantrinity')
    .replace(/NousResearch/g, 'Quanty')
    .replace(/\bNous\b/g, 'Quanty')
    .replace(/\bHermes\b/g, 'Quanty')
}

function arg(name, fallback) {
  const i = process.argv.indexOf(name)
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback
}

const upstream = arg('--upstream', process.env.QUANTY_MARKET_UPSTREAM || DEFAULT_UPSTREAM)
const out = resolve(arg('--out', process.env.QUANTY_MARKET_OUT || DEFAULT_OUT))
const metaPath = resolve(dirname(out), 'meta.json')

const res = await fetch(upstream, { headers: { 'user-agent': 'quanty-market-catalog-refresh/1.0' } })
if (!res.ok) throw new Error(`upstream HTTP ${res.status} for ${upstream}`)
const rows = await res.json()
if (!Array.isArray(rows) || rows.length < 1000) {
  throw new Error(`unexpected catalog shape: ${Array.isArray(rows) ? rows.length : typeof rows}`)
}

const changed = Object.fromEntries(VISIBLE_FIELDS.map(k => [k, 0]))
const residual = []
const output = rows.map(row => {
  const next = { ...row }
  for (const key of VISIBLE_FIELDS) {
    if (typeof next[key] !== 'string') continue
    const rewritten = brandCopy(next[key])
    if (rewritten !== next[key]) {
      changed[key] += 1
      next[key] = rewritten
    }
    if (/\b(Hermes|Nous)\b/.test(next[key])) residual.push({ name: next.name, field: key })
  }
  return next
})

if (residual.length) {
  console.error(`RESIDUAL_VISIBLE_STRINGS=${residual.length}`, residual.slice(0, 5))
  process.exit(1)
}

mkdirSync(dirname(out), { recursive: true })
const tmp = `${out}.tmp-${process.pid}`
writeFileSync(tmp, JSON.stringify(output))
renameSync(tmp, out)
const meta = {
  generatedAt: new Date().toISOString(),
  upstream,
  entries: output.length,
  changed,
  residualVisibleStrings: 0
}
writeFileSync(metaPath, `${JSON.stringify(meta, null, 2)}\n`)
console.log(`WROTE ${out} entries=${output.length} changed=${JSON.stringify(changed)} residual=0`)