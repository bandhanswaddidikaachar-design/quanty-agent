import { useAuiState } from '@assistant-ui/react'
import { useStore } from '@nanostores/react'
import { Check, MessageCircleQuestion, ShieldAlert, X } from 'lucide-react'
import { useMemo, useState } from 'react'

import { $clarifyRequest, bareChoice } from '@/store/clarify'
import { $gateway } from '@/store/gateway'
import { answerParkedCard } from '@/store/parked-card-answers'
import {
  answerApproval,
  clearApprovalRequest,
  replayPendingApproval,
  sessionApprovalRequests
} from '@/store/prompts'
import { $activeSessionId } from '@/store/session'

/**
 * Inline dashed quick-choice chips rendered inside the last assistant bubble whenever
 * the turn has real structured actions parked on the session: clarify choices or an
 * approval request. Renders nothing when no structured action exists.
 */
export function QuickChoiceChips() {
  const isLastAssistant = useAuiState(state => {
    const messages = state.thread.messages
    const lastAssistant = [...messages].reverse().find(message => message.role === 'assistant')
    return lastAssistant?.id === state.message.id
  })
  const activeSessionId = useStore($activeSessionId)
  const clarify = useStore($clarifyRequest)
  const approvalAtom = useMemo(() => sessionApprovalRequests(activeSessionId ?? null), [activeSessionId])
  const approvals = useStore(approvalAtom)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  if (!isLastAssistant) {
    return null
  }

  const clarifyChoices: string[] = []

  if (clarify?.questions?.length) {
    for (const question of clarify.questions) {
      if (question.choices?.length) {
        clarifyChoices.push(...question.choices)
        break
      }
    }
  }

  const pendingApproval = approvals[0]
  const hasChips = clarifyChoices.length > 0 || Boolean(pendingApproval)

  if (!hasChips) {
    return null
  }

  const sendClarify = (choice: string) => {
    const sessionId = clarify?.sessionId ?? activeSessionId ?? ''
    setError(null)
    setBusy(`clarify:${choice}`)

    const handled = answerParkedCard(sessionId, bareChoice(choice), () => {
      setError('Your choice could not be delivered to the assistant.')
    })

    if (!handled) {
      setError('No pending question is accepting answers right now.')
    }

    window.setTimeout(() => setBusy(current => (current === `clarify:${choice}` ? null : current)), 400)
  }

  const sendApprovalChoice = async (choice: 'deny' | 'once') => {
    if (!pendingApproval) return

    const gateway = $gateway.get()

    if (!gateway) {
      setError('Gateway disconnected — reconnect to answer this approval.')
      return
    }

    setError(null)
    setBusy(`approval:${choice}`)

    try {
      await answerApproval(gateway, pendingApproval, choice, false)
      clearApprovalRequest(pendingApproval.sessionId, pendingApproval.requestId)
      void replayPendingApproval(gateway, pendingApproval.sessionId).catch(() => undefined)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The approval could not be sent.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div aria-label="Quick actions" className="qfl-quick-chips qfl-scope" role="group">
      {clarifyChoices.map(choice => (
        <button
          className="qfl-chip"
          disabled={busy !== null}
          key={`clarify:${choice}`}
          onClick={() => sendClarify(choice)}
          type="button"
        >
          <MessageCircleQuestion size={13} />
          {bareChoice(choice)}
        </button>
      ))}
      {pendingApproval ? (
        <>
          <button
            className="qfl-chip"
            data-kind="approve"
            disabled={busy !== null}
            onClick={() => void sendApprovalChoice('once')}
            type="button"
          >
            {busy === 'approval:once' ? <span className="qfl-spinner" /> : <Check size={13} />}
            Approve once
          </button>
          <button
            className="qfl-chip"
            data-kind="deny"
            disabled={busy !== null}
            onClick={() => void sendApprovalChoice('deny')}
            type="button"
          >
            {busy === 'approval:deny' ? <span className="qfl-spinner" /> : <X size={13} />}
            Deny
          </button>
        </>
      ) : null}
      {error ? (
        <span className="qfl-hint" role="alert" style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
          <ShieldAlert size={12} /> {error}
        </span>
      ) : null}
    </div>
  )
}
