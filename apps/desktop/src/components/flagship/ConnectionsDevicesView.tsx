import { AlertTriangle, Check, ExternalLink, Link2, QrCode, RefreshCw, Save, ShieldCheck, Smartphone } from 'lucide-react'
import { Suspense, useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router'

import { CapabilitiesView } from '@/app/capabilities'

import {
  createPairingCode,
  errorMessage,
  listDeviceAudit,
  listEcosystemConnectionApps,
  listPairedDevices,
  updateDevicePolicy
} from './api'
import type { AuditEntry, EcosystemApp, PairedDevice, PairingCode } from './types'

interface CanonicalApp {
  id: string
  names: string[]
  name: string
  tagline: string
  glyph: string
  accent: string
}

const CANONICAL_APPS: CanonicalApp[] = [
  { id: 'quantmail', names: ['quantmail', 'quant-mail'], name: 'QuantMail', tagline: 'Mail & Calendar', glyph: 'QM', accent: '#22d3ee' },
  { id: 'quantgit', names: ['quantgit', 'quant-git', 'quantcode', 'quant-code', 'quantgitquantcode'], name: 'QuantGit & QuantCode', tagline: 'Repositories & QuantCode', glyph: 'QG', accent: '#8b7cff' },
  { id: 'quantcooks', names: ['quantcooks', 'quant-cooks'], name: 'QuantCooks', tagline: 'AI Video & Creative Studio', glyph: 'QC', accent: '#f472b6' },
  { id: 'quantzing', names: ['quantzing', 'quant-zing'], name: 'QuantZing', tagline: 'Social & Short Video Feed', glyph: 'QZ', accent: '#2ee6a6' },
  { id: 'quanty', names: ['quanty'], name: 'Quanty', tagline: 'Your AI workspace', glyph: 'Q', accent: '#ffb648' }
]

function normalizeKey(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]/g, '')
}

function findApp(apps: EcosystemApp[], canonical: CanonicalApp): EcosystemApp | undefined {
  const wanted = new Set([canonical.id, ...canonical.names].map(normalizeKey))

  return apps.find(app => {
    const idKey = normalizeKey(app.id)
    const nameKey = normalizeKey(app.name)
    return wanted.has(idKey) || wanted.has(nameKey) || [...wanted].some(key => key.length > 4 && (idKey.includes(key) || nameKey.includes(key)))
  })
}

function healthLabel(health: EcosystemApp['health'], raw?: string): { label: string; tone: 'accent' | 'danger' | 'success' | 'warn' } {
  if (health === 'online') return { label: 'Online', tone: 'success' }
  if (health === 'degraded') return { label: 'Degraded', tone: 'warn' }
  if (health === 'offline') return { label: 'Offline', tone: 'danger' }
  return { label: raw ? raw : 'Not reported', tone: 'accent' }
}

function ssoView(app: EcosystemApp | undefined): { label: string; tone: 'accent' | 'danger' | 'success' | 'warn' } {
  const sso = app?.sso

  if (!sso) {
    return { label: 'SSO status unavailable', tone: 'accent' }
  }

  if (sso.linked === true) {
    return { label: sso.status ? `SSO · ${sso.status}` : 'SSO linked', tone: 'success' }
  }

  if (sso.linked === false) {
    return { label: sso.status ? `SSO · ${sso.status}` : 'SSO not linked', tone: 'warn' }
  }

  return { label: sso.status ? `SSO · ${sso.status}` : 'SSO status unavailable', tone: 'accent' }
}

function formatWhen(value?: string): string {
  if (!value) return '—'

  const parsed = Date.parse(value)

  if (!Number.isFinite(parsed)) return value

  return new Date(parsed).toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
}

function splitPackages(value: string): string[] {
  return [...new Set(value.split(/[\n,]+/).map(item => item.trim()).filter(Boolean))]
}

