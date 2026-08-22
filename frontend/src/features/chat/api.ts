import type { Turn } from '@/features/chat/hooks/useAgentStream'
import { request, streamSSE } from '@/lib/api'
import type {
  AgentEvent,
  ChatRequest,
  ConversationList,
  ConversationOut,
} from '@/types/api'

export function streamChat(body: ChatRequest, signal: AbortSignal): AsyncGenerator<AgentEvent> {
  return streamSSE<AgentEvent>('/v1/chat', body, signal)
}

/** The sidebar, newest first. Server-side and per account, so it follows the
 *  user to another browser instead of living in one machine's localStorage. */
export function listConversations(): Promise<ConversationList> {
  return request<ConversationList>('/v1/conversations')
}

export async function fetchConversation(id: string): Promise<Turn[]> {
  const { turns } = await request<ConversationOut>(`/v1/conversations/${id}`)
  // The server stores turns opaquely; this is the one place the client asserts
  // its own shape back onto them, and it is the shape this client wrote.
  return turns as Turn[]
}

/** Idempotent: the client minted the id before the first message, and the same
 *  id keys the agent's memory on the server. */
export function saveConversation(id: string, title: string, turns: Turn[]): Promise<ConversationOut> {
  return request<ConversationOut>(`/v1/conversations/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title, turns }),
  })
}

/** Removes the row and the agent's memory of it, in one call. */
export function deleteConversation(id: string): Promise<void> {
  return request<void>(`/v1/conversations/${id}`, { method: 'DELETE' })
}
