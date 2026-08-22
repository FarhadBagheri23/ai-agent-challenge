import { Check, Loader2, Search, TicketPlus, X, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

import type { RunStats, ToolActivity } from '@/features/chat/hooks/useAgentStream'
import { useI18n } from '@/hooks/useI18n'
import type { TranslationKey } from '@/hooks/useI18n'

/** Which tool maps to which label and icon. A tool that is not here still
 *  renders, under its own name - an unknown tool must never be invisible. */
const TOOLS: Record<string, { icon: LucideIcon; key: TranslationKey }> = {
  search_documents: { icon: Search, key: 'tool.search' },
  ask_clarification: { icon: Check, key: 'tool.clarify' },
  open_ticket: { icon: TicketPlus, key: 'tool.ticket' },
}

/** What the agent is doing, while it does it.
 *
 * The alternative is a spinner for the several seconds a search takes, which
 * tells the user nothing and reads as a hang. Naming the step is also the
 * honest version of the product's claim: you can watch it search before it
 * answers, rather than taking "grounded in the docs" on trust.
 */
export function ToolTrail({ tools }: { tools: ToolActivity[] }) {
  const { t } = useI18n()
  if (tools.length === 0) return null

  return (
    <ul className="mb-3 flex flex-col gap-1.5">
      {tools.map((tool, index) => {
        const known = TOOLS[tool.name]
        const Icon = known?.icon ?? Search
        const running = tool.ok === undefined

        return (
          <li
            key={`${tool.name}-${index}`}
            className="text-muted-foreground flex items-center gap-2 text-xs"
          >
            {running ? (
              <Loader2 aria-hidden="true" className="text-brand-text size-3.5 animate-spin" />
            ) : tool.ok ? (
              <Icon aria-hidden="true" className="text-brand-text size-3.5" />
            ) : (
              <X aria-hidden="true" className="text-destructive size-3.5" />
            )}
            <span className={running ? 'animate-pulse' : undefined}>
              {known ? t(known.key) : tool.name}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

const formatDuration = (ms: number) => (ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`)

/** What the answer cost, under the answer.
 *
 * `steps === 0` means the semantic cache answered it and no model was called,
 * which is worth showing rather than hiding: it is the difference between a
 * cost claim and a cost proof. Cost itself only appears once the provider's
 * per-token prices are configured, so a zero here is an unset price, not a
 * free answer.
 */
export function RunFooter({ stats }: { stats: RunStats }) {
  const { t } = useI18n()
  const cached = stats.steps === 0
  const tokens = stats.inputTokens + stats.outputTokens

  return (
    <div className="text-muted-foreground mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[0.7rem]">
      {cached && (
        <span className="bg-brand-tint text-brand-text inline-flex items-center gap-1 rounded-[var(--radius-control)] px-1.5 py-0.5 font-medium">
          <Zap aria-hidden="true" className="size-3" />
          {t('chat.fromCache')}
        </span>
      )}
      <span className="tabular-nums">{formatDuration(stats.durationMs)}</span>
      {tokens > 0 && <span className="tabular-nums">{tokens.toLocaleString('en-US')} tokens</span>}
      {stats.costUsd > 0 && <span className="tabular-nums">${stats.costUsd.toFixed(4)}</span>}
    </div>
  )
}
