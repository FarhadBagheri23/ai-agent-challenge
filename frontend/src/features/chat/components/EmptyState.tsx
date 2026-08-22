import { ArrowUpLeft } from 'lucide-react'
import { useEffect, useState } from 'react'

import { BrandMark } from '@/components/BrandMark'
import { useI18n } from '@/hooks/useI18n'
import type { TranslationKey } from '@/hooks/useI18n'

/** Twelve real questions, four at a time, in the language the corpus is
 *  written in.
 *
 * A blank chat box asks the user to guess what the product knows. These are
 * taken from the shapes the retrieval eval actually scores - a framework
 * deploy, a database connection, an error code, a config file, a domain, a
 * log - so the first thing anyone tries is something the corpus genuinely
 * covers.
 *
 * Grouped rather than shuffled: each set is one coherent kind of question, so
 * the rotation reads as "there is more here" instead of as a slot machine.
 */
const SETS: TranslationKey[][] = [
  ['suggest.deploy', 'suggest.database', 'suggest.error', 'suggest.config'],
  ['suggest.domain', 'suggest.logs', 'suggest.env', 'suggest.disk'],
  ['suggest.scale', 'suggest.backup', 'suggest.cron', 'suggest.ssl'],
]

const ROTATE_MS = 10_000

/** Auto-advancing content is a known accessibility problem, and the OS setting
 *  is the user having already answered the question. They keep the first set
 *  and the dots, so nothing is unreachable - it just does not move on its own. */
const wantsStillness = () =>
  typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches

export function EmptyState({ onPick }: { onPick: (question: string) => void }) {
  const { t } = useI18n()
  const [index, setIndex] = useState(0)
  // Hovering or tabbing into the list stops the clock. Without this a question
  // can be replaced in the moment between deciding to click it and clicking it,
  // which is the single worst thing a rotating list can do.
  const [held, setHeld] = useState(false)

  useEffect(() => {
    if (held || wantsStillness()) return
    const timer = setInterval(() => setIndex((current) => (current + 1) % SETS.length), ROTATE_MS)
    return () => clearInterval(timer)
    // `held` in the deps restarts the clock on release, so letting go gives a
    // fresh ten seconds rather than whatever was left of the last one.
  }, [held])

  return (
    <div className="flex flex-col items-center justify-center px-4 py-12 text-center">
      <BrandMark className="mb-5 size-12" />
      <h2 className="text-xl font-bold">{t('chat.emptyTitle')}</h2>
      <p className="text-muted-foreground mt-2 max-w-md text-sm leading-relaxed">
        {t('chat.emptyBody')}
      </p>

      <ul
        // Remounted on every change, which is what replays the animation - one
        // `key` instead of a transition library.
        key={index}
        className="mt-7 grid w-full max-w-xl gap-2 sm:grid-cols-2"
        onMouseEnter={() => setHeld(true)}
        onMouseLeave={() => setHeld(false)}
        onFocusCapture={() => setHeld(true)}
        onBlurCapture={() => setHeld(false)}
      >
        {SETS[index].map((key, position) => (
          <li
            key={key}
            className="animate-in fade-in slide-in-from-bottom-2 fill-mode-backwards duration-500"
            // Staggered so the four arrive as a group rather than a flash. The
            // global prefers-reduced-motion rule collapses this to nothing.
            style={{ animationDelay: `${position * 70}ms` }}
          >
            <button
              type="button"
              onClick={() => onPick(t(key))}
              className="border-border bg-card hover:border-brand focus-visible:ring-ring/60 group flex min-h-11 w-full cursor-pointer items-center gap-2 rounded-[var(--radius)] border p-3 text-start text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none"
            >
              <span className="flex-1">{t(key)}</span>
              <ArrowUpLeft
                aria-hidden="true"
                className="text-muted-foreground group-hover:text-brand-text size-4 shrink-0 transition-colors rtl:-scale-x-100"
              />
            </button>
          </li>
        ))}
      </ul>

      {/* Not decoration: this is what makes the rotation something the reader
          controls rather than something happening at them. */}
      <div className="mt-4 flex items-center gap-1">
        {SETS.map((set, position) => (
          <button
            key={set[0]}
            type="button"
            onClick={() => setIndex(position)}
            // Numbered, or all three read identically to a screen reader and
            // "show another set" three times says nothing about where you are.
            aria-label={`${t('chat.suggestionSet')} ${position + 1}`}
            aria-current={position === index}
            className="focus-visible:ring-ring/60 flex size-8 cursor-pointer items-center justify-center rounded-full focus-visible:ring-2 focus-visible:outline-none"
          >
            <span
              className={`block h-1.5 rounded-full transition-all duration-300 ${
                position === index ? 'bg-brand w-5' : 'bg-muted-foreground/40 w-1.5'
              }`}
            />
          </button>
        ))}
      </div>
    </div>
  )
}
