import type {
  AuditEntry,
  DecisionEvidence,
  DecisionItem,
  EcosystemApp,
  FreefallBudget,
  FreefallEvent,
  FreefallRun,
  FreefallStep,
  KnowledgeNotebook,
  KnowledgeNotebooksResult,
  ModelTier,
  PairedDevice,
  PairingCode,
  PlaybookDef,
  PlaybookRole,
  QuantcodeRepo,
  QuantcodeRun,
  RiskLevel
} from './types'

export const QUANTCODE_PLUGIN = 'quantcode-bridge'
export const ECOSYSTEM_PLUGIN = 'quantos-ecosystem'
export const PHONE_PLUGIN = 'quanty-phone-control'

export const QUANTCODE_API = `/api/plugins/${QUANTCODE_PLUGIN}`
export const ECOSYSTEM_API = `/api/plugins/${ECOSYSTEM_PLUGIN}`
export const PHONE_API = `/api/plugins/${PHONE_PLUGIN}`
export const PLAYBOOKS_URL = '/playbooks/playbooks-catalog.json'
export const KNOWLEDGE_SAME_ORIGIN_URL = `${ECOSYSTEM_API}/notebooks`
export const FREEFALL_API = `${ECOSYSTEM_API}/freefall`

export type ApiErrorKind = 'auth' | 'http' | 'network' | 'notFound' | 'parse' | 'timeout'

export class FlagshipApiError extends Error {
  kind: ApiErrorKind
  status?: number
  url: string
  body?: unknown

  constructor(message: string, opts: { kind: ApiErrorKind; status?: number; url: string; body?: unknown }) {
    super(message)
    this.name = 'FlagshipApiError'
    this.kind = opts.kind
    this.status = opts.status
    this.url = opts.url
    this.body = opts.body
  }
}

export interface FetchJsonOptions {
  method?: 'DELETE' | 'GET' | 'PATCH' | 'POST' | 'PUT'
  body?: unknown
  timeoutMs?: number
  credentials?: RequestCredentials
  headers?: Record<string, string>
}

const DEFAULT_TIMEOUT_MS = 15_000

function errorDetail(body: unknown, fallback: string): string {
  if (typeof body === 'string' && body.trim()) {
    return body.trim().slice(0, 400)
  }

  if (body && typeof body === 'object') {
    const record = body as Record<string, unknown>

    for (const key of ['detail', 'message', 'error', 'reason']) {
      const value = record[key]

      if (typeof value === 'string' && value.trim()) {
        return value.trim().slice(0, 400)
      }

      if (value && typeof value === 'object') {
        try {
          return JSON.stringify(value).slice(0, 400)
        } catch {
          // fall through to the fallback message
        }
      }
    }
  }

  return fallback
}

export function errorMessage(error: unknown): string {
  if (error instanceof FlagshipApiError) {
    return error.message
  }

  if (error instanceof Error) {
    return error.message
  }

  return String(error)
}

export function isErrorKind(error: unknown, kind: ApiErrorKind): boolean {
  return error instanceof FlagshipApiError && error.kind === kind
}

export async function fetchJson<T>(url: string, opts: FetchJsonOptions = {}): Promise<T> {
  const controller = new AbortController()
  const timeoutMs = opts.timeoutMs ?? DEFAULT_TIMEOUT_MS
  const timer = setTimeout(() => controller.abort(), timeoutMs)

  const headers: Record<string, string> = { Accept: 'application/json', ...(opts.headers ?? {}) }

  if (opts.body !== undefined && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json'
  }

  let response: Response

  try {
    response = await fetch(url, {
      method: opts.method ?? 'GET',
      headers,
      credentials: opts.credentials ?? 'same-origin',
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
      signal: controller.signal
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new FlagshipApiError(`Request timed out after ${Math.round(timeoutMs / 1000)}s`, {
        kind: 'timeout',
        url
      })
    }

    throw new FlagshipApiError('Network request failed. Check your connection and try again.', {
      kind: 'network',
      url
    })
  } finally {
    clearTimeout(timer)
  }

  const text = await response.text()
  let parsed: unknown = undefined

  if (text.trim()) {
    try {
      parsed = JSON.parse(text)
    } catch {
      if (!response.ok) {
        throw new FlagshipApiError(errorDetail(text, `Request failed (${response.status})`), {
          kind: response.status === 401 || response.status === 403 ? 'auth' : response.status === 404 ? 'notFound' : 'http',
          status: response.status,
          url,
          body: text
        })
      }

      throw new FlagshipApiError('Server returned a non-JSON response.', {
        kind: 'parse',
        status: response.status,
        url,
        body: text
      })
    }
  }

  if (!response.ok) {
    const kind: ApiErrorKind =
      response.status === 401 || response.status === 403 ? 'auth' : response.status === 404 ? 'notFound' : 'http'

    throw new FlagshipApiError(
      errorDetail(parsed, response.status === 401 ? 'Sign in required to use this integration.' : `Request failed (${response.status})`),
      { kind, status: response.status, url, body: parsed }
    )
  }

  return parsed as T
}

/* ------------------------------------------------------------------ */
/* Tolerant normalizers (API shapes may change between backend builds) */
/* ------------------------------------------------------------------ */

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : {}
}

