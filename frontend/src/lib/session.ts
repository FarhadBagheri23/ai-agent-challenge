/** Who is signed in, as one module-level store.
 *
 * A module-level store read through `useSyncExternalStore` - one source of
 * truth, components subscribe. No context provider, because the only thing a
 * provider would add here is a wrapper component and a second place to forget.
 *
 * The session itself is an httpOnly cookie this code cannot read and does not
 * need to: `me` is the *rendering* copy. Authorisation happens on the server on
 * every request, and a `me` that has gone stale can only ever show the wrong
 * number in a header - never grant anything.
 */

import { request } from '@/lib/api'
import type { LoginRequest, Me } from '@/types/api'

export type SessionState =
  | { status: 'loading' }
  | { status: 'signed-out' }
  | { status: 'signed-in'; me: Me }

let state: SessionState = { status: 'loading' }
const listeners = new Set<() => void>()

function set(next: SessionState) {
  state = next
  listeners.forEach((notify) => notify())
}

export const read = (): SessionState => state

export function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** Ask the server who we are. The only way to enter `signed-in`.
 *
 * Any failure lands on `signed-out`: a 401 because that is the answer, and a
 * network error because showing the app to someone we could not identify is
 * the one failure mode worth refusing. Fail closed. */
export async function refresh(): Promise<void> {
  try {
    set({ status: 'signed-in', me: await request<Me>('/v1/auth/me') })
  } catch {
    set({ status: 'signed-out' })
  }
}

export async function signIn(credentials: LoginRequest): Promise<void> {
  // Login answers with the same body /me does, so a successful sign-in needs no
  // second round trip to render the header.
  const me = await request<Me>('/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(credentials),
  })
  set({ status: 'signed-in', me })
}

export async function signOut(): Promise<void> {
  try {
    await request<void>('/v1/auth/logout', { method: 'POST' })
  } finally {
    // Signed out locally whatever the server said. If the call failed the
    // cookie may still be live, but leaving someone looking at a session they
    // asked to end is worse than one extra 401 on their next request.
    set({ status: 'signed-out' })
  }
}
