import { useStore } from '@nanostores/react'
import { MessageSquare, Users } from 'lucide-react'
import { useLocation, useNavigate } from 'react-router'

import { requestComposerSetDraft } from '@/app/chat/composer/focus'
import { NEW_CHAT_ROUTE } from '@/lib/route-owner'
import { requestComposerDraftSync, stashSessionDraft } from '@/store/composer'
import { $connection, $gatewayState } from '@/store/session'

import { $roster, buildContactPrompt } from './store'
import type { RosterContact } from './types'

export function ChatRosterView() {
  const roster = useStore($roster)
  const gatewayState = useStore($gatewayState)
  const connection = useStore($connection)
  const navigate = useNavigate()
  const location = useLocation()

  const statusLabel =
    String(gatewayState) === 'open' || String(gatewayState) === 'connected' || String(gatewayState) === 'ready'
      ? 'Ready'
      : String(gatewayState) === 'connecting'
        ? 'Connecting'
        : String(gatewayState) === 'error'
          ? 'Offline'
          : 'Ready'
  const sandbox = connection ? (connection.mode === 'remote' ? (connection.remoteHost ? `Remote · ${connection.remoteHost}` : 'Remote sandbox') : 'Local sandbox') : null

  const openContact = (contact: RosterContact) => {
    const prompt = buildContactPrompt(contact)
    stashSessionDraft(null, prompt, [])

    if (location.pathname !== NEW_CHAT_ROUTE) {
      navigate(NEW_CHAT_ROUTE)
    }

    window.setTimeout(() => {
      requestComposerDraftSync('reload')
      void requestComposerSetDraft([], prompt, { active: true })
    }, 80)
  }

  return (
    <section aria-label="Bot roster" className="qfl-view qfl-scope">
      <div className="qfl-view-scroll">
        <div className="qfl-view-inner">
          <header className="qfl-page-head">
            <div>
              <div className="qfl-eyebrow"><Users size={13} /> Bot roster</div>
              <h1 className="qfl-page-title">Talk to your team</h1>
              <p className="qfl-page-subtitle">
                Specialised Quantrinity contacts live alongside your conversations. Pick one to open a fresh chat seeded with its role.
              </p>
            </div>
            <button className="qfl-btn" data-variant="primary" onClick={() => navigate('/')} type="button">
              <MessageSquare size={15} /> Back to chats
            </button>
          </header>

          <div className="qfl-grid">
            {roster.map(contact => (
              <article className="qfl-card" key={contact.id} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div className="qfl-row" style={{ alignItems: 'flex-start' }}>
                  <span aria-hidden="true" className="qfl-contact-avatar" style={{ background: contact.accent, inlineSize: 42, blockSize: 42, flexBasis: 42 }}>
                    {contact.glyph}
                  </span>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="qfl-card-title" style={{ fontSize: 15 }}>{contact.name}</div>
                    <div className="qfl-card-sub">{contact.role}</div>
                  </div>
                  <span className="qfl-tier" data-tier={contact.tier}>{contact.tier}</span>
                </div>
                <div className="qfl-tier-row">
                  <span className="qfl-badge" data-tone={statusLabel === 'Offline' ? 'danger' : 'success'}>{statusLabel}</span>
                  {sandbox ? <span className="qfl-badge">{sandbox}</span> : null}
                  {contact.playbookName ? <span className="qfl-badge" data-tone="accent">{contact.playbookName}</span> : null}
                </div>
                {contact.tools?.length ? (
                  <div className="qfl-playbook-roles">
                    {contact.tools.slice(0, 6).map(tool => (
                      <span className="qfl-file-chip" key={tool}>{tool}</span>
                    ))}
                  </div>
                ) : null}
                <button className="qfl-btn" data-variant="primary" onClick={() => openContact(contact)} style={{ marginTop: 'auto' }} type="button">
                  <MessageSquare size={15} /> Start chat
                </button>
              </article>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}