function asString(value: unknown): string | undefined {
  if (typeof value === 'string') {
    const trimmed = value.trim()
    return trimmed ? trimmed : undefined
  }

  if (typeof value === 'number' && Number.isFinite(value)) {
    return String(value)
  }

  return undefined
}

function asNumber(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value
  }

  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : undefined
  }

  return undefined
}

function asBool(value: unknown): boolean | undefined {
  if (typeof value === 'boolean') {
    return value
  }

  if (typeof value === 'string') {
    const lowered = value.toLowerCase()

    if (['true', '1', 'yes', 'ok', 'online', 'linked', 'connected'].includes(lowered)) {
      return true
    }

    if (['false', '0', 'no', 'offline', 'unlinked', 'disconnected'].includes(lowered)) {
      return false
    }
  }

  return undefined
}

function pickArray(payload: unknown, keys: string[]): unknown[] {
  if (Array.isArray(payload)) {
    return payload
  }

  const record = asRecord(payload)

  for (const key of keys) {
    if (Array.isArray(record[key])) {
      return record[key] as unknown[]
    }
  }

  if (record.data !== undefined) {
    return pickArray(record.data, keys)
  }

  return []
}

function pickRecord(payload: unknown, keys: string[]): Record<string, unknown> {
  const record = asRecord(payload)

  for (const key of keys) {
    const value = record[key]

    if (value && typeof value === 'object' && !Array.isArray(value)) {
      return value as Record<string, unknown>
    }
  }

  return record
}

function stringList(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value
      .map(item => (typeof item === 'string' ? item : asString(asRecord(item).path) ?? asString(asRecord(item).name)))
      .filter((item): item is string => Boolean(item))
  }

  if (typeof value === 'string') {
    return value
      .split(/[\n,]/)
      .map(item => item.trim())
      .filter(Boolean)
  }

  return []
}

/* --------------------------- QuantCode --------------------------- */

export async function listQuantcodeRepos(): Promise<QuantcodeRepo[]> {
  const payload = await fetchJson<unknown>(`${QUANTCODE_API}/repos`)
  const rows = pickArray(payload, ['repos'])

  return rows
    .map((row): QuantcodeRepo | null => {
      const record = asRecord(row)
      const fullName = asString(record.full_name) ?? asString(record.fullName) ?? asString(record.name) ?? ''
      const name = asString(record.name) ?? fullName.split('/').filter(Boolean).at(-1) ?? fullName

      if (!fullName && !name) {
        return null
      }

      return {
        fullName: fullName || name,
        name,
        defaultBranch: asString(record.default_branch) ?? asString(record.defaultBranch),
        url: asString(record.url) ?? asString(record.html_url),
        private: asBool(record.private),
        raw: record
      } satisfies QuantcodeRepo
    })
    .filter((repo): repo is QuantcodeRepo => Boolean(repo))
}

export function normalizeQuantcodeRun(value: unknown): QuantcodeRun | null {
  const record = pickRecord(value, ['run'])
  const id = asString(record.id) ?? asString(record.run_id)

  if (!id) {
    return null
  }

  const logsValue = record.logs
  const logs = Array.isArray(logsValue)
    ? logsValue
        .map(line => (typeof line === 'string' ? line : JSON.stringify(line)))
        .join('\n')
    : typeof logsValue === 'string'
      ? logsValue
      : undefined

  const changedValue = record.changed_files ?? record.changedFiles
  const changedFiles = Array.isArray(changedValue)
    ? changedValue
        .map(item => (typeof item === 'string' ? item : asString(asRecord(item).path) ?? asString(asRecord(item).file)))
        .filter((item): item is string => Boolean(item))
    : stringList(changedValue)

  const decisionValue = record.decision
  const decisionRecord = asRecord(decisionValue)
  const decisionText =
    typeof decisionValue === 'string'
      ? decisionValue
      : asString(decisionRecord.summary) ?? asString(decisionRecord.status) ?? (Object.keys(decisionRecord).length ? JSON.stringify(decisionValue) : undefined)

  return {
    id,
    status: asString(record.status) ?? 'unknown',
    repo: asString(record.repo) ?? asString(record.repo_full_name) ?? '',
    task: asString(record.task) ?? asString(record.prompt) ?? '',
    branch: asString(record.branch),
    logs,
    changedFiles: changedFiles.length ? changedFiles : undefined,
    testSummary:
      asString(record.test_summary) ??
      asString(record.testSummary) ??
      (typeof record.tests === 'string' ? record.tests : undefined),
    diffUrl: asString(record.diff_url) ?? asString(record.diffUrl),
    decision: decisionText ?? decisionValue,
    createdAt: asString(record.created_at) ?? asString(record.createdAt),
    raw: record
  }
}

