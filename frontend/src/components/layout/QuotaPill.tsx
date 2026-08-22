import { Zap } from 'lucide-react'

import { useI18n } from '@/hooks/useI18n'
import type { Me } from '@/types/api'

/** What is left of this week's allowance, always visible.
 *
 * In the header rather than behind a profile screen: a limit the user only
 * discovers when they hit it is a trap, and one they can see is a budget. The
 * bar is the same idea as the mockup's quota row, sized for a header.
 *
 * Answers served from the semantic cache never move this - the server does not
 * count them, because they cost nothing. So the number going nowhere after a
 * repeated question is correct, not a bug.
 */
export function QuotaPill({ me }: { me: Me }) {
  const { t } = useI18n()
  const fraction = me.limit > 0 ? me.remaining / me.limit : 0
  const spent = me.remaining === 0

  // Three states, not a gradient: plenty, nearly out, out. A colour that drifts
  // continuously tells you less than one that changes when your behaviour
  // should.
  const tone = spent
    ? 'text-destructive'
    : fraction <= 0.2
      ? 'text-warning'
      : 'text-muted-foreground'
  const fill = spent ? 'bg-destructive' : fraction <= 0.2 ? 'bg-warning' : 'bg-brand'

  return (
    <div
      className="border-border bg-card flex items-center gap-2 rounded-[var(--radius-control)] border px-2 py-1"
      title={t(spent ? 'quota.spent' : 'quota.label')}
    >
      <Zap aria-hidden="true" className={`size-3 shrink-0 ${tone}`} />
      <div
        className="bg-muted h-1 w-10 overflow-hidden rounded-full"
        role="progressbar"
        aria-valuenow={me.remaining}
        aria-valuemin={0}
        aria-valuemax={me.limit}
        aria-label={t('quota.label')}
      >
        <div
          className={`h-full rounded-full transition-[width] duration-500 ${fill}`}
          style={{ width: `${Math.max(fraction, 0) * 100}%` }}
        />
      </div>
      {/* dir="ltr" so "12/15" does not render as "15/12" inside a Persian page,
          and tabular-nums so the header does not twitch as the number changes. */}
      <span dir="ltr" className={`text-[0.7rem] font-medium tabular-nums ${tone}`}>
        {me.remaining}/{me.limit}
      </span>
    </div>
  )
}
