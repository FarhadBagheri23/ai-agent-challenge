import { Loader2, LogIn } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { BrandMark } from '@/components/BrandMark'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useI18n } from '@/hooks/useI18n'
import { useSession } from '@/hooks/useSession'

/** The way in.
 *
 * One error message for both failures, because the server sends one - "no such
 * account" and "wrong password" are deliberately indistinguishable, and the UI
 * must not helpfully undo that by guessing which happened.
 *
 * No demo credentials printed on the page. A hint box saying "try
 * demo/demo1234" is a real account with a real password rendered into the
 * bundle, which is the same mistake as putting it in a file.
 */
export function LoginScreen() {
  const { t } = useI18n()
  const { signIn } = useSession()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await signIn({ email, password })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t('error.generic'))
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center text-center">
          <BrandMark className="mb-5 size-16" />
          <h1 className="text-2xl font-bold">{t('auth.title')}</h1>
          <p className="text-muted-foreground mt-2 text-sm leading-relaxed">{t('auth.subtitle')}</p>
        </div>

        <form
          onSubmit={submit}
          className="border-border bg-card flex flex-col gap-4 rounded-[var(--radius)] border p-5"
        >
          <div className="flex flex-col gap-1.5">
            <label htmlFor="email" className="text-sm font-medium">
              {t('auth.email')}
            </label>
            <Input
              id="email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="username"
              required
              // Addresses are Latin even when the page is Persian, so the field
              // stays left-to-right inside an RTL document.
              dir="ltr"
              className="h-11"
            />
          </div>

          <div className="flex flex-col gap-1.5">
            <label htmlFor="password" className="text-sm font-medium">
              {t('auth.password')}
            </label>
            <Input
              id="password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              required
              dir="ltr"
              className="h-11"
            />
          </div>

          {error && (
            <p
              role="alert"
              className="text-destructive border-destructive/40 bg-destructive/10 rounded-[var(--radius-control)] border p-2.5 text-sm"
            >
              {error}
            </p>
          )}

          <Button
            type="submit"
            size="lg"
            disabled={busy || !email || !password}
            className="mt-1 h-11 w-full cursor-pointer"
          >
            {busy ? (
              <Loader2 aria-hidden="true" className="size-4 animate-spin" />
            ) : (
              <LogIn aria-hidden="true" className="size-4 rtl:-scale-x-100" />
            )}
            {t('auth.signIn')}
          </Button>
        </form>

        <p className="text-muted-foreground mt-4 text-center text-xs leading-relaxed">
          {t('auth.quotaNote')}
        </p>
      </div>
    </main>
  )
}
