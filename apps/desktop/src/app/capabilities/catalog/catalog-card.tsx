import './catalog.css'

import { type CSSProperties, memo, type ReactNode } from 'react'

import { RowButton } from '@/components/ui/row-button'
import { cn } from '@/lib/utils'

import { catalogAuthor, type CatalogEntry, catalogDisplayName, catalogLabel } from './catalog-data'
import { CatalogDates, CatalogHeaderMeta, CatalogMetadata, CatalogRating } from './catalog-metadata'

export function catalogIcon(category: string) {
  const icons: Record<string, string> = {
    desktop: 'layout',
    tools: 'tools',
    memory: 'database',
    platform: 'plug',
    models: 'hubot',
    web: 'globe',
    automation: 'run-all',
    voice: 'mic',
    'software-development': 'code',
    'autonomous-ai-agents': 'hubot',
    productivity: 'checklist',
    creative: 'paintcan',
    research: 'beaker',
    science: 'beaker',
    security: 'shield',
    media: 'play',
    apple: 'device-desktop'
  }

  return icons[category] ?? 'extensions'
}

function monogramFor(entry: CatalogEntry): string {
  const source = catalogDisplayName(entry).trim() || entry.id
  const words = source.split(/[\s_\-/]+/).filter(Boolean)

  if (words.length >= 2) {
    return `${words[0][0] ?? ''}${words[1][0] ?? ''}`.toUpperCase()
  }

  return source.slice(0, 2).toUpperCase()
}

function toneFor(entry: CatalogEntry): number {
  let sum = 0

  for (const char of `${entry.id}:${entry.category ?? ''}`) {
    sum = (sum + char.charCodeAt(0)) % 4
  }

  return sum
}

/** Quantrinity geometric artwork replacing the old Greek-statue catalog imagery. */
export function CatalogMonogram({
  entry,
  className,
  compact = false
}: {
  entry: CatalogEntry
  className?: string
  compact?: boolean
}) {
  return (
    <div className={cn('qfl-catalog-art', className)} data-tone={toneFor(entry)}>
      <span className="qfl-catalog-art-mono">{monogramFor(entry)}</span>
      {compact ? null : (
        <span className="qfl-catalog-art-kind">{entry.category || 'Quantrinity'}</span>
      )}
    </div>
  )
}

// Shared classes, not per-card inline custom properties: identical declarations
// let the style engine reuse computed styles across cards. catalog.css paints them.
const CARD_ACCENTS = [
  '[--catalog-accent:var(--ui-blue)]',
  '[--catalog-accent:var(--ui-orange)]',
  '[--catalog-accent:var(--ui-purple)]',
  '[--catalog-accent:var(--ui-green)]',
  '[--catalog-accent:var(--ui-red)]',
  '[--catalog-accent:var(--ui-cyan)]',
  '[--catalog-accent:var(--ui-yellow)]'
]

export type CatalogCardVariant = 'default' | 'hero' | 'showcase' | 'compact' | 'horizontal'

interface CatalogCardProps {
  variant?: CatalogCardVariant
  entry: CatalogEntry
  action: ReactNode
  accentIndex: number
  onOpen: (entry: CatalogEntry) => void
  onCategory: (category: string) => void
  onTag: (tag: string) => void
  onSearch: (value: string) => void
  style?: CSSProperties
}

function CatalogCardFooter({ entry, action, hero }: { entry: CatalogEntry; action: ReactNode; hero: boolean }) {
  return (
    <div className="catalog-card-footer">
      <CatalogHeaderMeta entry={entry} />
      <span className="flex shrink-0 items-center gap-3">
        <CatalogRating entry={entry} />
        {hero && <span className="catalog-hero-action relative z-10 shrink-0">{action}</span>}
      </span>
    </div>
  )
}

export const CatalogCard = memo(function CatalogCard({ entry, action, accentIndex, onOpen, onCategory, onTag, onSearch, variant = 'default', style }: CatalogCardProps) {
  return (
    <article
      className={cn(
        'group relative flex min-w-0 flex-col overflow-hidden rounded-lg border',
        CARD_ACCENTS[accentIndex % CARD_ACCENTS.length]
      )}
      data-catalog-card
      data-catalog-variant={variant}
      data-entry-id={entry.id}
      style={style}
    >
      <CatalogMonogram className="qfl-catalog-card-art aspect-[2/1] w-full" entry={entry} />
      {variant !== 'default' && <div className="catalog-card-topline">
        <span className="min-w-0 truncate" title={catalogAuthor(entry) || undefined}>{catalogAuthor(entry)}</span>
        {/* z-10: this slot precedes the title button, whose card-wide ::after
            would otherwise paint over it and swallow the click. */}
        {variant !== 'hero' && <span className="relative z-10 shrink-0">{action}</span>}
      </div>}
      <div className="catalog-card-copy flex min-h-0 w-full flex-col gap-2 p-3">
        <div className="flex min-w-0 items-center gap-2.5">
          {/* Its ::after stretches over the whole card, so any empty spot opens the
              detail; real controls sit above it (`relative`). One focus stop per card. */}
          <RowButton
            aria-haspopup="dialog"
            aria-label={catalogDisplayName(entry)}
            className="min-w-0 flex-1 text-left font-semibold leading-snug after:absolute after:inset-0 after:rounded-[inherit] focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-primary focus-visible:after:-outline-offset-2"
            onClick={() => onOpen(entry)}
          >
            <span className="catalog-card-title line-clamp-2 min-w-0 break-words text-lg">{variant === 'default' ? catalogDisplayName(entry) : catalogLabel(catalogDisplayName(entry))}</span>
          </RowButton>
          {variant === 'default' && action && (
            <span className="relative shrink-0 opacity-[.66] transition-opacity group-hover:opacity-100 group-hover:transition-none group-focus-within:opacity-100 group-focus-within:transition-none">
              {action}
            </span>
          )}
        </div>
        {/* In a fixed-height grid cell the description is what gives way. */}
        <div className="flex min-h-0 min-w-0 flex-col gap-2">
          {variant === 'default' && <span className="flex w-full items-center gap-2 text-[length:var(--conversation-caption-font-size)] text-(--ui-text-tertiary)">
            <span className="min-w-0 flex-1 truncate">{catalogAuthor(entry)}</span>
            <CatalogHeaderMeta entry={entry} />
            <CatalogRating entry={entry} />
          </span>}
          <span className="catalog-card-description line-clamp-4 min-h-0 text-[length:var(--conversation-caption-font-size)] leading-relaxed text-(--ui-text-secondary)">
            {entry.description}
          </span>
        </div>
      </div>
      {variant === 'default' && (
        // Chips and dates share one footer that sits on the card's floor, so every card in a row
        // aligns its metadata even when the entry has no dates to show.
        <div className="catalog-card-footer-block mt-auto">
          <div className="catalog-card-metadata px-3 pb-3 [&_button]:relative">
            <CatalogMetadata
              entry={entry}
              onCategory={onCategory}
              onOpen={() => onOpen(entry)}
              onSearch={onSearch}
              onTag={onTag}
            />
          </div>
          {entry.addedAt || (entry.updatedAt && entry.updatedAt !== entry.addedAt) ? (
            <div className="catalog-card-dates px-3 pb-3">
              <CatalogDates entry={entry} />
            </div>
          ) : null}
        </div>
      )}
      {variant !== 'default' && <CatalogCardFooter action={action} entry={entry} hero={variant === 'hero'} />}
    </article>
  )
})