export async function listQuantcodeRuns(): Promise<QuantcodeRun[]> {
  const payload = await fetchJson<unknown>(`${QUANTCODE_API}/runs`)
  return pickArray(payload, ['runs'])
    .map(normalizeQuantcodeRun)
    .filter((run): run is QuantcodeRun => Boolean(run))
}

export async function createQuantcodeRun(repo: string, task: string): Promise<QuantcodeRun> {
  const payload = await fetchJson<unknown>(`${QUANTCODE_API}/runs`, {
    method: 'POST',
    body: { repo, task }
  })
  const run = normalizeQuantcodeRun(payload)

  if (!run) {
    throw new FlagshipApiError('The QuantCode service accepted the task but returned no run record.', {
      kind: 'parse',
      url: `${QUANTCODE_API}/runs`
    })
  }

  return run
}

export async function getQuantcodeRun(id: string): Promise<QuantcodeRun> {
  const payload = await fetchJson<unknown>(`${QUANTCODE_API}/runs/${encodeURIComponent(id)}`)
  const run = normalizeQuantcodeRun(payload)

  if (!run) {
    throw new FlagshipApiError('The QuantCode run could not be read.', {
      kind: 'parse',
      url: `${QUANTCODE_API}/runs/${encodeURIComponent(id)}`
    })
  }

  return run
}

export async function requestQuantcodePrReview(id: string): Promise<void> {
  await fetchJson<unknown>(`${QUANTCODE_API}/runs/${encodeURIComponent(id)}/pr-review`, { method: 'POST', body: {} })
}

/* --------------------------- Decisions --------------------------- */

const HIGH_RISK_RE =
  /\b(delete|destroy|drop|force[- ]?push|production|prod\b|deploy|secret|credential|token|rm -rf|wipe|migrate|migration|billing|payment|irreversible|overwrite)\b/i
const MEDIUM_RISK_RE = /\b(write|edit|modify|patch|push|merge|commit|install|upgrade|restart|restore|rename|move|policy|permission|shell|exec)\b/i

export function normalizeRisk(value: unknown, ...texts: Array<string | undefined>): RiskLevel {
  if (typeof value === 'string') {
    const lowered = value.toLowerCase().trim()

    if (['high', 'critical', 'severe', 'danger'].includes(lowered)) {
      return 'high'
    }

    if (['medium', 'med', 'moderate', 'warn', 'warning'].includes(lowered)) {
      return 'medium'
    }

    if (['low', 'safe', 'info', 'minimal'].includes(lowered)) {
      return 'low'
    }
  }

  if (value && typeof value === 'object') {
    const nested = normalizeRisk(asRecord(value).level, ...texts)

    if (nested !== 'low' || asString(asRecord(value).level)) {
      return nested
    }
  }

  const text = texts.filter(Boolean).join(' ')

  if (HIGH_RISK_RE.test(text)) {
    return 'high'
  }

  if (MEDIUM_RISK_RE.test(text)) {
    return 'medium'
  }

  return 'low'
}

