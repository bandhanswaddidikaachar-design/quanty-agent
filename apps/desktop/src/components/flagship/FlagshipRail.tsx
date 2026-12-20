import { useStore } from '@nanostores/react'
import {
  Brain,
  Clock,
  Code,
  MessageSquare,
  Moon,
  Plug,
  Plus,
  Search,
  Settings,
  ShieldCheck,
  Store,
  Sun
} from 'lucide-react'
import { type ReactNode, useCallback } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { SETTINGS_ROUTE } from '@/app/routes'
import { requestComposerSetDraft } from '@/app/chat/composer/focus'
import { NEW_CHAT_ROUTE } from '@/lib/route-owner'
import { openCommandPalette } from '@/store/command-palette'
import { requestComposerDraftSync, stashSessionDraft } from '@/store/composer'
import { $connection, $gatewayState } from '@/store/session'
import { useTheme } from '@/themes'

import { $decisionsCount, $roster, buildContactPrompt, $mobileDrawerOpen } from './store'
import type { RosterContact } from './types'

export const FLAGSHIP_ROUTES = {
  code: '/code',
  decisions: '/decisions',
  brain: '/brain',
  routines: '/routines',
  market: '/market',
  devices: '/devices'
} as const

interface NavMode {
  id: string
  label: string
  route: string
  icon: ReactNode
  badge?: number
}

function isModeActive(pathname: string, route: string): boolean {
  if (route === '/') {
    return pathname === '/' || pathname === '/index.html' || /^\/[0-9a-zA-Z_-]{6,}$/.test(pathname)
  }

  return pathname === route || pathname.startsWith(`${route}/`)
}

export function useOpenContactChat(): (contact: RosterContact) => void {
  const navigate = useNavigate()
  const location = useLocation()

  return useCallback(
    (contact: RosterContact) => {
      const prompt = buildContactPrompt(contact)

      stashSessionDraft(null, prompt, [])

      if (location.pathname !== NEW_CHAT_ROUTE) {
        navigate(NEW_CHAT_ROUTE)
      }

      // Wait for the fresh ChatView composer to mount, then push the persona draft
      // through the composer draft bus. The stash above covers a slower mount.
      window.setTimeout(() => {
        requestComposerDraftSync('reload')
        void requestComposerSetDraft([], prompt, { active: true })
      }, 80)
    },
    [location.pathname, navigate]
  )
}

function contactStatus(gatewayState: string, hadConnectionError: boolean): { label: string; tone: 'idle' | 'ready' | 'offline' } {
  if (hadConnectionError) {
    return { label: 'Offline', tone: 'offline' }
  }

  if (gatewayState === 'open' || gatewayState === 'connected' || gatewayState === 'ready') {
    return { label: 'Ready', tone: 'ready' }
  }

  if (gatewayState === 'connecting' || gatewayState === 'reconnecting' || gatewayState === 'idle') {
    return { label: gatewayState === 'idle' ? 'Ready' : 'Connecting', tone: 'idle' }
  }

  return { label: 'Offline', tone: 'offline' }
}

