import { useStore } from '@nanostores/react'
import { AlertTriangle, Check, Package, RefreshCw, Sparkles, Store, Users } from 'lucide-react'
import { Suspense, useCallback, useEffect, useState } from 'react'

import { CapabilitiesView } from '@/app/capabilities'

import { errorMessage } from './api'
import { $playbooks, $playbooksError, $playbooksLoading, $roster, hirePlaybookTeam, loadPlaybooks } from './store'
import type { PlaybookDef } from './types'

function tierForIndex(index: number): 'Core' | 'Crust' | 'Mantle' {
  if (index % 3 === 0) return 'Core'
  if (index % 3 === 1) return 'Mantle'
  return 'Crust'
}

function PlaybookCard({ playbook, teamSize }: { playbook: PlaybookDef; teamSize: number }) {
  const roster = useStore($roster)
  const [message, setMessage] = useState<{ tone: 'error' | 'success' | 'warn'; text: string } | null>(null)
  const hiredMembers = roster.filter(contact => contact.playbookId === playbook.id)
  const hired = hiredMembers.length > 0

  const hire = useCallback(() => {
    try {
      const result = hirePlaybookTeam(playbook)

      if (result.added.length > 0) {
        setMessage({
          tone: 'success',
          text: `Hired ${result.added.length} ${result.added.length === 1 ? 'specialist' : 'specialists'} to your roster. ${result.skipped ? `${result.skipped} already present.` : ''}`.trim()
        })
      } else {
        setMessage({ tone: 'warn', text: 'This team is already on your roster.' })
      }
    } catch (error) {
      setMessage({ tone: 'error', text: errorMessage(error) })
    }
  }, [playbook])

  return (
    <article aria-label={`Playbook: ${playbook.title}`} className="qfl-playbook-card">
      <div className="qfl-row" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div style={{ minWidth: 0, flex: 1 }}>
          <div className="qfl-tier-row" style={{ marginBottom: 5 }}>
            {playbook.category ? <span className="qfl-badge" data-tone="accent">{playbook.category}</span> : null}
            {playbook.roles.length ? (
              <span className="qfl-badge"><Users size={11} /> {playbook.roles.length} roles</span>
            ) : null}
            {hired ? (
              <span className="qfl-badge" data-tone="success"><Check size={11} /> On roster · {teamSize}</span>
            ) : null}
          </div>
          <h3 className="qfl-card-title" style={{ fontSize: 16 }}>{playbook.title || playbook.name}</h3>
        </div>
        <Sparkles aria-hidden="true" size={18} style={{ color: 'var(--qfl-accent-2)', flex: '0 0 auto' }} />
      </div>

      {playbook.description ? <p className="qfl-card-sub">{playbook.description}</p> : null}

      {playbook.roles.length ? (
        <div className="qfl-playbook-roles">
          {playbook.roles.map((role, index) => (
            <span className="qfl-playbook-role" key={`${role.name}:${index}`} title={role.role}>
              {role.name} · <span style={{ color: 'var(--qfl-faint)' }}>{role.tier ?? tierForIndex(index)}</span>
            </span>
          ))}
        </div>
      ) : null}

      {playbook.tools.length ? (
        <div className="qfl-playbook-roles">
          {playbook.tools.slice(0, 6).map(tool => (
            <span className="qfl-file-chip" key={tool}>{tool}</span>
          ))}
        </div>
      ) : null}

      {message ? (
        <div
          className="qfl-alert"
          data-tone={message.tone === 'success' ? 'success' : message.tone === 'warn' ? 'warn' : undefined}
          role={message.tone === 'error' ? 'alert' : 'status'}
        >
          <span>{message.text}</span>
        </div>
      ) : null}

      <div className="qfl-row" style={{ marginTop: 'auto' }}>
        <button className="qfl-btn" data-variant={hired ? 'ghost' : 'primary'} onClick={hire} type="button">
          {hired ? <Users size={15} /> : <Sparkles size={15} />}
          {hired ? 'Add missing roles' : 'Hire Team'}
        </button>
        {playbook.tools.length ? <span className="qfl-hint">Tools: {playbook.tools.join(', ')}</span> : null}
      </div>
    </article>
  )
}