function evidenceFromRecord(record: Record<string, unknown>): DecisionEvidence {
  const rawEvidence = record.evidence
  const evidenceRecord = asRecord(rawEvidence)
  const evidenceText =
    typeof rawEvidence === 'string'
      ? rawEvidence
      : [asString(evidenceRecord.text), asString(evidenceRecord.summary), asString(evidenceRecord.description)]
          .filter(Boolean)
          .join('\n') ||
        (Array.isArray(rawEvidence)
          ? rawEvidence
              .map(item => (typeof item === 'string' ? item : asString(asRecord(item).summary) ?? asString(asRecord(item).text)))
              .filter(Boolean)
              .join('\n')
          : undefined)

  const diff =
    asString(record.diff) ??
    asString(record.patch) ??
    asString(evidenceRecord.diff) ??
    asString(evidenceRecord.patch) ??
    (asString(record.diff_snippet) || undefined)

  const testSummary =
    asString(record.test_summary) ??
    asString(record.testSummary) ??
    asString(evidenceRecord.test_summary) ??
    asString(evidenceRecord.testSummary) ??
    (asString(record.test_result) || undefined)

  const links = new Set<string>()

  const addLink = (value: unknown) => {
    const url = asString(value)

    if (url && /^https?:\/\//i.test(url)) {
      links.add(url)
    }
  }

  addLink(record.pr_url)
  addLink(record.prUrl)
  addLink(record.diff_url)
  addLink(record.diffUrl)
  addLink(record.url)
  addLink(evidenceRecord.pr_url)
  addLink(evidenceRecord.diff_url)
  addLink(evidenceRecord.url)

  for (const listValue of [record.links, evidenceRecord.links, record.artifacts, evidenceRecord.artifacts]) {
    if (Array.isArray(listValue)) {
      for (const item of listValue) {
        addLink(typeof item === 'string' ? item : asRecord(item).url)
      }
    }
  }

  return {
    text: evidenceText || undefined,
    diff: diff || undefined,
    testSummary: testSummary || undefined,
    links: [...links],
    raw: rawEvidence ?? record
  }
}

export function normalizeApproval(
  value: unknown,
  plugin: 'quantcode-bridge' | 'quantos-ecosystem'
): DecisionItem | null {
  const record = asRecord(value)
  const id = asString(record.id) ?? asString(record.approval_id) ?? asString(record.approvalId)

  if (!id) {
    return null
  }

  const title = asString(record.title) ?? asString(record.action) ?? asString(record.summary) ?? 'Approval request'
  const summary = asString(record.summary) ?? asString(record.description) ?? asString(record.detail) ?? ''
  const rawRisk = record.risk ?? record.risk_level ?? record.riskLevel

  return {
    source: plugin,
    plugin,
    id,
    title,
    summary,
    risk: normalizeRisk(rawRisk, title, summary, asString(record.kind), asString(record.action)),
    kind: asString(record.kind) ?? asString(record.type) ?? 'approval',
    status: asString(record.status) ?? 'pending',
    evidence: evidenceFromRecord(record),
    createdAt: asString(record.created_at) ?? asString(record.createdAt),
    runId: asString(record.run_id) ?? asString(record.runId),
    prUrl: asString(record.pr_url) ?? asString(record.prUrl),
    raw: record
  }
}

export interface ApprovalSourceResult {
  plugin: 'quantcode-bridge' | 'quantos-ecosystem'
  items: DecisionItem[]
  error?: FlagshipApiError | Error
}

export async function listApprovalsFor(plugin: 'quantcode-bridge' | 'quantos-ecosystem'): Promise<DecisionItem[]> {
  const payload = await fetchJson<unknown>(`/api/plugins/${plugin}/approvals`)
  return pickArray(payload, ['approvals'])
    .map(item => normalizeApproval(item, plugin))
    .filter((item): item is DecisionItem => Boolean(item))
}

export async function listAllApprovals(): Promise<ApprovalSourceResult[]> {
  const plugins: Array<'quantcode-bridge' | 'quantos-ecosystem'> = ['quantcode-bridge', 'quantos-ecosystem']
  const settled = await Promise.allSettled(plugins.map(plugin => listApprovalsFor(plugin)))

  return settled.map((result, index) => {
    const plugin = plugins[index]

    if (result.status === 'fulfilled') {
      return { plugin, items: result.value }
    }

    const reason = result.reason

    return {
      plugin,
      items: [],
      error: reason instanceof Error ? reason : new Error(String(reason))
    }
  })
}

export type DecisionAction = 'approve' | 'reject' | 'steer'

export interface DecisionActionPayload {
  comment?: string
  instruction?: string
}

export async function sendDecisionAction(
  item: Pick<DecisionItem, 'id' | 'plugin'>,
  action: DecisionAction,
  payload: DecisionActionPayload = {}
): Promise<void> {
  const url = `/api/plugins/${item.plugin}/approvals/${encodeURIComponent(item.id)}/${action}`
  const body =
    action === 'steer'
      ? { instruction: payload.instruction ?? payload.comment ?? '' }
      : action === 'reject'
        ? { reason: payload.comment ?? '' }
        : { comment: payload.comment ?? '' }
  await fetchJson<unknown>(url, { method: 'POST', credentials: 'include', body })
}

/* --------------------- Connections & Devices --------------------- */

