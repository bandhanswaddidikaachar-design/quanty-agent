import { useStore } from '@nanostores/react'
import { AlertTriangle, BookOpen, Brain, FileText, Library, Plus, RefreshCw, Save } from 'lucide-react'
import { Suspense, useCallback, useEffect, useMemo, useState } from 'react'

import { getProfileSoul, updateProfileSoul } from '@/api/profiles'
import { hermesApi } from '@/api/client'
import { CodeEditor } from '@/components/chat/code-editor'
import { ArtifactsView } from '@/app/artifacts'
import { $activeGatewayProfile, $profiles } from '@/store/profile'

import { createKnowledgeNotebook, errorMessage, listKnowledgeNotebooks } from './api'
import type { KnowledgeNotebook } from './types'

type BrainTab = 'artifacts' | 'brain' | 'notebooks'
type BrainFileId = 'GOALS.md' | 'MEMORY.md' | 'SOUL.md' | 'USER.md'

interface BrainFileDef {
  id: BrainFileId
  label: string
  description: string
  kind: 'soul' | 'fs'
  relativePath?: string
}

const BRAIN_FILES: BrainFileDef[] = [
  {
    id: 'SOUL.md',
    label: 'SOUL.md',
    description: 'Quanty’s identity, tone and operating principles.',
    kind: 'soul'
  },
  {
    id: 'USER.md',
    label: 'USER.md',
    description: 'What Quanty knows about you: preferences, context and working style.',
    kind: 'fs',
    relativePath: 'memories/USER.md'
  },
  {
    id: 'MEMORY.md',
    label: 'MEMORY.md',
    description: 'Durable facts and lessons Quanty keeps across sessions.',
    kind: 'fs',
    relativePath: 'memories/MEMORY.md'
  },
  {
    id: 'GOALS.md',
    label: 'GOALS.md',
    description: 'Active goals and priorities for your assistant.',
    kind: 'fs',
    relativePath: 'memories/GOALS.md'
  }
]

function soulContent(payload: unknown): string {
  if (typeof payload === 'string') {
    return payload
  }

  const record = payload && typeof payload === 'object' ? (payload as Record<string, unknown>) : {}

  for (const key of ['content', 'soul', 'text', 'markdown']) {
    if (typeof record[key] === 'string') {
      return record[key] as string
    }
  }

  return ''
}

function readTextContent(payload: unknown): string {
  if (typeof payload === 'string') {
    return payload
  }

  const record = payload && typeof payload === 'object' ? (payload as Record<string, unknown>) : {}

  for (const key of ['text', 'content', 'data']) {
    if (typeof record[key] === 'string') {
      return record[key] as string
    }
  }

  return ''
}

function looksMissing(error: unknown): boolean {
  const message = errorMessage(error).toLowerCase()

  return (
    message.includes('not found') ||
    message.includes('no such file') ||
    message.includes('does not exist') ||
    message.includes('enoent') ||
    message.includes('404')
  )
}

