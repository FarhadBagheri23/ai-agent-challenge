import { useCallback, useEffect, useRef, useState } from 'react'

import {
  deleteConversation,
  fetchConversation,
  listConversations,
  saveConversation,
} from '@/features/chat/api'
import type { Turn } from '@/features/chat/hooks/useAgentStream'
import { newId, titleOf, type Summary } from '@/features/chat/lib/conversations'

/** Whose conversations these are, which they are, and which one is open.
 *
 * All in one state object on purpose. Held separately, an update that lands
 * after the account has changed shows one user the other's list - and the same
 * mismatch used to write one account's conversations over another's when this
 * lived in localStorage. Keeping them together makes that pair impossible to
 * represent, and the `userKey` guards below drop any response that arrives
 * after a switch.
 */
interface State {
  userKey: string
  summaries: Summary[]
  activeId: string
  turns: Turn[]
  loading: boolean
}

/** What is worth storing of a transcript that may be mid-answer.
 *
 * A run in flight ends in an assistant turn with no text yet - the placeholder
 * the tokens stream into. Stored, it reloads as a blank reply under the
 * question, which reads as a broken answer rather than an interrupted one. A
 * *partial* answer is kept: those words really were said.
 */
function storable(turns: Turn[]): Turn[] {
  const last = turns.at(-1)
  return last?.role === 'assistant' && last.content === '' ? turns.slice(0, -1) : turns
}

const empty = (userKey: string): State => ({
  userKey,
  summaries: [],
  activeId: newId(),
  turns: [],
  loading: true,
})

/**
 * @param userKey scopes everything to the signed-in account. The server scopes
 *   it again by principal, from a cookie - this only decides what to discard.
 */
export function useConversations(userKey: string) {
  const [state, setState] = useState<State>(() => empty(userKey))
  // What was last written, so a settle that changed nothing is not a request.
  const saved = useRef('')
  // Lets the callbacks below read the latest state without being rebuilt on
  // every token - which would restart the effect that calls them.
  const stateRef = useRef(state)
  stateRef.current = state

  useEffect(() => {
    let current = true
    setState(empty(userKey))
    saved.current = ''

    void (async () => {
      try {
        const { items } = await listConversations()
        const first = items[0]
        const turns = first ? await fetchConversation(first.id) : []
        if (!current) return
        setState({
          userKey,
          summaries: items,
          activeId: first?.id ?? newId(),
          turns,
          loading: false,
        })
        saved.current = first ? JSON.stringify(turns) : ''
      } catch {
        // Signed out, or the server is unreachable. An empty sidebar is a
        // recoverable state; a crash on load is not.
        if (current) setState({ ...empty(userKey), loading: false })
      }
    })()

    // Guards every response above: a list that arrives after the account
    // changed belongs to the previous one.
    return () => {
      current = false
    }
  }, [userKey])

  const setTurns = useCallback((change: (current: Turn[]) => Turn[]) => {
    setState((s) => ({ ...s, turns: change(s.turns) }))
  }, [])

  /** Write the open conversation to the server.
   *
   * Called when a run starts and again when it settles - never per token, which
   * would be a request per character. Writing at the *start* is what makes a
   * refresh mid-answer survive: without it nothing exists until the answer
   * lands, so reloading during one loses the question too and the sidebar
   * still reads as empty.
   *
   * Skipped when nothing changed, which is what makes it safe to call from an
   * effect on both edges.
   */
  const persist = useCallback(async () => {
    const { userKey: owner, activeId } = stateRef.current
    const turns = storable(stateRef.current.turns)
    const serialised = JSON.stringify(turns)
    if (turns.length === 0 || serialised === saved.current) return
    try {
      const summary = await saveConversation(activeId, titleOf(turns), turns)
      saved.current = serialised
      setState((s) =>
        // Dropped if the account changed while the request was in flight.
        s.userKey !== owner
          ? s
          : {
              ...s,
              summaries: [
                { id: summary.id, title: summary.title, updated_at: summary.updated_at },
                ...s.summaries.filter((item) => item.id !== summary.id),
              ],
            },
      )
    } catch {
      // The answer is already on screen and the agent's own memory is on the
      // server either way. A failed write costs this transcript's place in the
      // sidebar, and must not interrupt the reader.
    }
  }, [])

  const select = useCallback(async (id: string) => {
    const owner = stateRef.current.userKey
    setState((s) => ({ ...s, activeId: id, turns: [], loading: true }))
    try {
      const turns = await fetchConversation(id)
      saved.current = JSON.stringify(turns)
      setState((s) =>
        s.userKey === owner && s.activeId === id ? { ...s, turns, loading: false } : s,
      )
    } catch {
      setState((s) => (s.activeId === id ? { ...s, turns: [], loading: false } : s))
    }
  }, [])

  /** Start a new one. Nothing is stored until the first message: an empty
   *  conversation in the sidebar is a row that says nothing. */
  const create = useCallback(() => {
    saved.current = ''
    setState((s) => ({ ...s, activeId: newId(), turns: [], loading: false }))
  }, [])

  const remove = useCallback(async (id: string) => {
    // Removed from the list first so the row goes when it is clicked. The
    // server is the record; a failure below reappears on the next load.
    setState((s) => {
      const rest = s.summaries.filter((item) => item.id !== id)
      if (id !== s.activeId) return { ...s, summaries: rest }
      // Deleting what you are reading moves you to a fresh chat rather than to
      // a blank screen with no way back. Its turns load on select.
      saved.current = ''
      return { ...s, summaries: rest, activeId: newId(), turns: [] }
    })
    try {
      await deleteConversation(id)
    } catch {
      // Already gone from the sidebar; the next load tells the truth.
    }
  }, [])

  return {
    list: state.summaries,
    activeId: state.activeId,
    turns: state.turns,
    loading: state.loading,
    setTurns,
    persist,
    select,
    create,
    remove,
  }
}