export function normalizeEcosystemApps(payload: unknown): EcosystemApp[] {
  const rows = pickArray(payload, ['apps'])

  return rows
    .map((row): EcosystemApp | null => {
      const record = asRecord(row)
      const id = asString(record.id) ?? asString(record.slug) ?? asString(record.name) ?? ''
      const name = asString(record.name) ?? asString(record.title) ?? id

      if (!id && !name) {
        return null
      }

      const healthObj = asRecord(record.health)
      const healthRaw =
        asString(record.health) ??
        asString(healthObj.status) ??
        (typeof healthObj.up === 'boolean' ? (healthObj.up ? 'up' : 'down') : undefined) ??
        asString(record.status)
      const normalizedHealth = healthRaw?.toLowerCase()

      let health: EcosystemApp['health'] = 'unknown'

      if (normalizedHealth) {
        if (['ok', 'healthy', 'up', 'online', 'operational', 'live'].includes(normalizedHealth)) {
          health = 'online'
        } else if (['degraded', 'warn', 'warning', 'partial', 'slow'].includes(normalizedHealth)) {
          health = 'degraded'
        } else if (['down', 'offline', 'error', 'unhealthy', 'failed'].includes(normalizedHealth)) {
          health = 'offline'
        }
      }

      const rawSso = record.sso
      const ssoRecord = asRecord(rawSso)
      let sso: EcosystemApp['sso']

      if (typeof rawSso === 'boolean') {
        sso = { linked: rawSso, status: rawSso ? 'linked' : 'not linked' }
      } else if (typeof rawSso === 'string') {
        sso = { linked: asBool(rawSso), status: rawSso, scopes: rawSso.split(/[\s,]+/).filter(Boolean) }
      } else if (rawSso && typeof rawSso === 'object') {
        sso = {
          linked: asBool(ssoRecord.linked) ?? asBool(ssoRecord.connected) ?? asBool(ssoRecord.authorized),
          status: asString(ssoRecord.status) ?? asString(ssoRecord.state),
          scopes: stringList(ssoRecord.scopes ?? ssoRecord.granted_scopes),
          loginUrl: asString(ssoRecord.login_url) ?? asString(ssoRecord.url)
        }
      }

      return {
        id: id || name,
        name,
        tagline: asString(record.tagline) ?? asString(record.description) ?? '',
        url: asString(record.url) ?? asString(healthObj.url) ?? asString(record.base_url),
        health,
        healthRaw,
        latencyMs: asNumber(record.latency_ms) ?? asNumber(healthObj.latency_ms) ?? asNumber(record.latencyMs),
        sso,
        raw: record
      } satisfies EcosystemApp
    })
    .filter((app): app is EcosystemApp => Boolean(app))
}

export async function listEcosystemConnectionApps(): Promise<EcosystemApp[]> {
  const payload = await fetchJson<unknown>(`${ECOSYSTEM_API}/connections`)
  return normalizeEcosystemApps(payload)
}

export function normalizeDevices(payload: unknown): PairedDevice[] {
  const rows = pickArray(payload, ['devices'])

  return rows
    .map((row): PairedDevice | null => {
      const record = asRecord(row)
      const id = asString(record.id) ?? asString(record.device_id) ?? asString(record.serial)

      if (!id) {
        return null
      }

      const status = asString(record.status) ?? asString(record.state)
      const online = asBool(record.online) ?? (status ? ['online', 'connected', 'ready', 'active'].includes(status.toLowerCase()) : undefined)
      const policy = asRecord(record.policy)
      const allowedPackages = stringList(
        record.allowed_packages ?? record.allowedPackages ?? policy.allowed_packages ?? policy.allowedPackages
      )

      return {
        id,
        name: asString(record.name) ?? asString(record.label) ?? asString(record.model) ?? id,
        platform: asString(record.platform) ?? asString(record.os) ?? 'unknown',
        status,
        online,
        lastSeen: asString(record.last_seen) ?? asString(record.lastSeen),
        accessibility: asString(record.accessibility) ?? asString(record.accessibility_status) ?? asString(record.a11y),
        inkOverlay: asString(record.ink_overlay) ?? asString(record.inkOverlay) ?? asString(record.ink),
        allowedPackages,
        raw: record
      } satisfies PairedDevice
    })
    .filter((device): device is PairedDevice => Boolean(device))
}

export async function listPairedDevices(): Promise<PairedDevice[]> {
  const payload = await fetchJson<unknown>(`${PHONE_API}/devices`)
  return normalizeDevices(payload)
}

