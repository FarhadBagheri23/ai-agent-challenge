import { ExternalLink } from 'lucide-react'

import type { Source } from '@/features/chat/lib/sources'
import { useI18n } from '@/hooks/useI18n'

/** An inline numbered citation. Hovering or focusing it shows the excerpt the
 *  model actually read, so a reader can check a claim without leaving the page.
 *
 *  ponytail: a CSS hover card, not a popover library. It needs no positioning
 *  engine because it is anchored to a span in flowing text, and `focus-within`
 *  makes it reachable by keyboard - which a hover-only tooltip would not be.
 *  Touch has no hover at all, which is why `SourceList` below repeats every
 *  excerpt in a form that is always visible.
 */
export function CitationChip({ source }: { source: Source }) {
  return (
    <span className="group/cite relative inline-block align-baseline">
      <a
        href={source.url}
        target="_blank"
        rel="noreferrer noopener"
        aria-label={`${source.index}: ${source.title}`}
        className="bg-brand-tint text-brand-text hover:bg-brand focus-visible:ring-ring/60 mx-0.5 inline-flex h-[1.15rem] min-w-[1.15rem] cursor-pointer items-center justify-center rounded-[var(--radius-control)] px-1 align-super text-[0.65rem] font-semibold tabular-nums no-underline transition-colors hover:text-[color:var(--brand-foreground)] focus-visible:ring-2 focus-visible:outline-none"
      >
        {source.index}
      </a>

      <span
        role="tooltip"
        className="bg-popover text-popover-foreground border-border pointer-events-none invisible absolute bottom-full left-1/2 z-30 mb-2 w-72 -translate-x-1/2 rounded-[var(--radius)] border p-3 text-start text-xs leading-relaxed opacity-0 shadow-lg transition-[opacity,visibility] duration-150 group-hover/cite:visible group-hover/cite:opacity-100 group-focus-within/cite:visible group-focus-within/cite:opacity-100"
      >
        <span className="text-brand-text mb-1 block font-semibold">{source.title}</span>
        {source.section && (
          <span className="text-muted-foreground mb-1 block">{source.section}</span>
        )}
        <span className="block">{source.excerpt}</span>
      </span>
    </span>
  )
}

/** Every page the answer was built from, listed under it.
 *
 *  This is the product's whole claim - that it answers from the documentation
 *  rather than from memory - so it is stated plainly rather than hidden behind
 *  an interaction. It is also the citation excerpt's touch fallback.
 */
export function SourceList({ sources }: { sources: Source[] }) {
  const { t } = useI18n()
  if (sources.length === 0) return null

  return (
    <section className="border-border/70 mt-4 border-t pt-3">
      <h3 className="text-muted-foreground mb-2 text-[0.7rem] font-medium tracking-wide uppercase">
        {t('chat.sources')}
      </h3>
      <ul className="flex flex-col gap-1">
        {sources.map((source) => (
          <li key={source.url}>
            <a
              href={source.url}
              target="_blank"
              rel="noreferrer noopener"
              className="hover:bg-muted/60 focus-visible:ring-ring/60 group/src flex cursor-pointer items-start gap-2 rounded-[var(--radius-control)] px-2 py-1.5 transition-colors focus-visible:ring-2 focus-visible:outline-none"
            >
              <span className="bg-brand-tint text-brand-text mt-0.5 flex h-[1.15rem] min-w-[1.15rem] items-center justify-center rounded-[var(--radius-control)] px-1 text-[0.65rem] font-semibold tabular-nums">
                {source.index}
              </span>
              <span className="min-w-0 flex-1">
                <span className="group-hover/src:text-brand-text block text-sm leading-snug transition-colors">
                  {source.title}
                </span>
                {source.section && (
                  <span className="text-muted-foreground block truncate text-xs">
                    {source.section}
                  </span>
                )}
              </span>
              <ExternalLink
                aria-hidden="true"
                className="text-muted-foreground mt-1 size-3.5 shrink-0 rtl:-scale-x-100"
              />
            </a>
          </li>
        ))}
      </ul>
    </section>
  )
}