function PairedDevicesSection() {
  const [devices, setDevices] = useState<PairedDevice[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [pairing, setPairing] = useState<PairingCode | null>(null)
  const [pairingBusy, setPairingBusy] = useState(false)
  const [pairingError, setPairingError] = useState<string | null>(null)
  const [qrDataUrl, setQrDataUrl] = useState<string | null>(null)
  const [issuedAt, setIssuedAt] = useState<number | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [savingId, setSavingId] = useState<string | null>(null)
  const [policyMessages, setPolicyMessages] = useState<Record<string, { tone: 'error' | 'success'; text: string }>>({})

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)

    try {
      const list = await listPairedDevices()
      setDevices(list)
      setDrafts(Object.fromEntries(list.map(device => [device.id, device.allowedPackages.join('\n')])))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    if (!pairing?.expiresIn) return
    const timer = window.setInterval(() => setNow(Date.now()), 1_000)
    return () => window.clearInterval(timer)
  }, [pairing])

  const generatePairing = useCallback(async () => {
    setPairingBusy(true)
    setPairingError(null)
    setQrDataUrl(null)

    try {
      const code = await createPairingCode()
      setPairing(code)
      setIssuedAt(Date.now())
      setNow(Date.now())

      try {
        const QRCode = await import('qrcode')
        const dataUrl = await QRCode.toDataURL(code.uri, { errorCorrectionLevel: 'M', margin: 1, width: 360 })
        setQrDataUrl(dataUrl)
      } catch (qrError) {
        setPairingError(`Pairing code generated, but the QR image could not be rendered: ${errorMessage(qrError)}`)
      }
    } catch (err) {
      setPairingError(errorMessage(err))
    } finally {
      setPairingBusy(false)
    }
  }, [])

  const savePolicy = useCallback(
    async (device: PairedDevice) => {
      setSavingId(device.id)
      setPolicyMessages(current => {
        const next = { ...current }
        delete next[device.id]
        return next
      })

      try {
        const packages = splitPackages(drafts[device.id] ?? '')
        await updateDevicePolicy(device.id, packages)
        setDevices(current => current.map(item => (item.id === device.id ? { ...item, allowedPackages: packages } : item)))
        setPolicyMessages(current => ({ ...current, [device.id]: { tone: 'success', text: 'Policy saved.' } }))
      } catch (err) {
        setPolicyMessages(current => ({ ...current, [device.id]: { tone: 'error', text: errorMessage(err) } }))
      } finally {
        setSavingId(null)
      }
    },
    [drafts]
  )

  const remaining = pairing?.expiresIn && issuedAt ? Math.max(0, pairing.expiresIn - Math.floor((now - issuedAt) / 1000)) : null
  const expired = remaining !== null && remaining <= 0

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
          <div>
            <h2 className="qfl-card-title">Paired devices</h2>
            <p className="qfl-card-sub">Pair Android, iOS and desktop companions to control them with Quanty.</p>
          </div>
          <div className="qfl-row">
            <button className="qfl-btn" disabled={loading} onClick={() => void load()} type="button">
              {loading ? <span className="qfl-spinner" /> : <RefreshCw size={14} />}
              Refresh devices
            </button>
            <button className="qfl-btn" data-variant="primary" disabled={pairingBusy} onClick={() => void generatePairing()} type="button">
              {pairingBusy ? <span className="qfl-spinner" /> : <QrCode size={15} />}
              Pair a device
            </button>
          </div>
        </div>

        {pairingError ? (
          <div className="qfl-alert" role="alert">
            <AlertTriangle size={15} />
            <span>{pairingError}</span>
          </div>
        ) : null}

        {pairing ? (
          <div className="qfl-qr-panel">
            <div className="qfl-qr-box">
              {qrDataUrl ? (
                <img alt="Quanty pairing QR code" src={qrDataUrl} />
              ) : (
                <QrCode size={76} style={{ color: '#0b1020' }} />
              )}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, minWidth: 0, flex: '1 1 220px' }}>
              <div className="qfl-eyebrow" style={{ margin: 0 }}>Scan with the Quanty mobile app</div>
              <div className="qfl-mono" style={{ fontSize: 22, fontWeight: 700, letterSpacing: '0.14em' }}>{pairing.code}</div>
              <div className="qfl-mono" style={{ color: 'var(--qfl-faint)', overflowWrap: 'anywhere' }}>{pairing.uri}</div>
              {remaining !== null ? (
                <div className="qfl-badge" data-tone={expired ? 'danger' : 'info'} style={{ alignSelf: 'flex-start' }}>
                  {expired ? 'Code expired — generate a new one' : `Expires in ${remaining}s`}
                </div>
              ) : null}
              <button className="qfl-btn" data-variant="ghost" onClick={() => void generatePairing()} type="button">
                New code
              </button>
            </div>
          </div>
        ) : null}

        {error ? (
          <div className="qfl-alert" role="alert">
            <AlertTriangle size={15} />
            <div style={{ flex: 1 }}>{error}</div>
            <button className="qfl-btn" data-variant="sm" onClick={() => void load()} type="button">Retry</button>
          </div>
        ) : null}

        {loading && devices.length === 0 ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }} aria-busy="true">
            <div className="qfl-skeleton" style={{ width: '60%' }} />
            <div className="qfl-skeleton" style={{ width: '42%' }} />
          </div>
        ) : devices.length === 0 && !error ? (
          <div className="qfl-empty">
            <Smartphone size={24} />
            <span className="qfl-empty-title">No paired devices</span>
            <span className="qfl-empty-desc">Generate a pairing code and scan it from the Quanty mobile app to add a device.</span>
          </div>
        ) : (
          <div className="qfl-grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(min(100%, 320px), 1fr))' }}>
            {devices.map(device => (
              <article className="qfl-device" key={device.id}>
                <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
                  <div style={{ minWidth: 0 }}>
                    <div className="qfl-card-title" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{device.name}</div>
                    <div className="qfl-hint">Last seen {formatWhen(device.lastSeen)}</div>
                  </div>
                  <div className="qfl-tier-row">
                    <span className="qfl-badge">{device.platform}</span>
                    <span className="qfl-badge" data-tone={device.online === true ? 'success' : device.online === false ? 'danger' : undefined}>
                      {device.online === true ? 'Online' : device.online === false ? 'Offline' : device.status ?? 'Unknown'}
                    </span>
                  </div>
                </div>

                <div className="qfl-device-cols">
                  <div>
                    <div className="qfl-device-col-label">Accessibility</div>
                    <div className="qfl-row" style={{ gap: 5 }}>
                      <ShieldCheck size={13} />
                      <span>{device.accessibility ?? 'Not reported'}</span>
                    </div>
                  </div>
                  <div>
                    <div className="qfl-device-col-label">Ink Overlay</div>
                    <span>{device.inkOverlay ?? 'Not reported'}</span>
                  </div>
                  <div>
                    <div className="qfl-device-col-label">Device ID</div>
                    <span className="qfl-mono" style={{ overflowWrap: 'anywhere' }}>{device.id}</span>
                  </div>
                </div>

                <label className="qfl-label">
                  Allowed packages
                  <textarea
                    className="qfl-textarea"
                    onChange={event => setDrafts(current => ({ ...current, [device.id]: event.target.value }))}
                    placeholder="com.example.app, one per line"
                    style={{ minBlockSize: 70 }}
                    value={drafts[device.id] ?? ''}
                  />
                </label>
                <div className="qfl-row">
                  <button
                    className="qfl-btn"
                    disabled={savingId === device.id || splitPackages(drafts[device.id] ?? '').join('\n') === device.allowedPackages.join('\n')}
                    onClick={() => void savePolicy(device)}
                    type="button"
                  >
                    {savingId === device.id ? <span className="qfl-spinner" /> : <Save size={14} />}
                    Save policy
                  </button>
                  <span className="qfl-hint">{splitPackages(drafts[device.id] ?? '').length} packages</span>
                </div>
                {policyMessages[device.id] ? (
                  <div
                    className="qfl-alert"
                    data-tone={policyMessages[device.id].tone === 'success' ? 'success' : undefined}
                    role={policyMessages[device.id].tone === 'error' ? 'alert' : 'status'}
                  >
                    <span>{policyMessages[device.id].text}</span>
                  </div>
                ) : null}
              </article>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function AuditSection() {
  const [entries, setEntries] = useState<AuditEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)

    try {
      setEntries(await listDeviceAudit())
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  return (
    <div className="qfl-card" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
        <div>
          <h2 className="qfl-card-title">Device audit log</h2>
          <p className="qfl-card-sub">Every control action sent to a paired device is recorded here.</p>
        </div>
        <button className="qfl-btn" disabled={loading} onClick={() => void load()} type="button">
          {loading ? <span className="qfl-spinner" /> : <RefreshCw size={14} />}
          Refresh
        </button>
      </div>

      {error ? (
        <div className="qfl-alert" role="alert">
          <AlertTriangle size={15} />
          <div style={{ flex: 1 }}>{error}</div>
          <button className="qfl-btn" data-variant="sm" onClick={() => void load()} type="button">Retry</button>
        </div>
      ) : null}

      {loading && entries.length === 0 ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }} aria-busy="true">
          <div className="qfl-skeleton" style={{ width: '80%' }} />
          <div className="qfl-skeleton" style={{ width: '64%' }} />
        </div>
      ) : entries.length === 0 && !error ? (
        <p className="qfl-hint">No device audit entries yet.</p>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxBlockSize: 360, overflowY: 'auto' }}>
          {entries.map(entry => (
            <div className="qfl-audit-row" key={entry.id}>
              <span className="qfl-mono" style={{ color: 'var(--qfl-faint)' }}>{formatWhen(entry.timestamp)}</span>
              <span style={{ overflowWrap: 'anywhere' }}>{entry.device ?? entry.deviceId ?? '—'}</span>
              <span>
                <span className="qfl-badge" style={{ marginInlineEnd: 6 }}>{entry.action}</span>
                {entry.detail ?? ''}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export function ConnectionsDevicesView() {
  const navigate = useNavigate()
  const [apps, setApps] = useState<EcosystemApp[]>([])
  const [appsLoading, setAppsLoading] = useState(true)
  const [appsError, setAppsError] = useState<string | null>(null)
  const [showConnectors, setShowConnectors] = useState(true)

  const loadApps = useCallback(async () => {
    setAppsLoading(true)
    setAppsError(null)

    try {
      setApps(await listEcosystemConnectionApps())
    } catch (err) {
      setAppsError(errorMessage(err))
    } finally {
      setAppsLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadApps()
  }, [loadApps])

  const extraApps = useMemo(() => {
    const canonical = new Set(CANONICAL_APPS.map(app => app.id))
    return apps.filter(app => {
      const match = CANONICAL_APPS.find(item => findApp([app], item))
      return !match || (match && !canonical.has(match.id))
    })
  }, [apps])

  return (
    <section aria-label="Connections and Devices" className="qfl-view qfl-scope">
      <div className="qfl-view-scroll">
        <div className="qfl-view-inner">
          <header className="qfl-page-head">
            <div>
              <div className="qfl-eyebrow"><Link2 size={13} /> Connections &amp; Devices</div>
              <h1 className="qfl-page-title">Connections &amp; Devices</h1>
              <p className="qfl-page-subtitle">
                The Quantrinity ecosystem first — live health and QuantID SSO for every app, paired phones and desktops, then external tools and MCP servers.
              </p>
            </div>
            <div className="qfl-row">
              <button className="qfl-btn" data-variant="primary" onClick={() => navigate('/code')} type="button">
                Open QuantCode
              </button>
              <button className="qfl-btn" disabled={appsLoading} onClick={() => void loadApps()} type="button">
                {appsLoading ? <span className="qfl-spinner" /> : <RefreshCw size={14} />}
                Probe apps
              </button>
            </div>
          </header>

          {/* QUANTRINITY ECOSYSTEM FIRST */}
          <section aria-label="Quantrinity apps" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
              <div>
                <div className="qfl-eyebrow" style={{ margin: 0 }}>Quantrinity ecosystem</div>
                <h2 className="qfl-card-title" style={{ fontSize: 17 }}>Quantrinity Apps</h2>
              </div>
              {appsLoading ? <span className="qfl-hint"><span className="qfl-spinner" /> Probing…</span> : null}
            </div>

            {appsError ? (
              <div className="qfl-alert" role="alert">
                <AlertTriangle size={16} />
                <div style={{ flex: 1 }}>
                  <strong>Ecosystem probe failed.</strong> {appsError}
                </div>
                <button className="qfl-btn" data-variant="sm" onClick={() => void loadApps()} type="button">Retry</button>
              </div>
            ) : null}

            <div className="qfl-grid">
              {CANONICAL_APPS.map(canonical => {
                const app = findApp(apps, canonical)
                const health = app ? healthLabel(app.health, app.healthRaw) : { label: appsLoading ? 'Probing…' : 'Not reported', tone: 'accent' as const }
                const sso = ssoView(app)
                const url = app?.url ?? app?.sso?.loginUrl

                return (
                  <article className="qfl-app-card" key={canonical.id}>
                    <div className="qfl-app-head">
                      <span aria-hidden="true" className="qfl-app-mark" style={{ background: `linear-gradient(135deg, ${canonical.accent}, #8b7cff)` }}>
                        {canonical.glyph}
                      </span>
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div className="qfl-app-name">{canonical.name}</div>
                        <div className="qfl-app-tagline">{canonical.tagline}</div>
                      </div>
                    </div>
                    <div className="qfl-tier-row">
                      <span className="qfl-badge" data-tone={health.tone}>
                        <span className="qfl-dot" data-health={app?.health ?? 'unknown'} style={{ inlineSize: 6, blockSize: 6, flexBasis: 6 }} />
                        {health.label}
                      </span>
                      {app?.latencyMs !== undefined ? (
                        <span className="qfl-badge">{Math.round(app.latencyMs)} ms</span>
                      ) : null}
                      <span className="qfl-badge" data-tone={sso.tone}>
                        <ShieldCheck size={11} /> {sso.label}
                      </span>
                    </div>
                    {app?.sso?.scopes?.length ? (
                      <div className="qfl-hint">Scopes: {app.sso.scopes.join(', ')}</div>
                    ) : null}
                    <div className="qfl-row" style={{ marginTop: 'auto' }}>
                      {url ? (
                        <a className="qfl-btn" data-variant="sm" href={url} rel="noreferrer noopener" target="_blank">
                          <ExternalLink size={13} /> Open
                        </a>
                      ) : (
                        <span className="qfl-hint">No URL reported</span>
                      )}
                      {app?.sso?.loginUrl ? (
                        <a className="qfl-btn" data-variant="sm" data-variant-ghost="true" href={app.sso.loginUrl} rel="noreferrer noopener" target="_blank" style={{ background: 'transparent' }}>
                          <Check size={13} /> QuantID SSO
                        </a>
                      ) : null}
                    </div>
                  </article>
                )
              })}
              {extraApps.map(app => {
                const health = healthLabel(app.health, app.healthRaw)
                const sso = ssoView(app)

                return (
                  <article className="qfl-app-card" key={`extra:${app.id}`}>
                    <div className="qfl-app-head">
                      <span aria-hidden="true" className="qfl-app-mark">{app.name.slice(0, 2).toUpperCase()}</span>
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div className="qfl-app-name">{app.name}</div>
                        <div className="qfl-app-tagline">{app.tagline || 'Quantrinity app'}</div>
                      </div>
                    </div>
                    <div className="qfl-tier-row">
                      <span className="qfl-badge" data-tone={health.tone}>{health.label}</span>
                      <span className="qfl-badge" data-tone={sso.tone}>{sso.label}</span>
                    </div>
                    {app.url ? (
                      <a className="qfl-btn" data-variant="sm" href={app.url} rel="noreferrer noopener" target="_blank" style={{ alignSelf: 'flex-start' }}>
                        <ExternalLink size={13} /> Open
                      </a>
                    ) : null}
                  </article>
                )
              })}
            </div>
          </section>

          <PairedDevicesSection />
          <AuditSection />

          <section aria-label="External integrations" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="qfl-row" style={{ justifyContent: 'space-between' }}>
              <div>
                <div className="qfl-eyebrow" style={{ margin: 0 }}>External integrations</div>
                <h2 className="qfl-card-title" style={{ fontSize: 17 }}>Google, Cloudflare, Vercel, Supabase, Notion &amp; Custom MCP</h2>
                <p className="qfl-card-sub">Backed by mcpd — manage connectors, credentials and MCP servers in the existing Quanty connectors workspace.</p>
              </div>
              <button className="qfl-btn" data-variant="ghost" onClick={() => setShowConnectors(open => !open)} type="button">
                {showConnectors ? 'Hide connectors' : 'Show connectors'}
              </button>
            </div>
            {showConnectors ? (
              <div className="qfl-connectors-embed">
                <Suspense fallback={<div style={{ padding: 20 }} className="qfl-hint">Loading connectors…</div>}>
                  <CapabilitiesView embedded fixedMode="connectors" surface="connections" />
                </Suspense>
              </div>
            ) : null}
          </section>
        </div>
      </div>
    </section>
  )
}
