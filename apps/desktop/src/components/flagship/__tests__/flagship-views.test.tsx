import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CodeView } from '../CodeView'
import { ConnectionsDevicesView } from '../ConnectionsDevicesView'
import { DecisionCardItem } from '../DecisionsView'
import { $decisions, $decisionsError, $decisionsFetchedAt, $decisionsLoading, $decisionsWarning } from '../store'
import type { DecisionItem } from '../types'

vi.mock('@/app/capabilities', () => ({
  CapabilitiesView: (props: { embedded?: boolean; fixedMode?: string; surface?: string }) => (
    <div
      data-embedded={String(Boolean(props.embedded))}
      data-fixed-mode={props.fixedMode ?? ''}
      data-surface={props.surface ?? ''}
      data-testid="external-connectors-embed"
    >
      External connectors
    </div>
  )
}))

interface FetchCall {
  url: string
  method: string
  body: unknown
  credentials?: RequestCredentials
}

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' }
  })
}

function installFetch(handler: (call: FetchCall) => Response | undefined) {
  const calls: FetchCall[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const method = (init?.method ?? 'GET').toUpperCase()
    let body: unknown

    if (typeof init?.body === 'string' && init.body) {
      try {
        body = JSON.parse(init.body)
      } catch {
        body = init.body
      }
    }

    const call: FetchCall = { url, method, body, credentials: init?.credentials }
    calls.push(call)

    const response = handler(call)

    if (response) {
      return response
    }

    if (method === 'GET' && /\/approvals$/.test(url)) {
      return jsonResponse({ approvals: [] })
    }

    return jsonResponse({ ok: true })
  })

  vi.stubGlobal('fetch', fetchMock)

  return { calls, fetchMock }
}

function decisionItem(plugin: DecisionItem['plugin'], id: string): DecisionItem {
  return {
    source: plugin,
    plugin,
    id,
    title: 'Ship the change',
    summary: 'Apply the prepared patch',
    risk: 'medium',
    kind: 'approval',
    status: 'pending',
    evidence: { links: [] },
    raw: {}
  }
}