function formatWhen(value?: string): string {
  if (!value) return ''

  const parsed = Date.parse(value)

  if (!Number.isFinite(parsed)) return value

  return new Date(parsed).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

function BrainEditor({ activeFile }: { activeFile: BrainFileDef }) {
  const activeProfile = useStore($activeGatewayProfile)
  const profiles = useStore($profiles)
  const profileRecord = useMemo(
    () => profiles.find(profile => profile.name === activeProfile) ?? profiles.find(profile => profile.is_default) ?? null,
    [profiles, activeProfile]
  )
  const profileName = profileRecord?.name ?? activeProfile ?? 'default'

  const [content, setContent] = useState('')
  const [original, setOriginal] = useState('')
  const [loadedPath, setLoadedPath] = useState('')
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [saveMessage, setSaveMessage] = useState<{ tone: 'error' | 'success'; text: string } | null>(null)
  const [revision, setRevision] = useState(0)
  const [missing, setMissing] = useState(false)

  const fullPath =
    activeFile.kind === 'fs' && activeFile.relativePath && profileRecord?.path
      ? `${profileRecord.path.replace(/[\\/]+$/, '')}/${activeFile.relativePath}`
      : ''

  const load = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    setSaveMessage(null)
    setMissing(false)

    try {
      let text = ''

      if (activeFile.kind === 'soul') {
        const payload = await getProfileSoul(profileName)
        text = soulContent(payload)
        setLoadedPath(`profiles/${profileName}/SOUL.md`)
      } else {
        if (!fullPath) {
          throw new Error(
            `Could not resolve the profile workspace path for "${profileName}". Open Settings → Profiles to confirm the profile is available.`
          )
        }

        try {
          const payload = await hermesApi<unknown>({
            path: `/api/fs/read-text?path=${encodeURIComponent(fullPath)}`,
            profile: profileName
          })
          text = readTextContent(payload)
          setLoadedPath(fullPath)
        } catch (error) {
          if (looksMissing(error)) {
            text = ''
            setMissing(true)
            setLoadedPath(fullPath)
          } else {
            throw error
          }
        }
      }

      setContent(text)
      setOriginal(text)
      setRevision(current => current + 1)
    } catch (error) {
      setLoadError(errorMessage(error))
    } finally {
      setLoading(false)
    }
  }, [activeFile.kind, fullPath, profileName])

  useEffect(() => {
    void load()
  }, [load])

  const dirty = content !== original

  const save = useCallback(async () => {
    if (saving || loading) return

    setSaving(true)
    setSaveMessage(null)

    try {
      if (activeFile.kind === 'soul') {
        const result = await updateProfileSoul(profileName, content)

        if (result && result.ok === false) {
          throw new Error('The backend rejected the SOUL.md update.')
        }
      } else {
        if (!fullPath) {
          throw new Error('No profile workspace path is available for this file.')
        }

        await hermesApi<unknown>({
          path: '/api/fs/write-text',
          method: 'POST',
          profile: profileName,
          body: { path: fullPath, content }
        })
      }

      setOriginal(content)
      setMissing(false)
      setSaveMessage({ tone: 'success', text: `${activeFile.id} saved.` })
    } catch (error) {
      setSaveMessage({ tone: 'error', text: errorMessage(error) })
    } finally {
      setSaving(false)
    }
  }, [activeFile.id, activeFile.kind, content, fullPath, loading, profileName, saving])

  return (
    <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
      <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
        <div style={{ minWidth: 0 }}>
          <h2 className="qfl-card-title">
            {activeFile.label}
            {missing ? <span className="qfl-badge" style={{ marginInlineStart: 8 }}>new file</span> : null}
          </h2>
          <p className="qfl-card-sub">{activeFile.description}</p>
        </div>
        <div className="qfl-row">
          <button className="qfl-btn" data-variant="ghost" disabled={loading || saving} onClick={() => void load()} type="button">
            {loading ? <span className="qfl-spinner" /> : <RefreshCw size={14} />}
            Reload
          </button>
          <button
            className="qfl-btn"
            data-variant="primary"
            disabled={!dirty || saving || loading}
            onClick={() => void save()}
            type="button"
          >
            {saving ? <span className="qfl-spinner" /> : <Save size={14} />}
            Save
          </button>
        </div>
      </div>

      {loadedPath ? <div className="qfl-hint qfl-mono">{loadedPath}</div> : null}

      {loadError ? (
        <div className="qfl-alert" role="alert">
          <AlertTriangle size={15} />
          <div style={{ flex: 1 }}>{loadError}</div>
          <button className="qfl-btn" data-variant="sm" onClick={() => void load()} type="button">Retry</button>
        </div>
      ) : null}

      {saveMessage ? (
        <div
          className="qfl-alert"
          data-tone={saveMessage.tone === 'success' ? 'success' : undefined}
          role={saveMessage.tone === 'error' ? 'alert' : 'status'}
        >
          <span>{saveMessage.text}</span>
        </div>
      ) : null}

      {loading ? (
        <div aria-busy="true" style={{ display: 'flex', flexDirection: 'column', gap: 10, padding: 6 }}>
          <div className="qfl-skeleton" style={{ width: '45%' }} />
          <div className="qfl-skeleton" style={{ width: '92%' }} />
          <div className="qfl-skeleton" style={{ width: '84%' }} />
          <div className="qfl-skeleton" style={{ width: '70%' }} />
        </div>
      ) : loadError ? null : (
        <div className="qfl-editor-shell">
          <CodeEditor
            className="qfl-editor-code"
            filePath={activeFile.id}
            framed={false}
            initialValue={content}
            key={`${activeFile.id}:${revision}`}
            onChange={value => setContent(value)}
          />
        </div>
      )}
    </div>
  )
}

