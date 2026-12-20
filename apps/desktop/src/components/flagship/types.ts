export type RiskLevel = 'high' | 'low' | 'medium'

export type ModelTier = 'Core' | 'Crust' | 'Mantle'

export interface RosterContact {
  id: string
  name: string
  role: string
  tier: ModelTier
  /** Seed prompt sent to the assistant when the contact opens a chat. */
  prompt: string
  accent: string
  glyph: string
  playbookId?: string
  playbookName?: string
  hired?: boolean
  tools?: string[]
}

export interface DecisionEvidence {
  text?: string
  diff?: string
  testSummary?: string
  links: string[]
  raw?: unknown
}

export interface DecisionItem {
  source: 'quantcode-bridge' | 'quantos-ecosystem'
  plugin: 'quantcode-bridge' | 'quantos-ecosystem'
  id: string
  title: string
  summary: string
  risk: RiskLevel
  kind: string
  status: string
  evidence: DecisionEvidence
  createdAt?: string
  runId?: string
  prUrl?: string
  raw: Record<string, unknown>
}

export interface QuantcodeRepo {
  fullName: string
  name: string
  defaultBranch?: string
  url?: string
  private?: boolean
  raw: Record<string, unknown>
}

export interface QuantcodeRun {
  id: string
  status: string
  repo: string
  task: string
  branch?: string
  logs?: string
  changedFiles?: string[]
  testSummary?: string
  diffUrl?: string
  decision?: unknown
  createdAt?: string
  raw: Record<string, unknown>
}

export interface EcosystemApp {
  id: string
  name: string
  tagline: string
  url?: string
  health?: 'degraded' | 'offline' | 'online' | 'unknown'
  healthRaw?: string
  latencyMs?: number
  sso?: {
    linked?: boolean
    status?: string
    scopes?: string[]
    loginUrl?: string
  }
  raw?: Record<string, unknown>
}

export interface PairedDevice {
  id: string
  name: string
  platform: string
  status?: string
  online?: boolean
  lastSeen?: string
  accessibility?: string
  inkOverlay?: string
  allowedPackages: string[]
  raw: Record<string, unknown>
}

export interface AuditEntry {
  id: string
  timestamp?: string
  deviceId?: string
  device?: string
  action: string
  detail?: string
  raw: Record<string, unknown>
}

export interface PairingCode {
  code: string
  uri: string
  expiresIn?: number
}

export interface PlaybookRole {
  name: string
  role: string
  tier?: ModelTier
  description?: string
}

export interface PlaybookDef {
  id: string
  name: string
  title: string
  description: string
  category?: string
  icon?: string
  tools: string[]
  roles: PlaybookRole[]
  file?: string
  raw: Record<string, unknown>
}

export interface KnowledgeNotebook {
  id: string
  title: string
  description?: string
  updatedAt?: string
  createdAt?: string
  pageCount?: number
  raw: Record<string, unknown>
}

export interface KnowledgeNotebooksResult {
  notebooks: KnowledgeNotebook[]
  base: 'ai' | 'same-origin'
}

export type FreefallMode = 'background' | 'drive' | 'dry_run' | 'guide'

export interface FreefallStep {
  id: string
  label: string
  status: string
  detail?: string
  timestamp?: string
  raw?: unknown
}

export interface FreefallBudget {
  used?: number
  limit?: number
  unit?: string
  label?: string
  raw: unknown
}

export interface FreefallRun {
  id: string
  goal: string
  mode: string
  status: string
  steps: FreefallStep[]
  budget: FreefallBudget | null
  createdAt?: string
  updatedAt?: string
  error?: string
  raw: Record<string, unknown>
}

export interface FreefallEvent {
  type: string
  label: string
  detail?: string
  timestamp?: string
}