beforeEach(() => {
  $decisions.set([])
  $decisionsLoading.set(false)
  $decisionsError.set(null)
  $decisionsWarning.set(null)
  $decisionsFetchedAt.set(null)
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('DecisionCardItem actions', () => {
  it('approves a quantcode-bridge card through the plugin endpoint', async () => {
    const { calls } = installFetch(() => undefined)

    render(<DecisionCardItem item={decisionItem('quantcode-bridge', 'apr-1')} />)
    fireEvent.click(screen.getByRole('button', { name: /Approve/ }))

    const expected = '/api/plugins/quantcode-bridge/approvals/apr-1/approve'
    await waitFor(() => {
      expect(calls.some(call => call.method === 'POST' && call.url === expected)).toBe(true)
    })
    const post = calls.find(call => call.method === 'POST' && call.url === expected)
    expect(post?.url).toBe(expected)
  })

  it('rejects a quantos-ecosystem card through the plugin endpoint', async () => {
    const { calls } = installFetch(() => undefined)

    render(<DecisionCardItem item={decisionItem('quantos-ecosystem', 'apr-2')} />)
    fireEvent.click(screen.getByRole('button', { name: /Reject/ }))

    const expected = '/api/plugins/quantos-ecosystem/approvals/apr-2/reject'
    await waitFor(() => {
      expect(calls.some(call => call.method === 'POST' && call.url === expected)).toBe(true)
    })
    const post = calls.find(call => call.method === 'POST' && call.url === expected)
    expect(post?.url).toBe(expected)
  })

  it('steers a card with a JSON {instruction} body', async () => {
    const { calls } = installFetch(() => undefined)

    render(<DecisionCardItem item={decisionItem('quantos-ecosystem', 'apr-3')} />)
    fireEvent.click(screen.getByRole('button', { name: 'Steer' }))

    const box = screen.getByRole('textbox', { name: /Steer Ship the change/ })
    fireEvent.change(box, { target: { value: 'Add regression tests first' } })
    fireEvent.click(screen.getByRole('button', { name: /Send steer/ }))

    const expected = '/api/plugins/quantos-ecosystem/approvals/apr-3/steer'
    await waitFor(() => {
      expect(calls.some(call => call.method === 'POST' && call.url === expected)).toBe(true)
    })
    const post = calls.find(call => call.method === 'POST' && call.url === expected)
    expect(post?.body).toEqual({ instruction: 'Add regression tests first' })
  })

  it('shows an error state when the approval endpoint responds non-2xx', async () => {
    installFetch(call => {
      if (call.method === 'POST' && call.url.includes('/approvals/apr-err/approve')) {
        return jsonResponse({ detail: 'Approval already resolved' }, 409)
      }

      return undefined
    })

    render(<DecisionCardItem item={decisionItem('quantcode-bridge', 'apr-err')} />)
    fireEvent.click(screen.getByRole('button', { name: /Approve/ }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Approval already resolved')
  })
})

describe('CodeView', () => {
  it('loads repositories and starts a QuantCode run', async () => {
    const { calls } = installFetch(call => {
      if (call.method === 'GET' && call.url === '/api/plugins/quantcode-bridge/repos') {
        return jsonResponse({
          repos: [
            {
              full_name: 'quantrinity/quanty-agent',
              name: 'quanty-agent',
              default_branch: 'main',
              private: true
            }
          ]
        })
      }

      if (call.method === 'GET' && call.url === '/api/plugins/quantcode-bridge/runs') {
        return jsonResponse({ runs: [] })
      }

      if (call.method === 'POST' && call.url === '/api/plugins/quantcode-bridge/runs') {
        const body = call.body as { repo: string; task: string }
        return jsonResponse({ run: { id: 'run-42', status: 'queued', repo: body.repo, task: body.task } })
      }

      if (call.method === 'GET' && call.url === '/api/plugins/quantcode-bridge/runs/run-42') {
        return jsonResponse({
          run: { id: 'run-42', status: 'queued', repo: 'quantrinity/quanty-agent', task: 'Add regression tests' }
        })
      }

      return undefined
    })

    render(<CodeView />)

    const select = await screen.findByRole('combobox')
    expect(screen.getByRole('option', { name: /quantrinity\/quanty-agent/ })).toBeTruthy()
    expect((select as HTMLSelectElement).value).toBe('quantrinity/quanty-agent')

    fireEvent.change(screen.getByPlaceholderText(/Describe the change/), {
      target: { value: 'Add regression tests' }
    })
    fireEvent.click(screen.getByRole('button', { name: /Run task/ }))

    await waitFor(() => {
      expect(calls.some(call => call.method === 'POST' && call.url === '/api/plugins/quantcode-bridge/runs')).toBe(true)
    })
    const post = calls.find(call => call.method === 'POST' && call.url === '/api/plugins/quantcode-bridge/runs')
    expect(post?.body).toEqual({ repo: 'quantrinity/quanty-agent', task: 'Add regression tests' })
    expect(await screen.findByRole('heading', { name: 'Add regression tests' })).toBeTruthy()
    expect(calls.some(call => call.url === '/api/plugins/quantcode-bridge/repos')).toBe(true)
  })
})

describe('ConnectionsDevicesView', () => {
  it('orders the Quantrinity ecosystem ahead of external integrations and loads phone-control data', async () => {
    const { calls } = installFetch(call => {
      if (call.url === '/api/plugins/quantos-ecosystem/connections') {
        return jsonResponse({
          apps: [
            {
              id: 'quantmail',
              name: 'QuantMail',
              tagline: 'Mail & Calendar',
              health: 'online',
              latency_ms: 38,
              sso: { linked: true, status: 'linked', scopes: ['openid'] },
              url: 'https://mail.quantrinity.in'
            },
            { id: 'quantgit', name: 'QuantGit', health: 'degraded', sso: { linked: false, status: 'not linked' } }
          ]
        })
      }

      if (call.url === '/api/plugins/quanty-phone-control/devices') {
        return jsonResponse({
          devices: [
            {
              id: 'dev-1',
              name: 'Pixel 9 Pro',
              platform: 'android',
              status: 'online',
              allowed_packages: ['com.quanty.app']
            }
          ]
        })
      }

      if (call.url === '/api/plugins/quanty-phone-control/audit') {
        return jsonResponse({
          entries: [
            {
              id: 'aud-1',
              timestamp: '2026-12-20T10:00:00Z',
              device: 'Pixel 9 Pro',
              action: 'tap',
              detail: 'Opened chat'
            }
          ]
        })
      }

      return undefined
    })

    render(
      <MemoryRouter>
        <ConnectionsDevicesView />
      </MemoryRouter>
    )

    const ecosystem = await screen.findByRole('region', { name: 'Quantrinity apps' })
    const external = screen.getByRole('region', { name: 'External integrations' })
    const externalEmbed = screen.getByTestId('external-connectors-embed')

    expect(ecosystem.compareDocumentPosition(external) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Quantrinity Apps' })).toBeTruthy()
    expect(screen.getByRole('heading', { name: /Google, Cloudflare, Vercel/ })).toBeTruthy()
    expect(externalEmbed.getAttribute('data-surface')).toBe('connections')
    expect(externalEmbed.getAttribute('data-fixed-mode')).toBe('connectors')

    const mailCard = screen.getByText('QuantMail')
    expect(mailCard.compareDocumentPosition(external) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

    expect(await screen.findByText('Pixel 9 Pro', { selector: '.qfl-card-title' })).toBeTruthy()
    expect(await screen.findByText('Opened chat')).toBeTruthy()

    expect(calls.some(call => call.url === '/api/plugins/quantos-ecosystem/connections')).toBe(true)
    expect(calls.some(call => call.url === '/api/plugins/quanty-phone-control/devices')).toBe(true)
    expect(calls.some(call => call.url === '/api/plugins/quanty-phone-control/audit')).toBe(true)
  })
})