export function FlagshipRail({
  footer,
  onNavigate,
  variant = 'rail'
}: {
  footer?: ReactNode
  onNavigate?: () => void
  variant?: 'drawer' | 'rail'
}) {
  const location = useLocation()
  const navigate = useNavigate()
  const { resolvedMode, setMode } = useTheme()
  const roster = useStore($roster)
  const decisionCount = useStore($decisionsCount)
  const gatewayState = useStore($gatewayState)
  const connection = useStore($connection)
  const openContact = useOpenContactChat()

  const status = contactStatus(String(gatewayState ?? 'idle'), String(gatewayState ?? '').toLowerCase() === 'error')
  const sandboxLabel = connection
    ? connection.mode === 'remote'
      ? connection.remoteHost
        ? `Remote · ${connection.remoteHost}`
        : 'Remote sandbox'
      : 'Local sandbox'
    : null

  const go = useCallback(
    (route: string) => {
      if (location.pathname !== route) {
        navigate(route)
      }

      if (onNavigate) {
        onNavigate()
      } else {
        $mobileDrawerOpen.set(false)
      }
    },
    [location.pathname, navigate, onNavigate]
  )

  const startNewChat = useCallback(() => {
    stashSessionDraft(null, '', [])

    if (location.pathname !== NEW_CHAT_ROUTE) {
      navigate(NEW_CHAT_ROUTE)
    }

    window.setTimeout(() => requestComposerDraftSync('reload'), 40)

    if (onNavigate) {
      onNavigate()
    } else {
      $mobileDrawerOpen.set(false)
    }
  }, [location.pathname, navigate, onNavigate])

  const handleContact = useCallback(
    (contact: RosterContact) => {
      openContact(contact)

      if (onNavigate) {
        onNavigate()
      } else {
        $mobileDrawerOpen.set(false)
      }
    },
    [onNavigate, openContact]
  )

  const modes: NavMode[] = [
    { id: 'chats', label: 'Chats', route: '/', icon: <MessageSquare size={17} /> },
    { id: 'code', label: '</> Code', route: FLAGSHIP_ROUTES.code, icon: <Code size={17} /> },
    { id: 'decisions', label: 'Decisions', route: FLAGSHIP_ROUTES.decisions, icon: <ShieldCheck size={17} />, badge: decisionCount },
    { id: 'brain', label: 'Brain & Library', route: FLAGSHIP_ROUTES.brain, icon: <Brain size={17} /> },
    { id: 'routines', label: 'Routines & FreeFall', route: FLAGSHIP_ROUTES.routines, icon: <Clock size={17} /> },
    { id: 'devices', label: 'Connections & Devices', route: FLAGSHIP_ROUTES.devices, icon: <Plug size={17} /> },
    { id: 'market', label: 'Quanty Market', route: FLAGSHIP_ROUTES.market, icon: <Store size={17} /> }
  ]

  return (
    <aside
      aria-label="Quanty navigation"
      className="qfl-rail qfl-scope"
      data-qfl-rail={variant}
      data-slot="global-nav"
    >
      <div className="qfl-brand">
        <div aria-hidden="true" className="qfl-brand-mark">Q</div>
        <div className="qfl-brand-text">
          <span className="qfl-brand-name">Quanty</span>
          <span className="qfl-brand-sub">Quantrinity Ecosystem</span>
        </div>
      </div>

      <div className="qfl-rail-actions">
        <button
          aria-label="New chat (Alt+N)"
          className="qfl-rail-btn"
          data-primary="true"
          onClick={startNewChat}
          type="button"
        >
          <span aria-hidden="true" className="qfl-rail-btn-icon"><Plus size={17} /></span>
          <span className="qfl-rail-btn-label">New chat</span>
          <span className="qfl-kbd">Alt+N</span>
        </button>
        <button
          aria-label="Search (Ctrl+K)"
          className="qfl-rail-btn"
          onClick={() => {
            openCommandPalette()
            if (onNavigate) onNavigate()
          }}
          type="button"
        >
          <span aria-hidden="true" className="qfl-rail-btn-icon"><Search size={16} /></span>
          <span className="qfl-rail-btn-label">Search</span>
          <span className="qfl-kbd">Ctrl+K</span>
        </button>
      </div>

      <div className="qfl-rail-scroll">
        <nav aria-label="Modes" className="qfl-rail-actions">
          {modes.map(mode => (
            <button
              aria-current={isModeActive(location.pathname, mode.route) ? 'page' : undefined}
              className="qfl-rail-btn"
              data-active={isModeActive(location.pathname, mode.route) ? 'true' : undefined}
              key={mode.id}
              onClick={() => go(mode.route)}
              type="button"
            >
              <span aria-hidden="true" className="qfl-rail-btn-icon">{mode.icon}</span>
              <span className="qfl-rail-btn-label">{mode.label}</span>
              {mode.badge ? <span className="qfl-rail-badge">{mode.badge > 99 ? '99+' : mode.badge}</span> : null}
            </button>
          ))}
        </nav>

        <div className="qfl-rail-section-label">
          <span>Bot roster</span>
          <span>{roster.length}</span>
        </div>
        <div aria-label="Bot roster contacts" className="qfl-roster-inline" role="list">
          {roster.map(contact => (
            <button
              aria-label={`Chat with ${contact.name} — ${contact.role}`}
              className="qfl-contact"
              key={contact.id}
              onClick={() => handleContact(contact)}
              role="listitem"
              title={`${contact.name} · ${contact.tier}${sandboxLabel ? ` · ${sandboxLabel}` : ''} · ${status.label}`}
              type="button"
            >
              <span aria-hidden="true" className="qfl-contact-avatar" style={{ background: contact.accent }}>
                {contact.glyph}
              </span>
              <span className="qfl-contact-body">
                <span className="qfl-contact-name">
                  <span className="qfl-contact-name-text" style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{contact.name}</span>
                  <span className="qfl-tier" data-tier={contact.tier}>{contact.tier}</span>
                </span>
                <span className="qfl-contact-role">{contact.role}</span>
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="qfl-rail-foot">
        <div className="qfl-rail-foot-row">
          <div className="qfl-rail-foot-slot">{footer}</div>
          <button
            aria-label={resolvedMode === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            className="qfl-icon-btn"
            onClick={() => setMode(resolvedMode === 'dark' ? 'light' : 'dark')}
            title={resolvedMode === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            type="button"
          >
            {resolvedMode === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
          </button>
          <button
            aria-label="Settings"
            className="qfl-icon-btn"
            onClick={() => {
              navigate(SETTINGS_ROUTE)
              if (onNavigate) onNavigate()
              else $mobileDrawerOpen.set(false)
            }}
            title="Settings"
            type="button"
          >
            <Settings size={16} />
          </button>
        </div>
        {sandboxLabel ? (
          <div className="qfl-hint" style={{ paddingInline: 4 }} title={`${sandboxLabel} · ${status.label}`}>
            <span className="qfl-dot" data-health={status.tone === 'offline' ? 'offline' : status.tone === 'ready' ? 'online' : 'degraded'} style={{ display: 'inline-block', marginInlineEnd: 6, verticalAlign: 'middle' }} />
            {sandboxLabel}
          </div>
        ) : null}
      </div>
    </aside>
  )
}
