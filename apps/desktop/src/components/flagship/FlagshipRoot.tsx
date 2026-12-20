import { useEffect } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { NEW_CHAT_ROUTE } from '@/lib/route-owner'
import { requestComposerDraftSync, stashSessionDraft } from '@/store/composer'

import './flagship.css'
import { FlagshipMobile } from './FlagshipMobile'
import { refreshDecisions } from './store'

const DECISIONS_POLL_MS = 30_000

/**
 * App-level flagship host mounted once inside the portal controller:
 * - boots the shared decisions poll (drives the live nav badge)
 * - registers Alt+N for New chat
 * - mounts the mobile top bar, drawer and 5-tab glass dock (<768px via CSS)
 */
export function FlagshipRoot() {
  const navigate = useNavigate()
  const location = useLocation()

  useEffect(() => {
    void refreshDecisions(true)

    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') {
        void refreshDecisions()
      }
    }, DECISIONS_POLL_MS)

    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        void refreshDecisions()
      }
    }

    window.addEventListener('focus', onVisible)
    document.addEventListener('visibilitychange', onVisible)

    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', onVisible)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) {
        return
      }

      if (event.key.toLowerCase() !== 'n') {
        return
      }

      const target = event.target as HTMLElement | null

      if (target && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))) {
        return
      }

      event.preventDefault()
      stashSessionDraft(null, '', [])

      if (location.pathname !== NEW_CHAT_ROUTE) {
        navigate(NEW_CHAT_ROUTE)
      }

      window.setTimeout(() => requestComposerDraftSync('reload'), 40)
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [location.pathname, navigate])

  return <FlagshipMobile />
}