export function normalizePairingCode(payload: unknown): PairingCode {
  const record = pickRecord(payload, ['pairing', 'pairing_code'])
  const code = asString(record.code) ?? ''

  if (!code) {
    throw new FlagshipApiError('Pairing endpoint returned no code.', { kind: 'parse', url: `${PHONE_API}/pairing-code` })
  }

  return {
    code,
    uri: asString(record.uri) ?? `quanty://pair?code=${encodeURIComponent(code)}`,
    expiresIn: asNumber(record.expires_in) ?? asNumber(record.expiresIn)
  }
}

export async function createPairingCode(): Promise<PairingCode> {
  const payload = await fetchJson<unknown>(`${PHONE_API}/pairing-code`, { method: 'POST', body: {} })
  return normalizePairingCode(payload)
}

export async function updateDevicePolicy(deviceId: string, allowedPackages: string[]): Promise<void> {
  await fetchJson<unknown>(`${PHONE_API}/devices/${encodeURIComponent(deviceId)}/policy`, {
    method: 'PUT',
    body: { allowed_packages: allowedPackages }
  })
}

export function normalizeAuditEntries(payload: unknown): AuditEntry[] {
  const rows = pickArray(payload, ['entries', 'audit', 'items'])

  return rows
    .map((row, index): AuditEntry => {
      const record = asRecord(row)
      const action = asString(record.action) ?? asString(record.event) ?? asString(record.type) ?? 'event'
      const id =
        asString(record.id) ?? `${asString(record.timestamp) ?? asString(record.created_at) ?? 'entry'}:${index}:${action}`

      return {
        id,
        timestamp: asString(record.timestamp) ?? asString(record.created_at) ?? asString(record.time),
        deviceId: asString(record.device_id) ?? asString(record.deviceId),
        device: asString(record.device) ?? asString(record.device_name),
        action,
        detail: asString(record.detail) ?? asString(record.message) ?? asString(record.summary),
        raw: record
      } satisfies AuditEntry
    })
}

export async function listDeviceAudit(): Promise<AuditEntry[]> {
  const payload = await fetchJson<unknown>(`${PHONE_API}/audit`)
  return normalizeAuditEntries(payload)
}

/* --------------------------- Playbooks --------------------------- */

function normalizeTier(value: unknown): ModelTier | undefined {
  if (typeof value !== 'string') {
    return undefined
  }

  const lowered = value.toLowerCase()

  if (lowered.includes('core')) {
    return 'Core'
  }

  if (lowered.includes('mantle')) {
    return 'Mantle'
  }

  if (lowered.includes('crust')) {
    return 'Crust'
  }

  return undefined
}

export function normalizePlaybookRoles(value: unknown): PlaybookRole[] {
  const rows = Array.isArray(value) ? value : value === undefined || value === null ? [] : [value]
  const roles: PlaybookRole[] = []

  for (const row of rows) {
    if (typeof row === 'string') {
      const name = row.trim()

      if (name) {
        roles.push({ name, role: 'Playbook specialist' })
      }

      continue
    }

    const record = asRecord(row)
    const name = asString(record.name) ?? asString(record.title) ?? asString(record.role)

    if (!name) {
      continue
    }

    roles.push({
      name,
      role: asString(record.role) ?? asString(record.description) ?? asString(record.title) ?? 'Playbook specialist',
      tier: normalizeTier(record.tier ?? record.model_tier),
      description: asString(record.description)
    })
  }

  return roles
}

export function normalizePlaybooks(payload: unknown): PlaybookDef[] {
  const rows = pickArray(payload, ['playbooks'])
  const out: PlaybookDef[] = []

  for (const row of rows) {
    const record = asRecord(row)
    const id = asString(record.id) ?? asString(record.slug) ?? asString(record.name)

    if (!id) {
      continue
    }

    const name = asString(record.name) ?? asString(record.title) ?? id
    const title = asString(record.title) ?? name

    out.push({
      id,
      name,
      title,
      description: asString(record.description) ?? asString(record.summary) ?? '',
      category: asString(record.category),
      icon: asString(record.icon),
      tools: stringList(record.tools),
      roles: normalizePlaybookRoles(record.roles),
      file: asString(record.file),
      raw: record
    })
  }

  return out
}

export async function listPlaybooks(): Promise<PlaybookDef[]> {
  const payload = await fetchJson<unknown>(PLAYBOOKS_URL)
  return normalizePlaybooks(payload)
}

/* --------------------------- Notebooks --------------------------- */

