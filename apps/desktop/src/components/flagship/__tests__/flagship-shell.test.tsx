import fs from 'node:fs'
import { fileURLToPath } from 'node:url'

import { cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { FlagshipMobile } from '../FlagshipMobile'
import { FlagshipRail } from '../FlagshipRail'
import { $mobileDrawerOpen, restoreDefaultRoster } from '../store'

const dockCss = fs.readFileSync(fileURLToPath(new URL('../flagship.css', import.meta.url)), 'utf8')

function renderAt(ui: React.ReactNode, path = '/') {
  return render(<MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>)
}

beforeEach(() => {
  restoreDefaultRoster()
  $mobileDrawerOpen.set(false)
})

afterEach(() => {
  cleanup()
  $mobileDrawerOpen.set(false)
})

describe('FlagshipRail', () => {
  it('renders every flagship mode in the desktop rail', () => {
    renderAt(<FlagshipRail />, '/')

    const modes = screen.getByRole('navigation', { name: 'Modes' })
    const labels = within(modes)
      .getAllByRole('button')
      .map(button => button.textContent ?? '')

    for (const label of [
      'Chats',
      'Code',
      'Decisions',
      'Brain & Library',
      'Routines & FreeFall',
      'Connections & Devices',
      'Quanty Market'
    ]) {
      expect(labels.some(text => text.includes(label))).toBe(true)
    }

    expect(labels.find(text => text.includes('Chats'))?.includes('Chats')).toBe(true)
    expect(labels.find(text => text.includes('Code'))?.includes('Code')).toBe(true)
    expect(within(modes).getByRole('button', { name: /Brain & Library/ })).toBeTruthy()
  })

  it('renders the default bot roster contacts with their roles', () => {
    renderAt(<FlagshipRail />, '/')

    const roster = screen.getByRole('list', { name: 'Bot roster contacts' })
    const contacts = within(roster).getAllByRole('listitem')

    expect(contacts).toHaveLength(5)
    expect(within(roster).getByRole('listitem', { name: /Chat with Quanty First Mate/ })).toBeTruthy()
    expect(within(roster).getByRole('listitem', { name: /Chat with Mail Assistant/ })).toBeTruthy()
    expect(within(roster).getByRole('listitem', { name: /Chat with QuantCooks Director/ })).toBeTruthy()
    expect(within(roster).getByRole('listitem', { name: /Chat with Code Crew/ })).toBeTruthy()
    expect(within(roster).getByRole('listitem', { name: /Chat with Research Analyst/ })).toBeTruthy()
    expect(within(roster).getByText('Quanty First Mate')).toBeTruthy()
  })
})

describe('FlagshipMobile dock', () => {
  it('renders all five tabs with accessible labels and marks the active tab', () => {
    renderAt(<FlagshipMobile />, '/')

    const dock = screen.getByRole('navigation', { name: 'Primary mobile navigation' })
    const tabs = within(dock).getAllByRole('button')
    const labels = tabs.map(tab => tab.getAttribute('aria-label'))

    expect(labels).toEqual(['Chat', 'Feed', 'Brain', 'Decisions', 'Apps & Code'])

    for (const label of ['Chat', 'Feed', 'Brain', 'Decisions', 'Apps & Code']) {
      expect(within(dock).getByRole('button', { name: label })).toBeTruthy()
    }

    expect(within(dock).getByRole('button', { name: 'Chat' }).getAttribute('aria-current')).toBe('page')
    expect(within(dock).getByRole('button', { name: 'Feed' }).getAttribute('aria-current')).toBeNull()
  })

  it('sizes every dock tab as a >=44px touch target in flagship.css', () => {
    renderAt(<FlagshipMobile />, '/')

    const dock = screen.getByRole('navigation', { name: 'Primary mobile navigation' })
    const tabs = within(dock).getAllByRole('button')

    expect(tabs).toHaveLength(5)
    for (const tab of tabs) {
      expect(tab.className.split(/\s+/)).toContain('qfl-dock-btn')
    }

    const rule = dockCss.match(/\.qfl-dock-btn\s*\{([^}]*)\}/)
    expect(rule).toBeTruthy()

    const body = rule?.[1] ?? ''
    const sizeOf = (prop: string) => Number((body.match(new RegExp(`${prop}\\s*:\\s*([0-9.]+)px`)) ?? [])[1])

    expect(sizeOf('min-inline-size')).toBeGreaterThanOrEqual(44)
    expect(sizeOf('min-block-size')).toBeGreaterThanOrEqual(44)
  })
})
