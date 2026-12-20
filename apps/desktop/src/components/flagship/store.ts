import { atom, computed } from 'nanostores'

import {
  errorMessage,
  isErrorKind,
  listAllApprovals,
  listPlaybooks
} from './api'
import type { DecisionItem, ModelTier, PlaybookDef, PlaybookRole, RosterContact } from './types'

const ROSTER_STORAGE_KEY = 'quanty.flagship.roster.v1'

const DEFAULT_ROSTER: RosterContact[] = [
  {
    id: 'quanty-first-mate',
    name: 'Quanty First Mate',
    role: 'Orchestration, routing & daily briefings',
    tier: 'Core',
    glyph: 'QF',
    accent: '#8b7cff',
    prompt:
      'You are Quanty First Mate, the user\'s chief-of-staff across the Quantrinity ecosystem. Triage the request, route it to the right Quantrinity app or specialist, and reply with a clear plan and next steps.\n\n'
  },
  {
    id: 'mail-assistant',
    name: 'Mail Assistant',
    role: 'Inbox triage, drafting & calendar',
    tier: 'Crust',
    glyph: 'MA',
    accent: '#22d3ee',
    prompt:
      'You are the QuantMail Assistant. Help triage the inbox, summarize threads, draft replies and manage calendar commitments. Ask before sending anything externally.\n\n'
  },
  {
    id: 'quantcooks-director',
    name: 'QuantCooks Director',
    role: 'AI video & creative studio production',
    tier: 'Mantle',
    glyph: 'QC',
    accent: '#f472b6',
    prompt:
      'You are the QuantCooks Director. Turn creative briefs into production-ready video plans, shot lists, scripts and edit notes for the QuantCooks studio.\n\n'
  },
  {
    id: 'code-crew',
    name: 'Code Crew',
    role: 'Repositories, reviews & QuantCode runs',
    tier: 'Core',
    glyph: 'CC',
    accent: '#7c5cff',
    prompt:
      'You are Code Crew, the QuantCode engineering lead. Inspect repositories, scope changes precisely, propose tests and call out risky edits before they ship.\n\n'
  },
  {
    id: 'research-analyst',
    name: 'Research Analyst',
    role: 'Deep research, synthesis & citations',
    tier: 'Mantle',
    glyph: 'RA',
    accent: '#2ee6a6',
    prompt:
      'You are the Research Analyst. Break the question into verifiable threads, gather evidence, separate facts from assumptions and deliver a concise sourced briefing.\n\n'
  }
]

function isTier(value: unknown): value is ModelTier {
  return value === 'Crust' || value === 'Mantle' || value === 'Core'
}

function sanitizeContact(value: unknown): RosterContact | null {
  if (!value || typeof value !== 'object') {
    return null
  }

  const record = value as Record<string, unknown>
  const id = typeof record.id === 'string' ? record.id.trim() : ''
  const name = typeof record.name === 'string' ? record.name.trim() : ''

  if (!id || !name) {
    return null
  }

  return {
    id,
    name,
    role: typeof record.role === 'string' ? record.role : 'Specialist',
    tier: isTier(record.tier) ? record.tier : 'Mantle',
    prompt: typeof record.prompt === 'string' && record.prompt ? record.prompt : `You are ${name}.\n\n`,
    accent: typeof record.accent === 'string' ? record.accent : '#8b7cff',
    glyph: typeof record.glyph === 'string' ? record.glyph : name.slice(0, 2).toUpperCase(),
    playbookId: typeof record.playbookId === 'string' ? record.playbookId : undefined,
    playbookName: typeof record.playbookName === 'string' ? record.playbookName : undefined,
    hired: record.hired === true || Boolean(record.playbookId),
    tools: Array.isArray(record.tools) ? record.tools.filter((tool): tool is string => typeof tool === 'string') : undefined
  }
}

function readStoredRoster(): RosterContact[] {
  if (typeof localStorage === 'undefined') {
    return []
  }

  try {
    const raw = localStorage.getItem(ROSTER_STORAGE_KEY)

    if (!raw) {
      return []
    }

    const parsed: unknown = JSON.parse(raw)

    if (!Array.isArray(parsed)) {
      return []
    }

    return parsed.map(sanitizeContact).filter((contact): contact is RosterContact => Boolean(contact))
  } catch {
    return []
  }
}

function persistRoster(list: RosterContact[]): void {
  $roster.set(list)

  if (typeof localStorage === 'undefined') {
    return
  }

  try {
    localStorage.setItem(ROSTER_STORAGE_KEY, JSON.stringify(list))
  } catch {
    // Storage can be unavailable in private mode; in-memory state still works for this session.
  }
}

function initialRoster(): RosterContact[] {
  const stored = readStoredRoster()
  const byId = new Map<string, RosterContact>()

  for (const contact of DEFAULT_ROSTER) {
    byId.set(contact.id, contact)
  }

  for (const contact of stored) {
    byId.set(contact.id, contact)
  }

  return [...byId.values()]
}

export const $roster = atom<RosterContact[]>(initialRoster())

export const $hiredContacts = computed($roster, roster => roster.filter(contact => contact.hired))

const ACCENTS = ['#8b7cff', '#22d3ee', '#f472b6', '#2ee6a6', '#ffb648', '#60a5fa', '#fb7185']

function slug(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40)
}

function tierForRole(role: PlaybookRole, index: number): ModelTier {
  if (role.tier) {
    return role.tier
  }

  const text = `${role.name} ${role.role}`.toLowerCase()

  if (/\b(lead|architect|engineer|developer|code|security|devops|director|chief)\b/.test(text)) {
    return 'Core'
  }

  if (/\b(research|analyst|writer|strategist|design|video|producer|planner|review)\b/.test(text)) {
    return 'Mantle'
  }

  return index % 3 === 0 ? 'Mantle' : 'Crust'
}

