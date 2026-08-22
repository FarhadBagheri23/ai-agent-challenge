import { useEffect } from 'react'
import { RouterProvider } from 'react-router'

import { BrandMark } from '@/components/BrandMark'
import { LoginScreen } from '@/features/auth/components/LoginScreen'
import { useSession } from '@/hooks/useSession'
import { refresh } from '@/lib/session'
import { router } from '@/router'

/** The auth gate, above the router.
 *
 * One check here instead of a guard on every route: a route added later cannot
 * forget to be protected, which is the same reason the backend applies its
 * dependency at the router rather than per endpoint.
 *
 * This is convenience, never enforcement. Every request is authorised again on
 * the server from a cookie this code cannot read, so rendering the app to
 * someone who should not see it would still show them nothing.
 */
export function App() {
  const { session } = useSession()

  useEffect(() => {
    // Once, on load: the cookie may still be valid from a previous visit, and
    // asking is the only way to find out - it is httpOnly by design.
    void refresh()
  }, [])

  if (session.status === 'loading') return <Splash />
  if (session.status === 'signed-out') return <LoginScreen />
  return <RouterProvider router={router} />
}

/** Held for one round trip. Deliberately just the brand mark: a spinner and a
 *  "loading" label would be more furniture for something usually over in
 *  50ms. */
function Splash() {
  return (
    <div className="flex min-h-dvh items-center justify-center">
      <BrandMark className="size-12 animate-pulse" />
      <span className="sr-only">…</span>
    </div>
  )
}