function NotebooksPanel() {
  const [notebooks, setNotebooks] = useState<KnowledgeNotebook[]>([])
  const [base, setBase] = useState<'ai' | 'same-origin'>('same-origin')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [title, setTitle] = useState('')
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)

    try {
      const result = await listKnowledgeNotebooks()
      setNotebooks(result.notebooks)
      setBase(result.base)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const create = useCallback(async () => {
    const trimmed = title.trim()

    if (!trimmed) return

    setCreating(true)
    setCreateError(null)

    try {
      const created = await createKnowledgeNotebook(base, trimmed)

      if (created) {
        setNotebooks(current => [created, ...current])
      } else {
        await load()
      }

      setTitle('')
    } catch (err) {
      setCreateError(errorMessage(err))
    } finally {
      setCreating(false)
    }
  }, [base, load, title])

  const connectionRequired = error && /401|403|sign in|unauthor|not found|unavailable|network/i.test(error)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
          <div>
            <h2 className="qfl-card-title">Knowledge notebooks</h2>
            <p className="qfl-card-sub">
              {base === 'ai' ? 'Connected to ai.quantrinity.in/v1/knowledge' : 'Connected to the Quantrinity ecosystem plugin'}
            </p>
          </div>
          <button className="qfl-btn" data-variant="ghost" disabled={loading} onClick={() => void load()} type="button">
            {loading ? <span className="qfl-spinner" /> : <RefreshCw size={14} />}
            Refresh
          </button>
        </div>

        <div className="qfl-row" style={{ alignItems: 'flex-end' }}>
          <label className="qfl-label" style={{ flex: '1 1 220px' }}>
            New notebook
            <input
              className="qfl-input"
              onChange={event => setTitle(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter') void create()
              }}
              placeholder="Notebook title"
              value={title}
            />
          </label>
          <button className="qfl-btn" data-variant="primary" disabled={creating || !title.trim()} onClick={() => void create()} type="button">
            {creating ? <span className="qfl-spinner" /> : <Plus size={14} />}
            Create notebook
          </button>
        </div>

        {createError ? (
          <div className="qfl-alert" role="alert">
            <AlertTriangle size={15} />
            <span>{createError}</span>
          </div>
        ) : null}
      </div>

      {error ? (
        <div className="qfl-alert" role="alert">
          <AlertTriangle size={16} />
          <div style={{ flex: 1 }}>
            <strong>{connectionRequired ? 'Knowledge service unavailable.' : 'Could not load notebooks.'}</strong> {error}
          </div>
          <button className="qfl-btn" data-variant="sm" onClick={() => void load()} type="button">Retry</button>
        </div>
      ) : null}

      {loading && notebooks.length === 0 ? (
        <div className="qfl-grid" aria-busy="true">
          {[0, 1, 2].map(index => (
            <div className="qfl-card" key={index}>
              <div className="qfl-skeleton" style={{ width: '65%', marginBottom: 10 }} />
              <div className="qfl-skeleton" style={{ width: '90%' }} />
            </div>
          ))}
        </div>
      ) : notebooks.length === 0 && !error ? (
        <div className="qfl-empty">
          <BookOpen size={26} />
          <span className="qfl-empty-title">No notebooks yet</span>
          <span className="qfl-empty-desc">Create a notebook to organise knowledge pages from Quanty and the Quantrinity apps.</span>
        </div>
      ) : (
        <div className="qfl-grid">
          {notebooks.map(notebook => (
            <article className="qfl-notebook" key={notebook.id}>
              <div style={{ minWidth: 0 }}>
                <div className="qfl-card-title" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{notebook.title}</div>
                {notebook.description ? <p className="qfl-card-sub">{notebook.description}</p> : null}
                <div className="qfl-hint" style={{ marginTop: 6 }}>
                  {notebook.pageCount !== undefined ? `${notebook.pageCount} pages · ` : ''}
                  {formatWhen(notebook.updatedAt ?? notebook.createdAt) || 'Ready'}
                </div>
              </div>
              <BookOpen size={18} />
            </article>
          ))}
        </div>
      )}
    </div>
  )
}

export function BrainLibraryView() {
  const [tab, setTab] = useState<BrainTab>('brain')
  const [activeFileId, setActiveFileId] = useState<BrainFileId>('SOUL.md')
  const activeFile = BRAIN_FILES.find(file => file.id === activeFileId) ?? BRAIN_FILES[0]

  return (
    <section aria-label="Brain and Library" className="qfl-view qfl-scope">
      <div className="qfl-view-scroll">
        <div className="qfl-view-inner">
          <header className="qfl-page-head">
            <div>
              <div className="qfl-eyebrow"><Brain size={13} /> Brain &amp; Library</div>
              <h1 className="qfl-page-title">Brain &amp; Library</h1>
              <p className="qfl-page-subtitle">
                Edit Quanty’s living markdown brain, organise knowledge notebooks, and browse everything your assistant has created.
              </p>
            </div>
          </header>

          <div className="qfl-tabs" role="tablist" aria-label="Brain and Library sections">
            <button aria-selected={tab === 'brain'} className="qfl-tab" onClick={() => setTab('brain')} role="tab" type="button">
              <Brain size={14} /> Brain files
            </button>
            <button aria-selected={tab === 'notebooks'} className="qfl-tab" onClick={() => setTab('notebooks')} role="tab" type="button">
              <BookOpen size={14} /> Notebooks
            </button>
            <button aria-selected={tab === 'artifacts'} className="qfl-tab" onClick={() => setTab('artifacts')} role="tab" type="button">
              <Library size={14} /> Artifacts
            </button>
          </div>

          {tab === 'brain' ? (
            <div className="qfl-split">
              <nav aria-label="Brain files" className="qfl-card qfl-file-tabs" role="tablist">
                {BRAIN_FILES.map(file => (
                  <button
                    aria-selected={file.id === activeFileId}
                    className="qfl-file-tab"
                    key={file.id}
                    onClick={() => setActiveFileId(file.id)}
                    role="tab"
                    type="button"
                  >
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                      <FileText size={14} />
                      {file.label}
                    </span>
                  </button>
                ))}
              </nav>
              <BrainEditor activeFile={activeFile} key={activeFile.id} />
            </div>
          ) : null}

          {tab === 'notebooks' ? <NotebooksPanel /> : null}

          {tab === 'artifacts' ? (
            <div className="qfl-artifacts-embed">
              <Suspense fallback={<div style={{ padding: 20 }} className="qfl-hint">Loading artifacts…</div>}>
                <ArtifactsView />
              </Suspense>
            </div>
          ) : null}
        </div>
      </div>
    </section>
  )
}
