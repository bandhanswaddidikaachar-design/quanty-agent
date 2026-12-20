import { AlertTriangle, Clock, Pause, Play, Radio, RefreshCw, Send, Skull, Square } from 'lucide-react'
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { CronView } from '@/app/cron'

import {
  createFreefallRun,
  errorMessage,
  freefallControl,
  freefallEventsUrl,
  getFreefallRun,
  listFreefallRuns,
  normalizeFreefallEvent
} from './api'
import type { FreefallEvent, FreefallMode, FreefallRun } from './types'

const MODES: Array<{ id: FreefallMode; label: string; hint: string }> = [
  { id: 'dry_run', label: 'Dry-Run', hint: 'Plan only' },
  { id: 'guide', label: 'Guide', hint: 'Step approval' },
  { id: 'background', label: 'Background', hint: 'Autonomous' },
  { id: 'drive', label: 'Drive', hint: 'Full control' }
]

const TERMINAL = new Set(['completed', 'done', 'failed', 'error', 'stopped', 'killed', 'cancelled', 'canceled', 'paused'])
const ACTIVE = new Set(['queued', 'pending', 'running', 'in_progress', 'in-progress', 'started', 'active'])

function isTerminal(status: string): boolean {
  return TERMINAL.has(status.toLowerCase())
}

function statusTone(status: string): 'accent' | 'danger' | 'success' | 'warn' {
  const lowered = status.toLowerCase()

  if (['completed', 'done', 'success', 'succeeded'].includes(lowered)) return 'success'
  if (['failed', 'error', 'stopped', 'killed', 'cancelled', 'canceled'].includes(lowered)) return 'danger'
  if (ACTIVE.has(lowered) || lowered === 'paused') return 'warn'
  return 'accent'
}

