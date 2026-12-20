import { useStore } from '@nanostores/react'
import { Brain, Home, LayoutGrid, MessageSquare, Newspaper, Plus, ShieldCheck } from 'lucide-react'
import { useCallback, useEffect, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { NEW_CHAT_ROUTE } from '@/lib/route-owner'
import { requestComposerDraftSync, stashSessionDraft } from '@/store/composer'

import { FlagshipRail } from './FlagshipRail'
import { $decisionsCount, $mobileDrawerOpen } from './store'

interface DockTab {
  id: string
  label: string
  route: string
  icon: ReactNode
  badge?: number
  active: (pathname: string) => boolean
}

function isDockActive(pathname: string, route: string): boolean {
  if (route === '/') {
    return pathname === '/' || /^\/[0-9a-zA-Z_-]{6,}$/.test(pathname)
  }

  return pathname === route || pathname.startsWith(`${route}/`)
}

export function FlagshipMobile() {
  const navigate = useNavigate()
  const location = useLocation()
  const drawerOpen = useStore($mobileDrawerOpen)
  const decisionCount = useStore($decisionsCount)

  const closeDrawer = useCallback(() => $mobileDrawerOpen.set(false), [])

  useEffect(() => {
    $mobileDrawerOpen.set(false)
  }, [location.pathname])

  useEffect(() => {
    if (!drawerOpen) return

    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        $mobileDrawerOpen.set(false)
      }
    }

    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [drawerOpen])

  const newChat = useCallback(() => {
    stashSessionDraft(null, '', [])

    if (location.pathname !== NEW_CHAT_ROUTE) {
      navigate(NEW_CHAT_ROUTE)
    }

    window.setTimeout(() => requestComposerDraftSync('reload'), 40)
    $mobileDrawerOpen.set(false)
  }, [location.pathname, navigate])

  const tabs: DockTab[] = [
    { id: 'chat', label: 'Chat', route: '/', icon: <MessageSquare size={19} />, active: pathname => pathname === '/' || pathname === '/roster' || /^\/[0-9a-zA-Z_-]{6,}$/.test(pathname) },
    { id: 'feed', label: 'Feed', route: '/feed', icon: <Newspaper size={19} />, active: pathname => isDockActive(pathname, '/feed') },
    { id: 'brain', label: 'Brain', route: '/brain', icon: <Brain size={19} />, active: pathname => isDockActive(pathname, '/brain') },
    { id: 'decisions', label: 'Decisions', route: '/decisions', icon: <ShieldCheck size={19} />, badge: decisionCount, active: pathname => isDockActive(pathname, '/decisions') || isDockActive(pathname, '/inbox') },
    {
      id: 'apps',
      label: 'Apps & Code',
      route: '/devices',
      icon: <LayoutGrid size={19} />,
      active: pathname => isDockActive(pathname, '/devices') || isDockActive(pathname, '/connections') || isDockActive(pathname, '/code') || isDockActive(pathname, '/market')
    }
  ]

  const currentTitle =
    tabs.find(tab => tab.active(location.pathname))?.label ??
    (location.pathname.startsWith('/routines') ? 'Routines' : location.pathname.startsWith('/market') ? 'Market' : 'Quanty')

  return (
    <>
      <header className="qfl-mobile-topbar qfl-scope" data-qfl-mobile-topbar="">
        <button
          aria-expanded={drawerOpen}
          aria-label="Open navigation"
          className="qfl-mobile-topbar-btn"
          onClick={() => $mobileDrawerOpen.set(true)}
          type="button"
        >
          {drawerOpen ? <Home size={19} /> : (
            <svg aria-hidden="true" fill="none" height="19" viewBox="0 0 24 24" width="19">
              <path d="M4 7h16M4 12h16M4 17h10" stroke="currentColor" strokeLinecap="round" strokeWidth="2" />
            </svg>
          )}
        </button>

        <button
          aria-label="Quanty home"
          className="qfl-mobile-pill"
          onClick={() => navigate('/')}
          type="button"
        >
          <span aria-hidden="true" className="qfl-mobile-pill-avatar">Q</span>
          <span className="qfl-mobile-pill-text">
            <span className="qfl-mobile-pill-title">Quanty</span>
            <span className="qfl-mobile-pill-sub">{currentTitle}</span>
          </span>
        </button>

        <button
          aria-label="New chat"
          className="qfl-mobile-topbar-btn"
          data-primary="true"
          onClick={newChat}
          type="button"
        >
          <Plus size={20} />
        </button>
      </header>

      {drawerOpen ? (
        <>
          <div
            aria-hidden="true"
            className="qfl-mobile-drawer-scrim"
            onClick={closeDrawer}
            onKeyDown={event => {
              if (event.key === 'Escape') closeDrawer()
            }}
            role="button"
            tabIndex={-1}
          />
          <div aria-label="Navigation drawer" aria-modal="true" className="qfl-mobile-drawer qfl-scope" role="dialog">
            <FlagshipRail onNavigate={closeDrawer} variant="drawer" />
          </div>
        </>
      ) : null}

      <nav aria-label="Primary mobile navigation" className="qfl-mobile-dock qfl-scope">
        {tabs.map(tab => (
          <button
            aria-current={tab.active(location.pathname) ? 'page' : undefined}
            aria-label={tab.label}
            className="qfl-dock-btn"
            key={tab.id}
            onClick={() => {
              if (location.pathname !== tab.route) {
                navigate(tab.route)
              }
            }}
            type="button"
          >
            <span className="qfl-dock-btn-icon">
              {tab.icon}
              {tab.badge ? <span className="qfl-dock-badge">{tab.badge > 99 ? '99+' : tab.badge}</span> : null}
            </span>
            <span>{tab.label}</span>
          </button>
        ))}
      </nav>
    </>
  )
}