export function MarketView() {
  const [tab, setTab] = useState<'playbooks' | 'plugins'>('playbooks')
  const playbooks = useStore($playbooks)
  const loading = useStore($playbooksLoading)
  const error = useStore($playbooksError)
  const roster = useStore($roster)
  const [query, setQuery] = useState('')

  useEffect(() => {
    void loadPlaybooks()
  }, [])

  const filtered = playbooks.filter(playbook => {
    const needle = query.trim().toLowerCase()

    if (!needle) return true

    return [playbook.title, playbook.name, playbook.description, playbook.category ?? '', ...playbook.tools, ...playbook.roles.map(role => role.name)]
      .join(' ')
      .toLowerCase()
      .includes(needle)
  })

  const hiredTeams = new Set(roster.map(contact => contact.playbookId).filter(Boolean)).size

  return (
    <section aria-label="Quanty Market" className="qfl-view qfl-scope">
      <div className="qfl-view-scroll">
        <div className="qfl-view-inner">
          <header className="qfl-page-head">
            <div>
              <div className="qfl-eyebrow"><Store size={13} /> Quanty Market</div>
              <h1 className="qfl-page-title">Quanty Market</h1>
              <p className="qfl-page-subtitle">
                Hire ready-made Quantrinity teams straight to your bot roster, and browse plugins and skills from the live Quanty catalog.
              </p>
            </div>
            <div className="qfl-tabs" role="tablist" aria-label="Market sections">
              <button aria-selected={tab === 'playbooks'} className="qfl-tab" onClick={() => setTab('playbooks')} role="tab" type="button">
                <Users size={14} /> Team Playbooks
              </button>
              <button aria-selected={tab === 'plugins'} className="qfl-tab" onClick={() => setTab('plugins')} role="tab" type="button">
                <Package size={14} /> Plugins &amp; Skills
              </button>
            </div>
          </header>

          {tab === 'playbooks' ? (
            <>
              <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div className="qfl-row">
                  <label className="qfl-label" style={{ flex: '1 1 240px' }}>
                    Search playbooks
                    <input
                      className="qfl-input"
                      onChange={event => setQuery(event.target.value)}
                      placeholder="e.g. launch, research, video, engineering"
                      value={query}
                    />
                  </label>
                  <button className="qfl-btn" disabled={loading} onClick={() => void loadPlaybooks(true)} type="button">
                    {loading ? <span className="qfl-spinner" /> : <RefreshCw size={14} />}
                    Refresh catalog
                  </button>
                </div>
                <div className="qfl-hint">
                  {playbooks.length} playbooks indexed · {roster.length} contacts on your roster
                  {hiredTeams ? ` · ${hiredTeams} hired ${hiredTeams === 1 ? 'team' : 'teams'}` : ''}
                </div>
              </div>

              {error ? (
                <div className="qfl-alert" role="alert">
                  <AlertTriangle size={16} />
                  <div style={{ flex: 1 }}>
                    <strong>Playbook catalog unavailable.</strong> {error}
                  </div>
                  <button className="qfl-btn" data-variant="sm" onClick={() => void loadPlaybooks(true)} type="button">Retry</button>
                </div>
              ) : null}

              {loading && playbooks.length === 0 ? (
                <div className="qfl-grid" aria-busy="true">
                  {[0, 1, 2, 3].map(index => (
                    <div className="qfl-card" key={index} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                      <div className="qfl-skeleton" style={{ width: '30%' }} />
                      <div className="qfl-skeleton" style={{ width: '70%', height: 18 }} />
                      <div className="qfl-skeleton" style={{ width: '95%' }} />
                      <div className="qfl-skeleton" style={{ width: '60%' }} />
                    </div>
                  ))}
                </div>
              ) : filtered.length === 0 && !error ? (
                <div className="qfl-empty">
                  <Users size={26} />
                  <span className="qfl-empty-title">{playbooks.length === 0 ? 'No playbooks published yet' : 'No playbooks match your search'}</span>
                  <span className="qfl-empty-desc">
                    {playbooks.length === 0
                      ? 'The Team Playbooks catalog is served from /playbooks/playbooks-catalog.json. Once it is published, teams will appear here ready to hire.'
                      : 'Try a different keyword or clear the search.'}
                  </span>
                </div>
              ) : (
                <div className="qfl-grid">
                  {filtered.map(playbook => (
                    <PlaybookCard
                      key={playbook.id}
                      playbook={playbook}
                      teamSize={roster.filter(contact => contact.playbookId === playbook.id).length}
                    />
                  ))}
                </div>
              )}
            </>
          ) : (
            <div className="qfl-connectors-embed">
              <Suspense fallback={<div style={{ padding: 20 }} className="qfl-hint">Loading plugins and skills…</div>}>
                <CapabilitiesView embedded surface="capabilities" />
              </Suspense>
            </div>
          )}
        </div>
      </div>
    </section>
  )
}
