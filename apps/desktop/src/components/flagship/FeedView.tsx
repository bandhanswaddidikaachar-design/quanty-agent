import { useStore } from '@nanostores/react'
import { AlertTriangle, ArrowRight, ExternalLink, Inbox, Mail, RefreshCw, Sunrise } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router'

import { $cronJobs } from '@/store/cron'
import { $inboxAvailable, $inboxItems, $inboxLoadError, $inboxLoaded, refreshInbox } from '@/store/inbox'

import { errorMessage, listEcosystemConnectionApps } from './api'
import type { EcosystemApp } from './types'

function jobLabel(job: unknown): { title: string; schedule: string } {
  const record = job && typeof job === 'object' ? (job as Record<string, unknown>) : {}
  const title =
    (typeof record.title === 'string' && record.title) ||
    (typeof record.name === 'string' && record.name) ||
    (typeof record.prompt === 'string' && record.prompt.slice(0, 80)) ||
    (typeof record.id === 'string' && record.id) ||
    'Routine'
  const schedule =
    (typeof record.schedule_display === 'string' && record.schedule_display) ||
    (typeof record.schedule === 'string' && record.schedule) ||
    (typeof record.cron === 'string' && record.cron) ||
    'Scheduled'

  return { title, schedule }
}

function formatUnix(seconds: number): string {
  if (!Number.isFinite(seconds)) return ''

  const date = new Date(seconds * 1000)

  if (Number.isNaN(date.valueOf())) return ''

  return date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function FeedView() {
  const navigate = useNavigate()
  const items = useStore($inboxItems)
  const available = useStore($inboxAvailable)
  const loaded = useStore($inboxLoaded)
  const loadError = useStore($inboxLoadError)
  const jobs = useStore($cronJobs)

  const [refreshing, setRefreshing] = useState(false)
  const [mailApp, setMailApp] = useState<EcosystemApp | null>(null)
  const [mailError, setMailError] = useState<string | null>(null)
  const [mailLoading, setMailLoading] = useState(true)

  const refreshAll = useCallback(async () => {
    setRefreshing(true)
    void refreshInbox()
    setMailLoading(true)
    setMailError(null)

    try {
      const apps = await listEcosystemConnectionApps()
      const mail = apps.find(app => /quantmail|quant-mail|mail/i.test(`${app.id} ${app.name}`)) ?? null
      setMailApp(mail)
    } catch (error) {
      setMailError(errorMessage(error))
    } finally {
      setMailLoading(false)
      setRefreshing(false)
    }
  }, [])

  useEffect(() => {
    void refreshAll()
  }, [refreshAll])

  const today = new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })
  const unread = items.filter(item => item.unread).length

  return (
    <section aria-label="Feed" className="qfl-view qfl-scope">
      <div className="qfl-view-scroll">
        <div className="qfl-view-inner">
          <header className="qfl-page-head">
            <div>
              <div className="qfl-eyebrow"><Sunrise size={13} /> Feed</div>
              <h1 className="qfl-page-title">Morning Briefing</h1>
              <p className="qfl-page-subtitle">{today} · routine digests, unread updates and QuantMail highlights in one place.</p>
            </div>
            <button className="qfl-btn" disabled={refreshing} onClick={() => void refreshAll()} type="button">
              {refreshing ? <span className="qfl-spinner" /> : <RefreshCw size={14} />}
              Refresh feed
            </button>
          </header>

          <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
              <div>
                <h2 className="qfl-card-title">Routine digests</h2>
                <p className="qfl-card-sub">
                  {available === false
                    ? 'Routine inbox is not enabled on this backend.'
                    : `${items.length} delivered ${items.length === 1 ? 'run' : 'runs'}${unread ? ` · ${unread} unread` : ''}`}
                </p>
              </div>
              <Inbox size={18} />
            </div>

            {loadError ? (
              <div className="qfl-alert" role="alert" data-tone="warn">
                <AlertTriangle size={15} />
                <div style={{ flex: 1 }}>Could not load routine digests. Check the gateway connection and try refreshing.</div>
              </div>
            ) : null}

            {!loaded && !loadError ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }} aria-busy="true">
                <div className="qfl-skeleton" style={{ width: '70%' }} />
                <div className="qfl-skeleton" style={{ width: '54%' }} />
              </div>
            ) : items.length === 0 && !loadError ? (
              <div className="qfl-empty">
                <Inbox size={24} />
                <span className="qfl-empty-title">No routine digests yet</span>
                <span className="qfl-empty-desc">When a scheduled routine delivers a result, it will show up here as a digest.</span>
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {items.slice(0, 12).map(item => (
                  <button
                    className="qfl-run-item"
                    key={`${item.job_id}:${item.session_id}:${item.delivered_at}`}
                    onClick={() => navigate(`/${encodeURIComponent(item.session_id)}`)}
                    type="button"
                  >
                    <span className="qfl-run-item-title">
                      {item.job_name || 'Routine'}
                      {item.unread ? <span className="qfl-badge" data-tone="accent" style={{ marginInlineStart: 8 }}>new</span> : null}
                      {item.running ? <span className="qfl-badge" data-tone="warn" style={{ marginInlineStart: 6 }}>running</span> : null}
                    </span>
                    <span className="qfl-card-sub" style={{ margin: 0 }}>{item.preview || 'Open to read the full result.'}</span>
                    <span className="qfl-run-item-meta">
                      <span>{formatUnix(item.delivered_at)}</span>
                      <span className="qfl-badge" style={{ marginInlineStart: 'auto' }}>Open <ArrowRight size={11} /></span>
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
              <div>
                <h2 className="qfl-card-title">Upcoming routines</h2>
                <p className="qfl-card-sub">Scheduled jobs from your agents.</p>
              </div>
              <button className="qfl-btn" data-variant="sm" onClick={() => navigate('/routines')} type="button">
                Manage routines <ArrowRight size={13} />
              </button>
            </div>
            {jobs.length === 0 ? (
              <p className="qfl-hint">No scheduled routines found for the active scope.</p>
            ) : (
              <div className="qfl-row" style={{ gap: 8 }}>
                {jobs.slice(0, 8).map((job, index) => {
                  const meta = jobLabel(job)
                  return (
                    <span className="qfl-file-chip" key={`${meta.title}:${index}`} title={meta.title}>
                      {meta.title} · {meta.schedule}
                    </span>
                  )
                })}
              </div>
            )}
          </div>

          <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
              <div>
                <h2 className="qfl-card-title">QuantMail highlights</h2>
                <p className="qfl-card-sub">Live status of QuantMail from the Quantrinity ecosystem probe.</p>
              </div>
              <Mail size={18} />
            </div>
            {mailError ? (
              <div className="qfl-alert" role="alert" data-tone="warn">
                <AlertTriangle size={15} />
                <span>{mailError}</span>
              </div>
            ) : mailLoading ? (
              <div className="qfl-skeleton" style={{ width: '60%' }} />
            ) : mailApp ? (
              <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
                <div>
                  <div className="qfl-card-title">{mailApp.name}</div>
                  <div className="qfl-hint">
                    {mailApp.health === 'online' ? 'Online' : mailApp.health === 'degraded' ? 'Degraded' : mailApp.health === 'offline' ? 'Offline' : 'Status not reported'}
                    {mailApp.latencyMs !== undefined ? ` · ${Math.round(mailApp.latencyMs)} ms` : ''}
                  </div>
                </div>
                {mailApp.url ? (
                  <a className="qfl-btn" data-variant="sm" href={mailApp.url} rel="noreferrer noopener" target="_blank">
                    <ExternalLink size={13} /> Open QuantMail
                  </a>
                ) : null}
              </div>
            ) : (
              <p className="qfl-hint">QuantMail was not reported by the ecosystem probe. Open Connections &amp; Devices to retry.</p>
            )}
          </div>
        </div>
      </div>
    </section>
  )
}
