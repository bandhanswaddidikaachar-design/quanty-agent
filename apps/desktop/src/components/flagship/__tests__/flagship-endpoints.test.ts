import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  ECOSYSTEM_API,
  FREEFALL_API,
  KNOWLEDGE_SAME_ORIGIN_URL,
  createKnowledgeNotebook,
  freefallControl,
  freefallEventsUrl,
  listFreefallRuns,
  listKnowledgeNotebooks,
  queryKnowledgeNotebook
} from '../api'

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' }
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('flagship same-origin plugin endpoints', () => {
  it('routes Free Fall through the quantos-ecosystem proxy with credentials', async () => {
    expect(ECOSYSTEM_API).toBe('/api/plugins/quantos-ecosystem')
    expect(FREEFALL_API).toBe('/api/plugins/quantos-ecosystem/freefall')

    const calls: Array<{ url: string; init?: RequestInit }> = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(input), init })
        return jsonResponse({ runs: [{ id: 'run-1', goal: 'Ship it', mode: 'guide', status: 'running' }] })
      })
    )

    const runs = await listFreefallRuns()
    expect(runs).toHaveLength(1)
    expect(calls[0].url).toBe('/api/plugins/quantos-ecosystem/freefall/runs')
    expect(calls[0].url.startsWith('https://')).toBe(false)
    expect(calls[0].init?.credentials).toBe('include')
    expect(freefallEventsUrl('run 1')).toBe('/api/plugins/quantos-ecosystem/freefall/runs/run%201/events')

    calls.length = 0
    await freefallControl('run-1', 'steer', { comment: 'go faster' })
    expect(calls[0].url).toBe('/api/plugins/quantos-ecosystem/freefall/runs/run-1/steer')
    expect(calls[0].init?.method).toBe('POST')
    expect(calls[0].init?.credentials).toBe('include')
  })

  it('calls the same-origin notebooks proxy for list, create and query', async () => {
    expect(KNOWLEDGE_SAME_ORIGIN_URL).toBe('/api/plugins/quantos-ecosystem/notebooks')

    const calls: Array<{ url: string; init?: RequestInit }> = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        calls.push({ url, init })

        if (url === '/api/plugins/quantos-ecosystem/notebooks') {
          return init?.method === 'POST'
            ? jsonResponse({ notebook: { id: 'nb-2', title: 'Research' } })
            : jsonResponse({ notebooks: [{ id: 'nb-1', title: 'Ops' }] })
        }

        if (url === '/api/plugins/quantos-ecosystem/notebooks/nb-1/query') {
          return jsonResponse({ answer: 'ok' })
        }

        return jsonResponse({ ok: true })
      })
    )

    const listed = await listKnowledgeNotebooks()
    expect(listed.base).toBe('same-origin')
    expect(listed.notebooks[0]?.title).toBe('Ops')
    expect(calls[0].url).toBe('/api/plugins/quantos-ecosystem/notebooks')
    expect(calls[0].init?.credentials).toBe('include')

    const created = await createKnowledgeNotebook('Research')
    expect(created?.id).toBe('nb-2')
    expect(calls[1].init?.method).toBe('POST')
    expect(calls[1].init?.credentials).toBe('include')
    expect(JSON.parse(String(calls[1].init?.body))).toEqual({ title: 'Research' })

    await queryKnowledgeNotebook('nb-1', 'What changed?')
    expect(calls[2].url).toBe('/api/plugins/quantos-ecosystem/notebooks/nb-1/query')
    expect(calls[2].init?.method).toBe('POST')
    expect(calls[2].init?.credentials).toBe('include')
    expect(JSON.parse(String(calls[2].init?.body))).toEqual({ query: 'What changed?' })
  })

  it('surfaces same-origin notebook failures without falling back to ai.quantrinity.in', async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ detail: 'Notebook backend unavailable' }, 503))
    vi.stubGlobal('fetch', fetchMock)

    await expect(listKnowledgeNotebooks()).rejects.toThrow('Notebook backend unavailable')
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const calls = fetchMock.mock.calls as unknown as Array<[string, RequestInit?]>
    expect(calls[0]?.[0]).toBe('/api/plugins/quantos-ecosystem/notebooks')
  })
})