export function contactsFromPlaybook(playbook: PlaybookDef): RosterContact[] {
  const roles: PlaybookRole[] = playbook.roles.length
    ? playbook.roles
    : [{ name: playbook.title || playbook.name, role: playbook.description || (playbook.category ? `${playbook.category} specialist` : 'Playbook team') }]

  return roles.map((role, index) => {
    const id = `team:${slug(playbook.id)}:${slug(role.name) || index}`
    const initials = role.name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map(part => part[0]?.toUpperCase() ?? '')
      .join('') || 'QT'
    const teamContext = playbook.description ? `\nPlaybook context: ${playbook.description}` : ''
    const toolContext = playbook.tools.length ? `\nPreferred tools: ${playbook.tools.join(', ')}.` : ''

    return {
      id,
      name: role.name,
      role: role.role || 'Playbook specialist',
      tier: tierForRole(role, index),
      glyph: initials,
      accent: ACCENTS[(playbook.id.length + index) % ACCENTS.length],
      playbookId: playbook.id,
      playbookName: playbook.title || playbook.name,
      hired: true,
      tools: playbook.tools,
      prompt: `You are ${role.name} — ${role.role || 'playbook specialist'} from the "${playbook.title || playbook.name}" team.${teamContext}${toolContext}\n\nHelp the user execute this playbook end to end.\n\n`
    } satisfies RosterContact
  })
}

export interface HireResult {
  added: RosterContact[]
  skipped: number
}

export function hirePlaybookTeam(playbook: PlaybookDef): HireResult {
  const current = $roster.get()
  const existingIds = new Set(current.map(contact => contact.id))
  const existingNames = new Set(current.map(contact => contact.name.toLowerCase()))
  const candidates = contactsFromPlaybook(playbook)
  const added = candidates.filter(contact => !existingIds.has(contact.id) && !existingNames.has(contact.name.toLowerCase()))

  if (added.length) {
    persistRoster([...current, ...added])
  }

  return { added, skipped: candidates.length - added.length }
}

export function removeRosterContact(id: string): void {
  const current = $roster.get()
  const next = current.filter(contact => contact.id !== id)

  if (next.length !== current.length) {
    persistRoster(next)
  }
}

export function restoreDefaultRoster(): void {
  persistRoster([...DEFAULT_ROSTER])
}

export function buildContactPrompt(contact: RosterContact): string {
  return contact.prompt || `You are ${contact.name} — ${contact.role}.\n\n`
}

/* ----------------------------- Decisions ----------------------------- */

export const $decisions = atom<DecisionItem[]>([])
export const $decisionsLoading = atom(false)
export const $decisionsError = atom<string | null>(null)
export const $decisionsWarning = atom<string | null>(null)
export const $decisionsFetchedAt = atom<number | null>(null)
export const $decisionsCount = computed($decisions, items => items.length)

let decisionsInFlight: Promise<void> | null = null
let decisionsLastRun = 0

export async function refreshDecisions(force = false): Promise<void> {
  const now = Date.now()

  if (decisionsInFlight) {
    return decisionsInFlight
  }

  if (!force && now - decisionsLastRun < 2_000) {
    return
  }

  decisionsLastRun = now
  $decisionsLoading.set(true)

  decisionsInFlight = (async () => {
    try {
      const results = await listAllApprovals()
      const items: DecisionItem[] = []
      const failures: string[] = []

      for (const result of results) {
        if (result.error) {
          failures.push(`${result.plugin}: ${errorMessage(result.error)}`)
        } else {
          items.push(...result.items.filter(item => item.status.toLowerCase() !== 'resolved' && item.status.toLowerCase() !== 'approved' && item.status.toLowerCase() !== 'rejected' && item.status.toLowerCase() !== 'cancelled'))
        }
      }

      items.sort((a, b) => {
        const aTime = a.createdAt ? Date.parse(a.createdAt) : 0
        const bTime = b.createdAt ? Date.parse(b.createdAt) : 0
        return (Number.isFinite(bTime) ? bTime : 0) - (Number.isFinite(aTime) ? aTime : 0)
      })

      $decisions.set(items)
      $decisionsFetchedAt.set(Date.now())

      if (failures.length === results.length) {
        $decisionsError.set(failures.join(' · '))
        $decisionsWarning.set(null)
      } else {
        $decisionsError.set(null)
        $decisionsWarning.set(failures.length ? `Some sources could not be reached — ${failures.join(' · ')}` : null)
      }
    } catch (error) {
      $decisionsError.set(errorMessage(error))
    } finally {
      $decisionsLoading.set(false)
      decisionsInFlight = null
    }
  })()

  return decisionsInFlight
}

export function isDecisionsUnavailable(error: unknown): boolean {
  return isErrorKind(error, 'notFound') || isErrorKind(error, 'auth') || isErrorKind(error, 'network')
}

/* ----------------------------- Playbooks ----------------------------- */

export const $playbooks = atom<PlaybookDef[]>([])
export const $playbooksLoading = atom(false)
export const $playbooksError = atom<string | null>(null)

let playbooksLoaded = false

export async function loadPlaybooks(force = false): Promise<void> {
  if ($playbooksLoading.get() || (playbooksLoaded && !force)) {
    return
  }

  $playbooksLoading.set(true)
  $playbooksError.set(null)

  try {
    const list = await listPlaybooks()
    $playbooks.set(list)
    playbooksLoaded = true
  } catch (error) {
    $playbooksError.set(errorMessage(error))
  } finally {
    $playbooksLoading.set(false)
  }
}

/* ----------------------------- Mobile UI ----------------------------- */

export const $mobileDrawerOpen = atom(false)
