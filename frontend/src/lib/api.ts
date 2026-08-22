import type { ErrorResponse } from '@/types/api'

// Relative by default: Vite proxies /api in dev, the reverse proxy does it in
// prod. VITE_API_URL only exists for the case where the API lives on another
// host. Whatever goes in a VITE_* variable is public - never a key.
const BASE = import.meta.env.VITE_API_URL ?? '/api'

export class ApiError extends Error {
  code: string
  correlationId?: string

  constructor(message: string, code: string, correlationId?: string) {
    super(message)
    this.code = code
    this.correlationId = correlationId
  }
}

async function fail(response: Response): Promise<never> {
  const body = (await response.json().catch(() => null)) as ErrorResponse | null
  throw new ApiError(
    body?.error?.message ?? `Request failed (${response.status})`,
    body?.error?.code ?? 'http_error',
    body?.error?.correlation_id,
  )
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  // The session cookie is httpOnly and same-origin. Stated rather than left to
  // the default so that pointing VITE_API_URL at another host fails loudly on
  // CORS instead of quietly sending unauthenticated requests.
  const response = await fetch(`${BASE}${path}`, { credentials: 'same-origin', ...init })
  if (!response.ok) await fail(response)
  // 204 has no body, and `.json()` on an empty one throws. Logout is the only
  // caller today; every other endpoint answers with a model.
  return (response.status === 204 ? undefined : await response.json()) as T
}

/** Reads an SSE stream as an async iterable of parsed JSON frames. */
export async function* streamSSE<T>(
  path: string,
  body: unknown,
  signal: AbortSignal,
): AsyncGenerator<T> {
  const response = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    credentials: 'same-origin',
    signal,
  })
  if (!response.ok || !response.body) await fail(response)

  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += value
    const frames = buffer.split('\n\n')
    buffer = frames.pop() ?? '' // the last frame may still be incomplete

    for (const frame of frames) {
      const line = frame.trim()
      if (line.startsWith('data: ')) yield JSON.parse(line.slice(6)) as T
    }
  }
}
