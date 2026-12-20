import type { ModelOptionsResult } from '@hermes/shared'
import { useStore } from '@nanostores/react'
import { useQueryClient } from '@tanstack/react-query'
import { useContext, useState } from 'react'

import { useSessionView } from '@/app/chat/session-view'
import { Codicon } from '@/components/ui/codicon'
import { DropdownMenuItem, dropdownMenuRow } from '@/components/ui/dropdown-menu'
import { useI18n } from '@/i18n'
import { modelOptionsQueryKey, requestModelOptions } from '@/lib/model-options'
import { cn } from '@/lib/utils'
import { $currentModelSource } from '@/store/session'

import { modelBaseId } from '@/lib/model-status-label'
import { ModelMenuCloseContext } from './model-catalog-menu'
import { LocalSetupMenuRow } from './local-setup-menu-row'
import { ModelCatalogMenu } from './model-catalog-menu'
import { type ModelMenuHostProps, useModelMenuController } from './use-model-menu-controller'

const QUANTY_TIERS: ReadonlyArray<{ id: string; label: string; hint: string }> = [
  { id: 'quant-crust', label: 'Crust', hint: 'Fast' },
  { id: 'quant-mantle', label: 'Mantle', hint: 'Balanced' },
  { id: 'quant-core', label: 'Core', hint: 'Deep' }
]

export { ModelMenuCloseContext } from './model-catalog-menu'
export type { ModelSelection } from './use-model-menu-controller'

interface ModelMenuPanelProps extends ModelMenuHostProps {
  setupProfile?: string
  /** Drop the sticky composer pick so new chats follow Settings → Model. */
  onFollowDefaultModel?: () => void
}

/**
 * The composer's model menu: `ModelCatalogMenu` (the shared renderer) plus the
 * controller that gives a selection its meaning HERE (`useModelMenuController`).
 */
export function ModelMenuPanel({ onFollowDefaultModel, ...props }: ModelMenuPanelProps) {
  const { gateway, ownerConnectionId, profile = 'default', requestGateway } = props
  const { t } = useI18n()
  const copy = t.shell.modelMenu
  const [refreshing, setRefreshing] = useState(false)
  const queryClient = useQueryClient()
  const view = useSessionView()
  const modelSource = useStore($currentModelSource)
  const { activeSessionId, controller } = useModelMenuController(props)
  const closeMenu = useContext(ModelMenuCloseContext)
  const activeBaseModel = modelBaseId(controller.current.model || '').toLowerCase()
  const tierProvider = controller.current.provider || 'custom'
  // Same condition as the pill's pin dot: a draft whose next session.create
  // ships the manual pick instead of the Settings default (#107410).
  const pinnedDraft = view.kind === 'primary' && !activeSessionId && modelSource === 'manual'

  // Explicit "Refresh Models": re-fetch the catalog with refresh:true so the
  // backend busts its 1h provider-model disk cache and re-pulls each provider's
  // live list. Fixes live-only models (e.g. OpenCode Zen free tier) vanishing
  // when the cache expires and falls back to the curated static list.
  const refreshModels = async () => {
    if (refreshing) {
      return
    }

    setRefreshing(true)

    try {
      const queryKey = modelOptionsQueryKey(profile, activeSessionId, ownerConnectionId)

      const next = await requestModelOptions({
        gateway,
        profile,
        refresh: true,
        request: requestGateway,
        sessionId: activeSessionId
      })

      // The refreshed catalog is a hint list, never a reason to move the pick:
      // a custom slug the row lacks is still what the user selected.
      queryClient.setQueryData<ModelOptionsResult>(queryKey, next)
    } catch {
      // Network/backend hiccup — fall back to a plain invalidate so the next
      // open re-fetches (still cached, but no worse than before).
      void queryClient.invalidateQueries({ queryKey: ['model-options'] })
    } finally {
      setRefreshing(false)
    }
  }

  return (
    <ModelCatalogMenu
      controller={controller}
      footer={
        <>
          {pinnedDraft && onFollowDefaultModel && (
            <DropdownMenuItem
              className={cn(dropdownMenuRow, 'text-(--ui-text-tertiary)')}
              onSelect={onFollowDefaultModel}
            >
              <Codicon name="discard" size="0.75rem" />
              {copy.followDefault}
            </DropdownMenuItem>
          )}
          <DropdownMenuItem
            className={cn(dropdownMenuRow, 'text-(--ui-text-tertiary)')}
            disabled={refreshing}
            onSelect={event => {
              event.preventDefault()
              void refreshModels()
            }}
          >
            <Codicon name="sync" size="0.75rem" spinning={refreshing} />
            {copy.refreshModels}
          </DropdownMenuItem>
        </>
      }
      gateway={gateway}
      header={
        <>
          <div
            aria-label="Quanty model tiers"
            className="grid grid-cols-3 gap-1 border-b border-border/60 p-2"
            data-testid="quanty-tier-picker"
          >
            {QUANTY_TIERS.map(tier => {
              const active = activeBaseModel === tier.id

              return (
                <button
                  aria-pressed={active}
                  className={cn(
                    'flex flex-col items-center justify-center rounded-md border px-2 py-1.5 text-center transition-colors',
                    active
                      ? 'border-primary/60 bg-primary/15 text-foreground'
                      : 'border-border/50 bg-muted/30 text-muted-foreground hover:bg-muted/60 hover:text-foreground'
                  )}
                  key={tier.id}
                  onClick={() => {
                    const pickToken = controller.beginSelect?.()
                    void controller.select(tier.id, tierProvider, pickToken)
                    closeMenu?.()
                  }}
                  type="button"
                >
                  <span className="text-xs font-semibold leading-tight">{tier.label}</span>
                  <span className="text-[10px] leading-tight opacity-75">{tier.hint}</span>
                </button>
              )
            })}
          </div>
          <LocalSetupMenuRow />
        </>
      }
      includeMoa
      ownerConnectionId={ownerConnectionId}
      profile={profile}
      request={requestGateway}
      sessionId={activeSessionId}
      setupProfile={props.setupProfile}
    />
  )
}