export function normalizeNotebooks(payload: unknown): KnowledgeNotebook[] {
  const rows = pickArray(payload, ['notebooks', 'items'])

  return rows
    .map((row): KnowledgeNotebook | null => {
      const record = asRecord(row)
      const id = asString(record.id) ?? asString(record.notebook_id) ?? asString(record.slug) ?? asString(record.title)

      if (!id) {
        return null
      }

      return {
        id,
        title: asString(record.title) ?? asString(record.name) ?? id,
        description: asString(record.description) ?? asString(record.summary),
        updatedAt: asString(record.updated_at) ?? asString(record.updatedAt),
        createdAt: asString(record.created_at) ?? asString(record.createdAt),
        pageCount: asNumber(record.page_count) ?? asNumber(record.pageCount) ?? asNumber(record.pages),
        raw: record
      } satisfies KnowledgeNotebook
    })
    .filter((item): item is KnowledgeNotebook => Boolean(item))
}

export async function listKnowledgeNotebooks(): Promise<KnowledgeNotebooksResult> {
  const payload = await fetchJson<unknown>(KNOWLEDGE_SAME_ORIGIN_URL, { credentials: 'include' })
  return { notebooks: normalizeNotebooks(payload), base: 'same-origin' }
}

export async function createKnowledgeNotebook(title: string): Promise<KnowledgeNotebook | null> {
  const payload = await fetchJson<unknown>(KNOWLEDGE_SAME_ORIGIN_URL, {
    method: 'POST',
    credentials: 'include',
    body: { title }
  })
  const record = pickRecord(payload, ['notebook'])
  const id = asString(record.id) ?? asString(record.notebook_id) ?? asString(record.slug)

  if (!id) {
    return null
  }

  return {
    id,
    title: asString(record.title) ?? asString(record.name) ?? title,
    description: asString(record.description),
    updatedAt: asString(record.updated_at) ?? asString(record.updatedAt),
    createdAt: asString(record.created_at) ?? asString(record.createdAt),
    pageCount: asNumber(record.page_count) ?? asNumber(record.pageCount),
    raw: record
  }
}

function notebookUrl(id: string, suffix = ''): string {
  return `${KNOWLEDGE_SAME_ORIGIN_URL}/${encodeURIComponent(id)}${suffix}`
}

export async function getKnowledgeNotebook(id: string): Promise<KnowledgeNotebook | null> {
  const payload = await fetchJson<unknown>(notebookUrl(id), { credentials: 'include' })
  const notebooks = normalizeNotebooks([pickRecord(payload, ['notebook'])])
  return notebooks[0] ?? null
}

export async function listKnowledgeNotebookDocuments(id: string): Promise<Record<string, unknown>[]> {
  const payload = await fetchJson<unknown>(notebookUrl(id, '/documents'), { credentials: 'include' })
  return pickArray(payload, ['documents', 'items']).map(asRecord)
}

export async function queryKnowledgeNotebook(id: string, query: string): Promise<unknown> {
  return fetchJson<unknown>(notebookUrl(id, '/query'), {
    method: 'POST',
    credentials: 'include',
    body: { query }
  })
}

/* --------------------------- FreeFall --------------------------- */

export function normalizeFreefallBudget(runRecord: Record<string, unknown>): FreefallBudget | null {
  const raw = runRecord.budget

  if (raw === undefined || raw === null) {
    return null
  }

  if (typeof raw === 'number') {
    return { used: undefined, limit: raw, raw }
  }

  if (typeof raw === 'string') {
    const parsed = Number(raw)
    return Number.isFinite(parsed) ? { limit: parsed, raw } : { label: raw, raw }
  }

  if (typeof raw !== 'object') {
    return null
  }

  const record = raw as Record<string, unknown>
  const used =
    asNumber(record.used) ??
    asNumber(record.spent) ??
    asNumber(record.tokens_used) ??
    asNumber(record.tokensUsed) ??
    asNumber(record.current)
  const limit =
    asNumber(record.limit) ??
    asNumber(record.max) ??
    asNumber(record.total) ??
    asNumber(record.tokens_limit) ??
    asNumber(record.tokensLimit) ??
    asNumber(record.cap)
  const unit = asString(record.unit) ?? asString(record.currency)
  const label = asString(record.label)

  if (used === undefined && limit === undefined && !label) {
    return { raw }
  }

  return { used, limit, unit, label, raw }
}

