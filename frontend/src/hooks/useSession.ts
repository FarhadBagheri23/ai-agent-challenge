import { useSyncExternalStore } from 'react'

import { read, refresh, signIn, signOut, subscribe } from '@/lib/session'

/** The signed-in user, or the fact that there is not one.
 *
 * Read-only for rendering. Nothing here decides what the user may do - the
 * server does that on every request, from a cookie this code cannot read.
 */
export function useSession() {
  const session = useSyncExternalStore(subscribe, read, read)
  return { session, signIn, signOut, refresh }
}
