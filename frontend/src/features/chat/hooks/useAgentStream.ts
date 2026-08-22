import { useCallback, useEffect, useRef, useState } from 'react'

import { streamChat } from '@/features/chat/api'
import { mergeSources, parseSources, type Source } from '@/features/chat/lib/sources'
import type { AgentEvent } from '@/types/api'

/** A tool the agent ran, in the order it ran them. `ok` arrives with the result,
 *  so `undefined` means it is still running - which is what the trail animates. */
export interface ToolActivity {
  name: string
  ok?: boolean
}

/** `ask_clarification`'s arguments, straight off the `tool_start` event. The
 *  chips render from this; there is no second round trip to fetch it. */
export interface Clarification {
  question: string
  options: string[]
}

/** What the run cost, from the `done` event. */
export interface RunStats {
  steps: number
  costUsd: number
  inputTokens: number
  outputTokens: number
  durationMs: number
}

export interface Turn {
  role: 'user' | 'assistant'
  content: string
  tools: ToolActivity[]
  /** Every page retrieval returned, numbered. Citations in `content` are
   *  matched against these by URL, so a link the model invented has no number
   *  and renders as a plain link instead of a citation. */
  sources: Source[]
  clarification?: Clarification
  stats?: RunStats
}

export interface PendingConfirmation {
  tool: string
  arguments: Record<string, unknown>
  /** Server-issued, single use. The client never decides what it approves. */
  confirmationId: string
}

const emptyAssistantTurn = (): Turn => ({ role: 'assistant', content: '', tools: [], sources: [] })

/** `ask` adds the question. `retry` answers one that is already on screen -
 *  either because the run was interrupted, or because the reader wants another
 *  attempt at the answer it produced. */
export type SendMode = 'ask' | 'retry'

/** The traffic for one conversation.
 *
 * Owns the request and the events, not the transcript - `useConversations`
 * owns that. The split is what lets switching conversations be a state change
 * rather than a reconnect, and it keeps the storage rules in one file instead
 * of tangled through the stream handler.
 *
 * @param conversationId the server's key for this conversation's memory.
 * @param setTurns writes back to whichever conversation is active. This hook
 *   only ever appends and patches, so it never needs to read the transcript.
 */
export function useAgentStream(
  conversationId: string,
  setTurns: (change: (current: Turn[]) => Turn[]) => void,
) {
  const [streaming, setStreaming] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirmation, setConfirmation] = useState<PendingConfirmation | null>(null)
  const abort = useRef<AbortController | null>(null)
  const lastMessage = useRef('')

  // Switching away mid-answer must not leave tokens arriving into a transcript
  // nobody is looking at - or worse, into the one they switched to.
  useEffect(() => {
    return () => abort.current?.abort()
  }, [conversationId])

  useEffect(() => {
    setConfirmation(null)
    setError(null)
  }, [conversationId])

  const patchLast = useCallback(
    (change: (turn: Turn) => Turn) => {
      setTurns((current) =>
        current.map((turn, index) => (index === current.length - 1 ? change(turn) : turn)),
      )
    },
    [setTurns],
  )

  const send = useCallback(
    async (message: string, approvals: string[] = [], mode: SendMode = 'ask') => {
      if (streaming) return
      lastMessage.current = message

      setTurns((current) => {
        // Answering a question that never got one, or replacing an answer the
        // reader rejected. Either way the question stays where it is - it is
        // already on screen, and repeating it would read as having been asked
        // twice. The server ignores a repeated trailing user turn for the same
        // reason, so its history stays honest too.
        if (mode === 'retry') {
          const withoutReply = current.at(-1)?.role === 'assistant' ? current.slice(0, -1) : current
          return [...withoutReply, emptyAssistantTurn()]
        }
        // A confirmation re-send repeats the same message; do not show it twice.
        return approvals.length > 0
          ? [...current, emptyAssistantTurn()]
          : [
              ...current,
              { role: 'user', content: message, tools: [], sources: [] },
              emptyAssistantTurn(),
            ]
      })
      setError(null)
      setConfirmation(null)
      setStreaming(true)
      abort.current = new AbortController()

      try {
        const body = { conversation_id: conversationId, message, approvals }
        for await (const event of streamChat(body, abort.current.signal)) {
          handle(event)
        }
      } catch (cause) {
        if (!(cause instanceof DOMException && cause.name === 'AbortError')) {
          setError(cause instanceof Error ? cause.message : 'Something went wrong.')
        }
      } finally {
        setStreaming(false)
      }

      function handle(event: AgentEvent) {
        switch (event.type) {
          case 'token':
            return patchLast((turn) => ({ ...turn, content: turn.content + event.text }))

          case 'tool_start':
            return patchLast((turn) => ({
              ...turn,
              tools: [...turn.tools, { name: event.tool }],
              clarification:
                event.tool === 'ask_clarification'
                  ? (event.arguments as unknown as Clarification)
                  : turn.clarification,
            }))

          case 'tool_result':
            return patchLast((turn) => ({
              ...turn,
              tools: turn.tools.map((tool, index) =>
                index === turn.tools.length - 1 ? { ...tool, ok: event.ok } : tool,
              ),
              sources:
                event.tool === 'search_documents'
                  ? mergeSources(turn.sources, parseSources(event.result))
                  : turn.sources,
            }))

          case 'confirm_required':
            return setConfirmation({
              tool: event.tool,
              arguments: event.arguments,
              confirmationId: event.confirmation_id,
            })

          case 'error':
            return setError(event.message)

          case 'done':
            return patchLast((turn) => ({
              ...turn,
              stats: {
                steps: event.steps,
                costUsd: event.cost_usd,
                inputTokens: event.input_tokens,
                outputTokens: event.output_tokens,
                durationMs: event.duration_ms,
              },
            }))
        }
      }
    },
    [conversationId, patchLast, setTurns, streaming],
  )

  const approve = useCallback(async () => {
    if (confirmation) await send(lastMessage.current, [confirmation.confirmationId])
  }, [confirmation, send])

  return {
    streaming,
    error,
    confirmation,
    send,
    approve,
    reject: () => setConfirmation(null),
    stop: () => abort.current?.abort(),
  }
}