export function normalizeFreefallSteps(runRecord: Record<string, unknown>): FreefallStep[] {
  const raw = runRecord.steps
  const rows = Array.isArray(raw)
    ? raw
    : Array.isArray(asRecord(runRecord.timeline).steps)
      ? (asRecord(runRecord.timeline).steps as unknown[])
      : []

  return rows
    .map((row, index) => {
      if (typeof row === 'string') {
        return { id: `step-${index}`, label: row, status: 'recorded', raw: row } satisfies FreefallStep
      }

      const record = asRecord(row)
      const label =
        asString(record.label) ??
        asString(record.title) ??
        asString(record.description) ??
        asString(record.action) ??
        asString(record.name) ??
        asString(record.type) ??
        `Step ${index + 1}`

      return {
        id: asString(record.id) ?? `step-${index}`,
        label,
        status: asString(record.status) ?? asString(record.state) ?? 'recorded',
        detail: asString(record.detail) ?? asString(record.message) ?? asString(record.output),
        timestamp: asString(record.timestamp) ?? asString(record.ts) ?? asString(record.created_at),
        raw: row
      } satisfies FreefallStep
    })
    .filter(step => Boolean(step.label))
}

export function normalizeFreefallRun(value: unknown): FreefallRun | null {
  const record = pickRecord(value, ['run'])
  const id = asString(record.id) ?? asString(record.run_id)

  if (!id) {
    return null
  }

  return {
    id,
    goal: asString(record.goal) ?? asString(record.objective) ?? asString(record.task) ?? '',
    mode: asString(record.mode) ?? 'guide',
    status: asString(record.status) ?? asString(record.state) ?? 'unknown',
    steps: normalizeFreefallSteps(record),
    budget: normalizeFreefallBudget(record),
    createdAt: asString(record.created_at) ?? asString(record.createdAt),
    updatedAt: asString(record.updated_at) ?? asString(record.updatedAt),
    error: asString(record.error),
    raw: record
  }
}

export async function listFreefallRuns(): Promise<FreefallRun[]> {
  const payload = await fetchJson<unknown>(`${FREEFALL_API}/runs`, { credentials: 'include' })
  return pickArray(payload, ['runs'])
    .map(normalizeFreefallRun)
    .filter((run): run is FreefallRun => Boolean(run))
}

export async function createFreefallRun(input: {
  goal: string
  mode: string
  permissionTier?: string
  budget?: number
}): Promise<FreefallRun> {
  const body: Record<string, unknown> = { goal: input.goal, mode: input.mode }

  if (input.permissionTier) {
    body.permissionTier = input.permissionTier
  }

  if (input.budget !== undefined && Number.isFinite(input.budget)) {
    body.budget = input.budget
  }

  const payload = await fetchJson<unknown>(`${FREEFALL_API}/runs`, {
    method: 'POST',
    credentials: 'include',
    body
  })
  const run = normalizeFreefallRun(payload)

  if (!run) {
    throw new FlagshipApiError('Free Fall accepted the request but returned no run record.', {
      kind: 'parse',
      url: `${FREEFALL_API}/runs`
    })
  }

  return run
}

export async function getFreefallRun(id: string): Promise<FreefallRun> {
  const payload = await fetchJson<unknown>(`${FREEFALL_API}/runs/${encodeURIComponent(id)}`, { credentials: 'include' })
  const run = normalizeFreefallRun(payload)

  if (!run) {
    throw new FlagshipApiError('The Free Fall run could not be read.', {
      kind: 'parse',
      url: `${FREEFALL_API}/runs/${encodeURIComponent(id)}`
    })
  }

  return run
}

export function freefallEventsUrl(id: string): string {
  return `${FREEFALL_API}/runs/${encodeURIComponent(id)}/events`
}

export function normalizeFreefallEvent(data: string): FreefallEvent | null {
  if (!data.trim()) {
    return null
  }

  let parsed: unknown

  try {
    parsed = JSON.parse(data)
  } catch {
    return { type: 'message', label: data.trim().slice(0, 500) }
  }

  if (typeof parsed === 'string') {
    return { type: 'message', label: parsed }
  }

  const record = asRecord(parsed)
  const label =
    asString(record.label) ??
    asString(record.message) ??
    asString(record.title) ??
    asString(record.type) ??
    asString(record.event) ??
    'event'

  return {
    type: asString(record.type) ?? asString(record.event) ?? 'message',
    label,
    detail: asString(record.detail) ?? asString(record.data) ?? asString(record.output),
    timestamp: asString(record.timestamp) ?? asString(record.ts) ?? asString(record.created_at)
  }
}

export async function freefallControl(id: string, action: 'pause' | 'resume' | 'ripcord' | 'steer', body?: unknown): Promise<unknown> {
  return fetchJson<unknown>(`${FREEFALL_API}/runs/${encodeURIComponent(id)}/${action}`, {
    method: 'POST',
    credentials: 'include',
    body: body ?? {}
  })
}
