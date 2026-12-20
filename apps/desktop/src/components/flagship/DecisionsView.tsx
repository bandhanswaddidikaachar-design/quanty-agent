import { useStore } from '@nanostores/react'
import { Check, ExternalLink, RefreshCw, ShieldAlert, ShieldCheck, Skull, X } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router'

import { errorMessage, sendDecisionAction } from './api'
import {
  $decisions,
  $decisionsError,
  $decisionsFetchedAt,
  $decisionsLoading,
  $decisionsWarning,
  refreshDecisions
} from './store'
import type { DecisionItem, RiskLevel } from './types'

function riskTone(risk: RiskLevel): 'danger' | 'success' | 'warn' {
  if (risk === 'high') return 'danger'
  if (risk === 'medium') return 'warn'
  return 'success'
}

function formatTime(value?: string): string {
  if (!value) return ''

  const parsed = Date.parse(value)

  if (!Number.isFinite(parsed)) {
    return value
  }

  return new Date(parsed).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function DecisionCardItem({ item }: { item: DecisionItem }) {
  const [busy, setBusy] = useState<'approve' | 'reject' | 'steer' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [steerOpen, setSteerOpen] = useState(false)
  const [steerText, setSteerText] = useState('')

  const act = useCallback(
    async (action: 'approve' | 'reject' | 'steer', comment?: string) => {
      setBusy(action)
      setError(null)

      try {
        await sendDecisionAction(item, action, action === 'steer' ? { instruction: comment ?? '' } : { comment })
        await refreshDecisions(true)
      } catch (err) {
        setError(errorMessage(err))
      } finally {
        setBusy(null)
      }
    },
    [item]
  )

  const evidence = item.evidence
  const hasEvidence = Boolean(evidence.text || evidence.diff || evidence.testSummary || evidence.links.length)

  return (
    <article aria-label={`Decision: ${item.title}`} className="qfl-decision" data-risk={item.risk}>
      <div className="qfl-decision-head">
        <div style={{ minWidth: 0 }}>
          <div className="qfl-tier-row" style={{ marginBottom: 6 }}>
            <span className="qfl-badge" data-tone="accent">{item.kind}</span>
            <span className="qfl-badge" data-tone={riskTone(item.risk)}>
              <ShieldAlert size={11} /> {item.risk} risk
            </span>
            <span className="qfl-hint">
              {item.plugin === 'quantcode-bridge'
                ? 'QuantCode'
                : item.plugin === 'quantos-ecosystem'
                  ? 'Quantrinity'
                  : item.plugin === 'quanty-phone-control'
                    ? 'Device Control'
                    : item.plugin}
            </span>
          </div>
          <h3 className="qfl-decision-title">{item.title}</h3>
        </div>
        {item.createdAt ? (
          <span className="qfl-hint" style={{ whiteSpace: 'nowrap' }}>{formatTime(item.createdAt)}</span>
        ) : null}
      </div>

      {item.summary ? <p className="qfl-decision-summary">{item.summary}</p> : null}

      {hasEvidence ? (
        <div className="qfl-decision-evidence">
          <span className="qfl-decision-evidence-label">Evidence</span>
          {evidence.text ? <div className="qfl-decision-evidence-text">{evidence.text}</div> : null}
          {evidence.testSummary ? (
            <div>
              <span className="qfl-decision-evidence-label">Tests</span>
              <div className="qfl-decision-evidence-text">{evidence.testSummary}</div>
            </div>
          ) : null}
          {evidence.diff ? (
            <div>
              <span className="qfl-decision-evidence-label">Diff</span>
              <pre className="qfl-pre" style={{ maxBlockSize: 190 }}>{evidence.diff}</pre>
            </div>
          ) : null}
          {evidence.links.length ? (
            <div className="qfl-row" style={{ gap: 8 }}>
              {evidence.links.map(link => (
                <a
                  className="qfl-badge"
                  href={link}
                  key={link}
                  rel="noreferrer noopener"
                  style={{ textTransform: 'none', textDecoration: 'none' }}
                  target="_blank"
                >
                  <ExternalLink size={11} /> {new URL(link).hostname}
                </a>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <div className="qfl-alert" role="alert">
          <ShieldAlert size={15} />
          <span>{error}</span>
        </div>
      ) : null}

      {steerOpen ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <textarea
            aria-label={`Steer ${item.title}`}
            className="qfl-textarea"
            onChange={event => setSteerText(event.target.value)}
            placeholder="Tell the agent what to change before approving…"
            style={{ minBlockSize: 72 }}
            value={steerText}
          />
          <div className="qfl-row">
            <button
              className="qfl-btn"
              data-variant="primary"
              disabled={busy !== null || !steerText.trim()}
              onClick={() => void act('steer', steerText.trim())}
              type="button"
            >
              {busy === 'steer' ? <span className="qfl-spinner" /> : null}
              Send steer
            </button>
            <button className="qfl-btn" data-variant="ghost" onClick={() => setSteerOpen(false)} type="button">
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="qfl-decision-actions">
          <button
            className="qfl-btn"
            data-variant="success"
            disabled={busy !== null}
            onClick={() => void act('approve')}
            type="button"
          >
            {busy === 'approve' ? <span className="qfl-spinner" /> : <Check size={15} />}
            Approve
          </button>
          <button
            className="qfl-btn"
            data-variant="danger"
            disabled={busy !== null}
            onClick={() => void act('reject')}
            type="button"
          >
            {busy === 'reject' ? <span className="qfl-spinner" /> : <X size={15} />}
            Reject
          </button>
          <button
            className="qfl-btn"
            data-variant="ghost"
            disabled={busy !== null}
            onClick={() => setSteerOpen(true)}
            type="button"
          >
            Steer
          </button>
          {item.prUrl ? (
            <a className="qfl-btn" data-variant="ghost" href={item.prUrl} rel="noreferrer noopener" target="_blank">
              <ExternalLink size={14} /> PR
            </a>
          ) : null}
        </div>
      )}
    </article>
  )
}

export function DecisionsView() {
  const navigate = useNavigate()
  const items = useStore($decisions)
  const loading = useStore($decisionsLoading)
  const error = useStore($decisionsError)
  const warning = useStore($decisionsWarning)
  const fetchedAt = useStore($decisionsFetchedAt)

  useEffect(() => {
    void refreshDecisions(true)
  }, [])

  return (
    <section aria-label="Decisions" className="qfl-view qfl-scope qfl-view-page">
      <div className="qfl-view-scroll">
        <div className="qfl-view-inner">
          <header className="qfl-page-head">
            <div>
              <div className="qfl-eyebrow"><ShieldCheck size={13} /> Decision deck</div>
              <h1 className="qfl-page-title">Decisions</h1>
              <p className="qfl-page-subtitle">
                Pending approvals from QuantCode Bridge and the Quantrinity ecosystem. Review the evidence, then approve, reject or steer.
              </p>
            </div>
            <div className="qfl-row">
              {items.length > 0 ? <span className="qfl-badge" data-tone="accent">{items.length} pending</span> : null}
              <button
                className="qfl-btn"
                data-variant="ghost"
                onClick={() => navigate('/routines')}
                title="Open Free Fall ripcord"
                type="button"
              >
                <Skull size={14} /> Ripcord
              </button>
              <button
                className="qfl-btn"
                disabled={loading}
                onClick={() => void refreshDecisions(true)}
                type="button"
              >
                {loading ? <span className="qfl-spinner" /> : <RefreshCw size={14} />}
                Refresh
              </button>
            </div>
          </header>

          {error ? (
            <div className="qfl-alert" role="alert">
              <ShieldAlert size={16} />
              <div style={{ flex: 1 }}>
                <strong>Approval sources unavailable.</strong> {error}
              </div>
              <button className="qfl-btn" data-variant="sm" onClick={() => void refreshDecisions(true)} type="button">
                Retry
              </button>
            </div>
          ) : null}

          {warning ? (
            <div className="qfl-alert" data-tone="warn" role="status">
              <ShieldAlert size={15} />
              <span>{warning}</span>
            </div>
          ) : null}

          {loading && items.length === 0 ? (
            <div className="qfl-deck" aria-busy="true" aria-label="Loading decisions">
              {[0, 1].map(index => (
                <div className="qfl-card" key={index} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <div className="qfl-skeleton" style={{ width: '35%' }} />
                  <div className="qfl-skeleton" style={{ width: '70%', height: 18 }} />
                  <div className="qfl-skeleton" style={{ width: '100%' }} />
                  <div className="qfl-skeleton" style={{ width: '86%' }} />
                </div>
              ))}
            </div>
          ) : items.length === 0 && !error ? (
            <div className="qfl-empty">
              <ShieldCheck size={26} />
              <span className="qfl-empty-title">No pending decisions</span>
              <span className="qfl-empty-desc">
                Nothing is waiting for approval right now. New QuantCode runs and ecosystem actions that need a human will appear here.
              </span>
              {fetchedAt ? <span className="qfl-hint">Checked {new Date(fetchedAt).toLocaleTimeString()}</span> : null}
            </div>
          ) : items.length > 0 ? (
            <div className="qfl-deck">
              {items.map(item => (
                <DecisionCardItem item={item} key={`${item.plugin}:${item.id}`} />
              ))}
            </div>
          ) : null}
        </div>
      </div>
    </section>
  )
}
