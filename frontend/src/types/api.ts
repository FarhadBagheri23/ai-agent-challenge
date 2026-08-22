// Mirrors the FastAPI schemas. Regenerate after changing a Pydantic model:
//   pnpm dlx openapi-typescript http://localhost:8000/openapi.json -o src/types/api.ts
// SSE event shapes are not in the OpenAPI document (a stream has no response
// model), so those stay hand-written and mirror app/agent/state.py.

/** The signed-in user and what is left of their allowance.
 *
 *  No id and no tenant: the UI renders with this, it never decides with it, and
 *  an id the client does not hold is an id it cannot be talked into sending. */
export interface Me {
  email: string
  display_name: string
  used: number
  remaining: number
  limit: number
  /** ISO timestamp when the oldest counted question ages out of the rolling
   *  window, or null when nothing has been spent yet. */
  resets_at: string | null
}

export interface LoginRequest {
  email: string
  password: string
}

export interface ChatRequest {
  conversation_id: string
  message: string
  /** Opaque ids the server issued in a confirm_required event. The client
   *  cannot name a tool to approve — only hand back an id it was given. */
  approvals?: string[]
}

export type AgentEvent =
  | { type: 'token'; text: string }
  | { type: 'tool_start'; tool: string; arguments: Record<string, unknown> }
  | { type: 'tool_result'; tool: string; result: string; ok: boolean }
  | {
      type: 'confirm_required'
      tool: string
      arguments: Record<string, unknown>
      confirmation_id: string
    }
  | { type: 'error'; code: string; message: string }
  | {
      type: 'done'
      steps: number
      tool_calls: number
      cost_usd: number
      input_tokens: number
      output_tokens: number
      duration_ms: number
    }

/** A sidebar row. No turns - the list would be megabytes to render titles. */
export interface ConversationSummary {
  id: string
  title: string
  updated_at: string
}

/** One conversation with its rendered transcript.
 *
 *  `turns` is opaque to the server, which bounds it and hands it back. The
 *  shape is `Turn` from `features/chat/hooks/useAgentStream` - typed here as
 *  the client's own concern, because the backend deliberately has no schema
 *  for it. */
export interface ConversationOut extends ConversationSummary {
  turns: unknown[]
}

export interface ConversationList {
  items: ConversationSummary[]
  total: number
}

export type DocumentStatus = 'pending' | 'ready' | 'failed' | 'empty'

export interface DocumentOut {
  id: string
  title: string
  filename: string
  status: DocumentStatus
  error: string | null
  created_at: string
}

export interface DocumentList {
  items: DocumentOut[]
  total: number
}

export interface ErrorResponse {
  error: { code: string; message: string; correlation_id: string }
}
