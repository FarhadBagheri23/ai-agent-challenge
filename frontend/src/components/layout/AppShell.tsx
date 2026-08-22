import { LogOut } from 'lucide-react'
import { NavLink, Outlet } from 'react-router'

import { BrandMark } from '@/components/BrandMark'
import { QuotaPill } from '@/components/layout/QuotaPill'
import { Button } from '@/components/ui/button'
import { useI18n } from '@/hooks/useI18n'
import { useSession } from '@/hooks/useSession'

const LINK =
  'rounded-[var(--radius-control)] px-3 py-1.5 text-sm transition-colors hover:text-foreground text-muted-foreground'
const ACTIVE = 'bg-brand-tint text-brand-text font-medium'

export function AppShell() {
  const { t } = useI18n()
  const { session, signOut } = useSession()
  const me = session.status === 'signed-in' ? session.me : null

  return (
    <div className="flex h-dvh flex-col">
      <header className="border-border flex items-center gap-2 border-b px-3 py-2.5 sm:gap-3 sm:px-4">
        {/* Liara's cube. Decorative, so the product name beside it carries the
            meaning for anyone not looking at it. */}
        <BrandMark />
        {/* The title is the first thing to go on a narrow screen: the mark
            already identifies the product and the nav says where you are. */}
        <span className="hidden font-bold sm:inline">{t('app.title')}</span>

        <nav className="flex gap-1">
          <NavLink to="/" className={({ isActive }) => `${LINK} ${isActive ? ACTIVE : ''}`}>
            {t('nav.chat')}
          </NavLink>
          <NavLink to="/knowledge" className={({ isActive }) => `${LINK} ${isActive ? ACTIVE : ''}`}>
            {t('nav.knowledge')}
          </NavLink>
        </nav>

        <div className="ms-auto flex items-center gap-1">
          {me && <QuotaPill me={me} />}

          {/* The display name is what makes "these are two separate accounts"
              visible at a glance. Hidden below sm, where the quota matters more
              than whose quota it is. */}
          {me && (
            <span className="text-muted-foreground hidden max-w-32 truncate px-1 text-xs md:inline">
              {me.display_name}
            </span>
          )}

          {me && (
            <Button
              size="icon"
              variant="ghost"
              className="cursor-pointer"
              aria-label={t('action.signOut')}
              onClick={() => void signOut()}
            >
              <LogOut aria-hidden="true" className="size-4 rtl:-scale-x-100" />
            </Button>
          )}
        </div>
      </header>

      {/* min-h-0 so the chat's own scroll container can shrink instead of
          pushing the composer off a short viewport. No horizontal padding: each
          screen sets its own, so the transcript can run wider than a page
          gutter would allow. */}
      <main className="min-h-0 flex-1">
        <Outlet />
      </main>
    </div>
  )
}
