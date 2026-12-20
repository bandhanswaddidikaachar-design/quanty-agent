import { AlertTriangle, Code, ExternalLink, GitPullRequest, Loader2, Play, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import {
  createQuantcodeRun,
  errorMessage,
  getQuantcodeRun,
  listQuantcodeRepos,
  listQuantcodeRuns,
  requestQuantcodePrReview
} from './api'
import type { QuantcodeRepo, QuantcodeRun } from './types'

const ACTIVE_STATUSES = new Set(['queued', 'pending', 'running', 'in_progress', 'in-progress', 'started', 'working'])

function isActiveStatus(status: string): boolean {
  return ACTIVE_STATUSES.has(status.toLowerCase())
}

function runTone(status: string): 'accent' | 'danger' | 'success' | 'warn' {
  const lowered = status.toLowerCase()

  if (['completed', 'success', 'succeeded', 'done', 'passed', 'merged'].includes(lowered)) return 'success'
  if (['failed', 'error', 'cancelled', 'canceled', 'rejected'].includes(lowered)) return 'danger'
  if (isActiveStatus(status)) return 'warn'
  return 'accent'
}

function rawLink(run: QuantcodeRun, ...keys: string[]): string | undefined {
  for (const key of keys) {
    const value = run.raw[key]

    if (typeof value === 'string' && /^https?:\/\//i.test(value)) {
      return value
    }
  }

  return undefined
}

export function CodeView() {
  const [repos, setRepos] = useState<QuantcodeRepo[]>([])
  const [reposLoading, setReposLoading] = useState(true)
  const [reposError, setReposError] = useState<string | null>(null)
  const [runs, setRuns] = useState<QuantcodeRun[]>([])
  const [runsLoading, setRunsLoading] = useState(true)
  const [runsError, setRunsError] = useState<string | null>(null)
  const [selectedRepo, setSelectedRepo] = useState('')
  const [manualRepo, setManualRepo] = useState('')
  const [task, setTask] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const [runDetail, setRunDetail] = useState<QuantcodeRun | null>(null)
  const [runDetailLoading, setRunDetailLoading] = useState(false)
  const [runDetailError, setRunDetailError] = useState<string | null>(null)
  const [reviewBusy, setReviewBusy] = useState(false)
  const [reviewMessage, setReviewMessage] = useState<{ tone: 'error' | 'success'; text: string } | null>(null)
  const detailRequestRef = useRef(0)
  const runsRef = useRef(runs)
  runsRef.current = runs

  const loadRepos = useCallback(async () => {
    setReposLoading(true)
    setReposError(null)

    try {
      const list = await listQuantcodeRepos()
      setRepos(list)
      setSelectedRepo(current => {
        if (current && list.some(repo => repo.fullName === current)) {
          return current
        }

        return list[0]?.fullName ?? ''
      })
    } catch (error) {
      setReposError(errorMessage(error))
    } finally {
      setReposLoading(false)
    }
  }, [])

  const loadRuns = useCallback(async () => {
    setRunsLoading(true)
    setRunsError(null)

    try {
      const list = await listQuantcodeRuns()
      setRuns(list)
      setSelectedRunId(current => current ?? list[0]?.id ?? null)
    } catch (error) {
      setRunsError(errorMessage(error))
    } finally {
      setRunsLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadRepos()
    void loadRuns()
  }, [loadRepos, loadRuns])

  const fetchRunDetail = useCallback(async (id: string, silent = false) => {
    const token = ++detailRequestRef.current

    if (!silent) {
      setRunDetailLoading(true)
      setRunDetailError(null)
    }

    try {
      const run = await getQuantcodeRun(id)

      if (token === detailRequestRef.current) {
        setRunDetail(run)
        setRunDetailError(null)
        setRuns(current => current.map(item => (item.id === run.id ? { ...item, ...run } : item)))
      }
    } catch (error) {
      if (token === detailRequestRef.current && !silent) {
        setRunDetailError(errorMessage(error))
      }
    } finally {
      if (token === detailRequestRef.current && !silent) {
        setRunDetailLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    if (!selectedRunId) {
      setRunDetail(null)
      return
    }

    setReviewMessage(null)
    void fetchRunDetail(selectedRunId)

    const listRun = runsRef.current.find(run => run.id === selectedRunId)

    if (listRun && !isActiveStatus(listRun.status)) {
      return
    }

    const timer = window.setInterval(() => {
      const current = runsRef.current.find(run => run.id === selectedRunId)
      if (current && !isActiveStatus(current.status)) {
        window.clearInterval(timer)
        return
      }
      void fetchRunDetail(selectedRunId, true)
    }, 5_000)

    return () => window.clearInterval(timer)
  }, [selectedRunId, fetchRunDetail])

  const activeRun = runDetail && runDetail.id === selectedRunId ? runDetail : runs.find(run => run.id === selectedRunId) ?? null
  const repoValue = repos.length ? selectedRepo : manualRepo
  const canSubmit = Boolean(repoValue.trim() && task.trim()) && !submitting
  const selectedRepoMeta = useMemo(() => repos.find(repo => repo.fullName === selectedRepo), [repos, selectedRepo])

  const submit = useCallback(async () => {
    const repo = repoValue.trim()
    const trimmedTask = task.trim()

    if (!repo || !trimmedTask) {
      return
    }

    setSubmitting(true)
    setSubmitError(null)

    try {
      const run = await createQuantcodeRun(repo, trimmedTask)
      setRuns(current => [run, ...current.filter(item => item.id !== run.id)])
      setSelectedRunId(run.id)
      setRunDetail(run)
      setTask('')
    } catch (error) {
      setSubmitError(errorMessage(error))
    } finally {
      setSubmitting(false)
    }
  }, [repoValue, task])

  const requestReview = useCallback(async () => {
    if (!activeRun) return

    setReviewBusy(true)
    setReviewMessage(null)

    try {
      await requestQuantcodePrReview(activeRun.id)
      setReviewMessage({ tone: 'success', text: 'PR review requested. Any required approval will appear in Decisions.' })
      void fetchRunDetail(activeRun.id, true)
    } catch (error) {
      setReviewMessage({ tone: 'error', text: errorMessage(error) })
    } finally {
      setReviewBusy(false)
    }
  }, [activeRun, fetchRunDetail])

  const prUrl = activeRun ? rawLink(activeRun, 'pr_url', 'prUrl') : undefined

  return (
    <section aria-label="QuantCode workspace" className="qfl-view qfl-scope">
      <div className="qfl-view-scroll">
        <div className="qfl-view-inner">
          <header className="qfl-page-head">
            <div>
              <div className="qfl-eyebrow"><Code size={13} /> QuantCode workspace</div>
              <h1 className="qfl-page-title"><span className="qfl-prism-text">&lt;/&gt;</span> Code</h1>
              <p className="qfl-page-subtitle">
                Pick a repository, describe the task and track live runs. Diffs, test summaries and PR reviews stay attached to each run.
              </p>
            </div>
            <div className="qfl-row">
              <button className="qfl-btn" disabled={runsLoading} onClick={() => void loadRuns()} type="button">
                {runsLoading ? <span className="qfl-spinner" /> : <RefreshCw size={14} />}
                Refresh runs
              </button>
            </div>
          </header>

          <div className="qfl-code-grid">
            <div style={{ display: 'flex', flexDirection: 'column', gap: 14, minWidth: 0 }}>
              <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div>
                  <h2 className="qfl-card-title">New task</h2>
                  <p className="qfl-card-sub">Runs execute securely in the background via QuantCode.</p>
                </div>

                {reposError ? (
                  <div className="qfl-alert" role="alert">
                    <AlertTriangle size={15} />
                    <div style={{ flex: 1 }}>
                      <strong>Could not load repositories.</strong> {reposError}
                    </div>
                    <button className="qfl-btn" data-variant="sm" onClick={() => void loadRepos()} type="button">
                      Retry
                    </button>
                  </div>
                ) : null}

                <label className="qfl-label">
                  Repository
                  {repos.length > 0 ? (
                    <select
                      className="qfl-select"
                      onChange={event => setSelectedRepo(event.target.value)}
                      value={selectedRepo}
                    >
                      {repos.map(repo => (
                        <option key={repo.fullName} value={repo.fullName}>
                          {repo.fullName}
                          {repo.private ? ' · private' : ''}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      className="qfl-input"
                      disabled={reposLoading}
                      onChange={event => setManualRepo(event.target.value)}
                      placeholder={reposLoading ? 'Loading repositories…' : 'owner/repo'}
                      value={manualRepo}
                    />
                  )}
                </label>
                {selectedRepoMeta ? (
                  <div className="qfl-hint">
                    {selectedRepoMeta.defaultBranch ? `Default branch: ${selectedRepoMeta.defaultBranch}` : 'Default branch not reported'}
                    {selectedRepoMeta.private ? ' · Private' : ''}
                    {selectedRepoMeta.url ? (
                      <>
                        {' · '}
                        <a href={selectedRepoMeta.url} rel="noreferrer noopener" style={{ color: 'inherit' }} target="_blank">
                          Open repo
                        </a>
                      </>
                    ) : null}
                  </div>
                ) : null}

                <label className="qfl-label">
                  Task
                  <textarea
                    className="qfl-textarea"
                    onChange={event => setTask(event.target.value)}
                    placeholder="Describe the change, bug or investigation for Code Crew…"
                    value={task}
                  />
                </label>

                {submitError ? (
                  <div className="qfl-alert" role="alert">
                    <AlertTriangle size={15} />
                    <span>{submitError}</span>
                  </div>
                ) : null}

                <button
                  className="qfl-btn"
                  data-variant="primary"
                  disabled={!canSubmit}
                  onClick={() => void submit()}
                  type="button"
                >
                  {submitting ? <Loader2 className="qfl-spin" size={15} /> : <Play size={15} />}
                  {submitting ? 'Starting run…' : 'Run task'}
                </button>
              </div>

              <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
                  <h2 className="qfl-card-title">Runs</h2>
                  <span className="qfl-badge">{runs.length}</span>
                </div>

                {runsError ? (
                  <div className="qfl-alert" role="alert" style={{ marginTop: 8 }}>
                    <AlertTriangle size={15} />
                    <div style={{ flex: 1 }}>{runsError}</div>
                    <button className="qfl-btn" data-variant="sm" onClick={() => void loadRuns()} type="button">Retry</button>
                  </div>
                ) : null}

                {runsLoading && runs.length === 0 ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingBlock: 8 }}>
                    <div className="qfl-skeleton" style={{ width: '88%' }} />
                    <div className="qfl-skeleton" style={{ width: '72%' }} />
                    <div className="qfl-skeleton" style={{ width: '80%' }} />
                  </div>
                ) : runs.length === 0 && !runsError ? (
                  <p className="qfl-hint" style={{ paddingBlock: 10 }}>No QuantCode runs yet. Start one from the task form.</p>
                ) : (
                  <div aria-label="QuantCode runs" className="qfl-run-list" role="listbox">
                    {runs.map(run => (
                      <button
                        aria-current={run.id === selectedRunId ? 'true' : undefined}
                        className="qfl-run-item"
                        key={run.id}
                        onClick={() => setSelectedRunId(run.id)}
                        role="option"
                        type="button"
                      >
                        <span className="qfl-run-item-title">{run.task || run.id}</span>
                        <span className="qfl-run-item-meta">
                          <span>{run.repo || 'Unknown repo'}</span>
                          <span className="qfl-badge" data-tone={runTone(run.status)} style={{ marginInlineStart: 'auto' }}>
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
                        <span className="qfl-badge" data-tone={runTone(activeRun.status)}>{activeRun.status}</span>
                        {activeRun.branch ? <span className="qfl-badge">branch · {activeRun.branch}</span> : null}
                        <span className="qfl-hint">{activeRun.repo}</span>
                      </div>
                      <h2 className="qfl-card-title" style={{ fontSize: 17 }}>{activeRun.task || 'QuantCode run'}</h2>
                    </div>
                    <button
                      aria-label="Refresh selected run"
                      className="qfl-icon-btn"
                      onClick={() => selectedRunId && void fetchRunDetail(selectedRunId)}
                      title="Refresh run"
                      type="button"
                    >
                      {runDetailLoading ? <span className="qfl-spinner" /> : <RefreshCw size={15} />}
                    </button>
                  </div>

                  {runDetailError ? (
                    <div className="qfl-alert" role="alert">
                      <AlertTriangle size={15} />
                      <div style={{ flex: 1 }}>{runDetailError}</div>
                      <button className="qfl-btn" data-variant="sm" onClick={() => selectedRunId && void fetchRunDetail(selectedRunId)} type="button">Retry</button>
                    </div>
                  ) : null}

                  <div className="qfl-row">
                    <button
                      className="qfl-btn"
                      data-variant="primary"
                      disabled={reviewBusy}
                      onClick={() => void requestReview()}
                      type="button"
                    >
                      {reviewBusy ? <span className="qfl-spinner" /> : <GitPullRequest size={15} />}
                      Request PR review
                    </button>
                    {activeRun.diffUrl ? (
                      <a className="qfl-btn" href={activeRun.diffUrl} rel="noreferrer noopener" target="_blank">
                        <ExternalLink size={14} /> View diff
                      </a>
                    ) : null}
                    {prUrl ? (
                      <a className="qfl-btn" href={prUrl} rel="noreferrer noopener" target="_blank">
                        <ExternalLink size={14} /> Open PR
                      </a>
                    ) : null}
                  </div>

                  {reviewMessage ? (
                    <div className="qfl-alert" data-tone={reviewMessage.tone === 'success' ? 'success' : undefined} role={reviewMessage.tone === 'error' ? 'alert' : 'status'}>
                      <span>{reviewMessage.text}</span>
                    </div>
                  ) : null}

                  {activeRun.changedFiles?.length ? (
                    <div>
                      <div className="qfl-eyebrow">Changed files</div>
                      <div className="qfl-row" style={{ gap: 6 }}>
                        {activeRun.changedFiles.map(file => (
                          <span className="qfl-file-chip" key={file}>{file}</span>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {activeRun.testSummary ? (
                    <div>
                      <div className="qfl-eyebrow">Test summary</div>
                      <pre className="qfl-pre">{activeRun.testSummary}</pre>
                    </div>
                  ) : null}

                  {activeRun.decision !== undefined && activeRun.decision !== null && activeRun.decision !== '' ? (
                    <div>
                      <div className="qfl-eyebrow">Decision</div>
                      <pre className="qfl-pre">{typeof activeRun.decision === 'string' ? activeRun.decision : JSON.stringify(activeRun.decision, null, 2)}</pre>
                    </div>
                  ) : null}

                  <div>
                    <div className="qfl-eyebrow">Logs</div>
                    {activeRun.logs ? (
                      <pre className="qfl-pre" style={{ maxBlockSize: 380 }}>{activeRun.logs}</pre>
                    ) : (
                      <p className="qfl-hint">No logs reported for this run yet.</p>
                    )}
                  </div>
                </>
              ) : (
                <div className="qfl-empty">
                  <Code size={26} />
                  <span className="qfl-empty-title">Select a run</span>
                  <span className="qfl-empty-desc">Choose a run from the list or start a new task to inspect its status, logs, diffs and tests here.</span>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