function formatWhen(value?: string): string {
  if (!value) return ''

  const parsed = Date.parse(value)

  if (!Number.isFinite(parsed)) return value

  return new Date(parsed).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function RoutinesFreeFallView() {
  const [tab, setTab] = useState<'freefall' | 'routines'>('freefall')

  const [runs, setRuns] = useState<FreefallRun[]>([])
  const [runsLoading, setRunsLoading] = useState(true)
  const [runsError, setRunsError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<FreefallRun | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [events, setEvents] = useState<FreefallEvent[]>([])
  const [streamState, setStreamState] = useState<'idle' | 'live' | 'polling'>('idle')

  const [mode, setMode] = useState<FreefallMode>('guide')
  const [goal, setGoal] = useState('')
  const [budgetInput, setBudgetInput] = useState('')
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)

  const [controlBusy, setControlBusy] = useState<string | null>(null)
  const [controlError, setControlError] = useState<string | null>(null)
  const [steerOpen, setSteerOpen] = useState(false)
  const [steerText, setSteerText] = useState('')
  const detailToken = useRef(0)
  const runsRef = useRef(runs)
  runsRef.current = runs

  const loadRuns = useCallback(async () => {
    setRunsLoading(true)
    setRunsError(null)

    try {
      const list = await listFreefallRuns()
      setRuns(list)
      setSelectedId(current => {
        if (current && list.some(run => run.id === current)) {
          return current
        }

        return list[0]?.id ?? null
      })
    } catch (error) {
      setRunsError(errorMessage(error))
    } finally {
      setRunsLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadRuns()
  }, [loadRuns])

  const fetchDetail = useCallback(async (id: string, silent = false) => {
    const token = ++detailToken.current

    if (!silent) {
      setDetailLoading(true)
    }

    try {
      const run = await getFreefallRun(id)

      if (token === detailToken.current) {
        setDetail(run)
        setRuns(current => current.map(item => (item.id === run.id ? { ...item, ...run } : item)))
      }
    } catch (error) {
      if (token === detailToken.current && !silent) {
        setControlError(errorMessage(error))
      }
    } finally {
      if (token === detailToken.current && !silent) {
        setDetailLoading(false)
      }
    }
  }, [])

  // Selected run detail + polling fallback.
  useEffect(() => {
    if (!selectedId) {
      setDetail(null)
      setEvents([])
      setStreamState('idle')
      return
    }

    setEvents([])
    setControlError(null)
    setSteerOpen(false)
    void fetchDetail(selectedId)

    const listRun = runsRef.current.find(run => run.id === selectedId)
    const shouldPoll = !listRun || !isTerminal(listRun.status)

    if (!shouldPoll) {
      return
    }

    const timer = window.setInterval(() => {
      const current = runsRef.current.find(run => run.id === selectedId)
      if (current && isTerminal(current.status)) {
        window.clearInterval(timer)
        return
      }
      void fetchDetail(selectedId, true)
    }, 5_000)

    return () => window.clearInterval(timer)
  }, [selectedId, fetchDetail])

  // SSE stream for the selected run, with graceful polling fallback.
  useEffect(() => {
    if (!selectedId || typeof EventSource === 'undefined') {
      if (selectedId) setStreamState('polling')
      return
    }

    let source: EventSource | null = null
    let closed = false

    try {
      source = new EventSource(freefallEventsUrl(selectedId), { withCredentials: true })
      setStreamState('live')

      source.onmessage = event => {
        const parsed = normalizeFreefallEvent(String(event.data ?? ''))

        if (parsed) {
          setEvents(current => [...current.slice(-79), parsed])
        }
      }

      source.onerror = () => {
        if (closed) return

        setStreamState('polling')
        source?.close()
        source = null
      }
    } catch {
      setStreamState('polling')
    }

    return () => {
      closed = true
      source?.close()
    }
  }, [selectedId])

  const activeRun = useMemo(() => {
    if (detail && detail.id === selectedId) {
      return detail
    }

    return runs.find(run => run.id === selectedId) ?? null
  }, [detail, runs, selectedId])

  const createRun = useCallback(async () => {
    const trimmed = goal.trim()

    if (!trimmed) return

    setCreating(true)
    setCreateError(null)

    try {
      const budget = budgetInput.trim() ? Number(budgetInput) : undefined
      const run = await createFreefallRun({
        goal: trimmed,
        mode,
        budget: budget !== undefined && Number.isFinite(budget) ? budget : undefined
      })

      setRuns(current => [run, ...current.filter(item => item.id !== run.id)])
      setSelectedId(run.id)
      setDetail(run)
      setGoal('')
    } catch (error) {
      setCreateError(errorMessage(error))
    } finally {
      setCreating(false)
    }
  }, [budgetInput, goal, mode])

  const control = useCallback(
    async (action: 'pause' | 'resume' | 'ripcord' | 'steer') => {
      if (!selectedId) return

      setControlError(null)

      if (action === 'ripcord') {
        // Reflect the stopped state immediately; the backend call confirms it.
        setRuns(current => current.map(run => (run.id === selectedId ? { ...run, status: 'stopped' } : run)))
        setDetail(current => (current && current.id === selectedId ? { ...current, status: 'stopped' } : current))
      }

      setControlBusy(action)

      try {
        await freefallControl(selectedId, action, action === 'steer' ? { comment: steerText.trim(), message: steerText.trim() } : {})
        setSteerOpen(false)
        setSteerText('')
        void fetchDetail(selectedId, true)
      } catch (error) {
        setControlError(
          action === 'ripcord'
            ? `Ripcord request failed — the run may still be active. ${errorMessage(error)}`
            : errorMessage(error)
        )
      } finally {
        setControlBusy(null)
      }
    },
    [fetchDetail, selectedId, steerText]
  )

  const budget = activeRun?.budget ?? null
  const budgetPercent = useMemo(() => {
    if (!budget || budget.used === undefined || !budget.limit || budget.limit <= 0) {
      return null
    }

    return Math.min(100, Math.max(0, Math.round((budget.used / budget.limit) * 100)))
  }, [budget])

  const paused = activeRun ? activeRun.status.toLowerCase() === 'paused' : false
  const stopped = activeRun ? ['stopped', 'killed', 'completed', 'failed'].includes(activeRun.status.toLowerCase()) : false
  const timelineSteps = activeRun?.steps ?? []

  return (
    <section aria-label="Routines and Free Fall" className="qfl-view qfl-scope">
      <div className="qfl-view-scroll">
        <div className="qfl-view-inner">
          <header className="qfl-page-head">
            <div>
              <div className="qfl-eyebrow"><Clock size={13} /> Routines &amp; FreeFall</div>
              <h1 className="qfl-page-title">Routines &amp; FreeFall</h1>
              <p className="qfl-page-subtitle">
                Scheduled jobs run on your agents. Free Fall runs long tasks live with a visible step timeline, budget meter and an always-available Ripcord.
              </p>
            </div>
            <div className="qfl-tabs" role="tablist" aria-label="Routines and FreeFall sections">
              <button aria-selected={tab === 'freefall'} className="qfl-tab" onClick={() => setTab('freefall')} role="tab" type="button">
                <Radio size={14} /> Free Fall monitor
              </button>
              <button aria-selected={tab === 'routines'} className="qfl-tab" onClick={() => setTab('routines')} role="tab" type="button">
                <Clock size={14} /> Routines
              </button>
            </div>
          </header>

          {tab === 'routines' ? (
            <div className="qfl-routines-frame">
              <Suspense fallback={<div style={{ padding: 20 }} className="qfl-hint">Loading routines…</div>}>
                <CronView onClose={() => setTab('freefall')} />
              </Suspense>
            </div>
          ) : (
            <>
              {runsError ? (
                <div className="qfl-alert" role="alert">
                  <AlertTriangle size={16} />
                  <div style={{ flex: 1 }}>
                    <strong>Free Fall service needs a connection.</strong> {runsError}
                    <div className="qfl-hint" style={{ marginTop: 4 }}>Sign in to Quanty and retry. No runs are shown until the Free Fall service responds.</div>
                  </div>
                  <button className="qfl-btn" data-variant="sm" onClick={() => void loadRuns()} type="button">Retry</button>
                </div>
              ) : null}

              <div className="qfl-freefall-grid">
                <div style={{ display: 'flex', flexDirection: 'column', gap: 14, minWidth: 0 }}>
                  <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                    <div>
                      <h2 className="qfl-card-title">Start a Free Fall run</h2>
                      <p className="qfl-card-sub">Choose how much autonomy the run gets, then describe the goal.</p>
                    </div>

                    <div className="qfl-mode-grid" role="group" aria-label="Run mode">
                      {MODES.map(item => (
                        <button
                          aria-pressed={mode === item.id}
                          className="qfl-mode-btn"
                          key={item.id}
                          onClick={() => setMode(item.id)}
                          type="button"
                        >
                          <span>{item.label}</span>
                          <small>{item.hint}</small>
                        </button>
                      ))}
                    </div>

                    <label className="qfl-label">
                      Goal
                      <textarea
                        className="qfl-textarea"
                        onChange={event => setGoal(event.target.value)}
                        placeholder="What should Free Fall accomplish?"
                        value={goal}
                      />
                    </label>

                    <label className="qfl-label">
                      Budget (optional)
                      <input
                        className="qfl-input"
                        inputMode="numeric"
                        min={0}
                        onChange={event => setBudgetInput(event.target.value.replace(/[^0-9.]/g, ''))}
                        placeholder="Run budget"
                        value={budgetInput}
                      />
                    </label>

                    {createError ? (
                      <div className="qfl-alert" role="alert">
                        <AlertTriangle size={15} />
                        <span>{createError}</span>
                      </div>
                    ) : null}

                    <button
                      className="qfl-btn"
                      data-variant="primary"
                      disabled={creating || !goal.trim()}
                      onClick={() => void createRun()}
                      type="button"
                    >
                      {creating ? <span className="qfl-spinner" /> : <Play size={15} />}
                      Start {MODES.find(item => item.id === mode)?.label ?? mode} run
                    </button>
                  </div>

                  <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
                      <h2 className="qfl-card-title">Runs</h2>
                      <button
                        aria-label="Refresh Free Fall runs"
                        className="qfl-icon-btn"
                        disabled={runsLoading}
                        onClick={() => void loadRuns()}
                        title="Refresh runs"
                        type="button"
                      >
                        {runsLoading ? <span className="qfl-spinner" /> : <RefreshCw size={15} />}
                      </button>
                    </div>

                    {runsLoading && runs.length === 0 ? (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingBlock: 8 }}>
                        <div className="qfl-skeleton" style={{ width: '86%' }} />
                        <div className="qfl-skeleton" style={{ width: '72%' }} />
                      </div>
                    ) : runs.length === 0 && !runsError ? (
                      <p className="qfl-hint" style={{ paddingBlock: 8 }}>No Free Fall runs yet.</p>
                    ) : (
                      <div className="qfl-run-list" role="listbox" aria-label="Free Fall runs">
                        {runs.map(run => (
                          <button
                            aria-current={run.id === selectedId ? 'true' : undefined}
                            className="qfl-run-item"
                            key={run.id}
                            onClick={() => setSelectedId(run.id)}
                            role="option"
                            type="button"
                          >
                            <span className="qfl-run-item-title">{run.goal || run.id}</span>
                            <span className="qfl-run-item-meta">
                              <span>{run.mode}</span>
                              <span className="qfl-badge" data-tone={statusTone(run.status)} style={{ marginInlineStart: 'auto' }}>
                                {run.status}
                              </span>
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 14, minWidth: 0 }}>
                  {activeRun ? (
                    <>
                      <div className="qfl-row" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
                        <div style={{ minWidth: 0 }}>
                          <div className="qfl-tier-row" style={{ marginBottom: 5 }}>
                            <span className="qfl-badge" data-tone={statusTone(activeRun.status)}>{activeRun.status}</span>
                            <span className="qfl-badge">{activeRun.mode}</span>
                            <span className="qfl-hint">
                              {streamState === 'live' ? 'Live stream' : streamState === 'polling' ? 'Polling for updates' : ''}
                            </span>
                          </div>
                          <h2 className="qfl-card-title" style={{ fontSize: 16 }}>{activeRun.goal || activeRun.id}</h2>
                        </div>
                        <button
                          aria-label="Refresh run detail"
                          className="qfl-icon-btn"
                          disabled={detailLoading}
                          onClick={() => selectedId && void fetchDetail(selectedId)}
                          title="Refresh run"
                          type="button"
                        >
                          {detailLoading ? <span className="qfl-spinner" /> : <RefreshCw size={15} />}
                        </button>
                      </div>

                      {activeRun.error ? (
                        <div className="qfl-alert" role="alert">
                          <AlertTriangle size={15} />
                          <span>{activeRun.error}</span>
                        </div>
                      ) : null}

                      {budget ? (
                        <div className="qfl-budget">
                          <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
                            <span className="qfl-eyebrow" style={{ margin: 0 }}>Budget</span>
                            <span className="qfl-hint qfl-mono">
                              {budget.used !== undefined && budget.limit !== undefined
                                ? `${budget.used} / ${budget.limit}${budget.unit ? ` ${budget.unit}` : ''}`
                                : budget.label ?? (budget.limit !== undefined ? `Limit ${budget.limit}` : 'Reported')}
                            </span>
                          </div>
                          {budgetPercent !== null ? (
                            <div className="qfl-budget-track" role="progressbar" aria-valuemax={100} aria-valuemin={0} aria-valuenow={budgetPercent}>
                              <div className="qfl-budget-fill" data-over={budgetPercent >= 90 ? 'true' : undefined} style={{ width: `${budgetPercent}%` }} />
                            </div>
                          ) : null}
                        </div>
                      ) : (
                        <div className="qfl-hint">No budget reported for this run.</div>
                      )}

                      <div className="qfl-row">
                        <button
                          className="qfl-btn"
                          disabled={controlBusy !== null || stopped}
                          onClick={() => void control(paused ? 'resume' : 'pause')}
                          type="button"
                        >
                          {controlBusy === 'pause' || controlBusy === 'resume' ? (
                            <span className="qfl-spinner" />
                          ) : paused ? (
                            <Play size={14} />
                          ) : (
                            <Pause size={14} />
                          )}
                          {paused ? 'Resume' : 'Pause'}
                        </button>
                        <button
                          className="qfl-btn"
                          data-variant="ghost"
                          disabled={controlBusy !== null || stopped}
                          onClick={() => setSteerOpen(open => !open)}
                          type="button"
                        >
                          <Send size={14} /> Steer
                        </button>
                      </div>

                      {steerOpen ? (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                          <textarea
                            aria-label="Steer this Free Fall run"
                            className="qfl-textarea"
                            onChange={event => setSteerText(event.target.value)}
                            placeholder="Give the run a new direction…"
                            style={{ minBlockSize: 72 }}
                            value={steerText}
                          />
                          <button
                            className="qfl-btn"
                            data-variant="primary"
                            disabled={!steerText.trim() || controlBusy !== null}
                            onClick={() => void control('steer')}
                            type="button"
                          >
                            {controlBusy === 'steer' ? <span className="qfl-spinner" /> : <Send size={14} />}
                            Send steer
                          </button>
                        </div>
                      ) : null}

                      {controlError ? (
                        <div className="qfl-alert" role="alert">
                          <AlertTriangle size={15} />
                          <span>{controlError}</span>
                        </div>
                      ) : null}

                      <button
                        aria-label="Ripcord kill switch — stop this run immediately"
                        className="qfl-ripcord"
                        data-stopped={stopped ? 'true' : undefined}
                        disabled={controlBusy !== null || stopped}
                        onClick={() => void control('ripcord')}
                        type="button"
                      >
                        {stopped ? <Square size={18} /> : <Skull size={18} />}
                        {stopped ? 'Run stopped' : controlBusy === 'ripcord' ? 'Pulling Ripcord…' : 'Ripcord Kill Switch'}
                      </button>

                      <div>
                        <div className="qfl-eyebrow">Step timeline</div>
                        {timelineSteps.length > 0 ? (
                          <ol className="qfl-timeline">
                            {timelineSteps.map(step => (
                              <li className="qfl-timeline-item" key={step.id}>
                                <span className="qfl-timeline-dot" data-status={step.status} />
                                <div style={{ minWidth: 0 }}>
                                  <div className="qfl-timeline-label">{step.label}</div>
                                  <div className="qfl-timeline-meta">
                                    <span>{step.status}</span>
                                    {step.timestamp ? <span>· {formatWhen(step.timestamp) ?? step.timestamp}</span> : null}
                                  </div>
                                  {step.detail ? <div className="qfl-hint" style={{ marginTop: 3 }}>{step.detail}</div> : null}
                                </div>
                              </li>
                            ))}
                          </ol>
                        ) : (
                          <p className="qfl-hint">No steps reported yet. Steps appear here as the run progresses.</p>
                        )}
                      </div>

                      {events.length > 0 ? (
                        <div>
                          <div className="qfl-eyebrow">Live events</div>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                            {events.slice(-12).map((event, index) => (
                              <div className="qfl-row" key={`${event.timestamp ?? 'event'}:${index}`} style={{ fontSize: 11.5, color: 'var(--qfl-muted)' }}>
                                {event.timestamp ? <span className="qfl-mono" style={{ color: 'var(--qfl-faint)' }}>{formatWhen(event.timestamp) ?? event.timestamp}</span> : null}
                                <span className="qfl-badge">{event.type}</span>
                                <span style={{ minWidth: 0, overflowWrap: 'anywhere' }}>{event.label}</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      ) : null}
                    </>
                  ) : (
                    <div className="qfl-empty">
                      <Radio size={26} />
                      <span className="qfl-empty-title">No run selected</span>
                      <span className="qfl-empty-desc">
                        Start a Free Fall run or pick one from the list to watch its steps, budget and live events.
                      </span>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </section>
  )
}
