/** Naming a conversation, and starting one.
 *
 * Storage moved to the server - see `features/chat/api.ts` and the
 * `conversations` table. The list is per *account* now, so signing in on
 * another browser shows the same sidebar; localStorage could never do that.
 */

import type { Turn } from '@/features/chat/hooks/useAgentStream'
import type { ConversationSummary } from '@/types/api'

export type Summary = ConversationSummary

const TITLE_CHARS = 48

/** Titled from the first thing the user said. Never model output: a title has
 *  to be stable the moment it appears, and an answer is still streaming. */
export function titleOf(turns: Turn[]): string {
  const first = turns.find((turn) => turn.role === 'user')?.content.trim() ?? ''
  return first.length > TITLE_CHARS ? `${first.slice(0, TITLE_CHARS).trimEnd()}…` : first
}

/** A conversation that does not exist yet. The id is minted here because the
 *  server takes it as given - the same uuid keys the agent's memory, so both
 *  halves have to agree on it before the first message is sent. */
export const newId = (): string => crypto.randomUUID()
