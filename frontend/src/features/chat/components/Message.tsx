import { RefreshCw } from 'lucide-react'

import { SourceList } from '@/features/chat/components/Citations'
import { ClarifyChips } from '@/features/chat/components/ClarifyChips'
import { Markdown } from '@/features/chat/components/Markdown'
import { PlainText } from '@/features/chat/components/Markdown'
import { RunFooter, ToolTrail } from '@/features/chat/components/RunActivity'
import type { Turn } from '@/features/chat/hooks/useAgentStream'
import { useI18n } from '@/hooks/useI18n'
import type { TranslationKey } from '@/hooks/useI18n'

/** One turn.
 *
 * The two roles are deliberately asymmetric. The user's message is a compact
 * tinted bubble; the answer is full width on the page background, because it
 * carries code blocks, lists and a source list and a bubble would squeeze all
 * of them. This is also how a reader tells at a glance which text is theirs.
 */
export function Message({
  turn,
  streaming,
  onChooseOption,
  onRetry,
}: {
  turn: Turn
  /** True only for the last turn while tokens are still arriving. */
  streaming: boolean
  onChooseOption: (option: string) => void
  /** Ask again for this answer. Only ever passed for the last turn: an earlier
   *  one cannot be regenerated without invalidating everything after it. */
  onRetry?: () => void
}) {
  const { t } = useI18n()

  if (turn.role === 'user') {
    return (
      <article className="flex flex-col items-end gap-1.5">
        <div className="bg-brand-tint text-foreground max-w-[85%] rounded-[var(--radius)] px-4 py-2.5 text-[0.95rem]">
          {/* The user's own text. Never markdown - they did not ask for it to
              be interpreted, and it would be their markup either way. */}
          <PlainText>{turn.content}</PlainText>
        </div>

        {/* A question with no answer under it: the run was interrupted, or the
            page was reloaded while it was still arriving. Without this the
            question is a dead end - the only way forward is to type it again. */}
        {onRetry && <Retry onClick={onRetry} label="chat.askAgain" />}
      </article>
    )
  }

  const waiting = streaming && turn.content === ''

  return (
    <article className="max-w-full">
      <ToolTrail tools={turn.tools} />

      {turn.content !== '' && (
        <>
          <Markdown sources={turn.sources}>{turn.content}</Markdown>
          {streaming && (
            <span
              aria-hidden="true"
              className="bg-brand ms-0.5 inline-block h-4 w-0.5 animate-pulse align-middle"
            />
          )}
        </>
      )}

      {waiting && turn.tools.length === 0 && (
        <p className="text-muted-foreground animate-pulse text-sm">{t('chat.thinking')}</p>
      )}

      {turn.clarification && (
        <ClarifyChips
          clarification={turn.clarification}
          onChoose={onChooseOption}
          disabled={streaming}
        />
      )}

      {!streaming && <SourceList sources={turn.sources} />}

      {!streaming && (
        <div className="mt-2 flex items-center gap-3">
          {turn.stats && <RunFooter stats={turn.stats} />}
          {/* Beside the cost, because regenerating spends another question and
              the number saying so is right there. */}
          {onRetry && <Retry onClick={onRetry} label="chat.regenerate" />}
        </div>
      )}
    </article>
  )
}

function Retry({ onClick, label }: { onClick: () => void; label: TranslationKey }) {
  const { t } = useI18n()

  return (
    <button
      type="button"
      onClick={onClick}
      className="text-muted-foreground hover:text-brand-text focus-visible:ring-ring/60 flex cursor-pointer items-center gap-1.5 rounded-[var(--radius-control)] px-1.5 py-1 text-[0.7rem] transition-colors focus-visible:ring-2 focus-visible:outline-none"
    >
      <RefreshCw aria-hidden="true" className="size-3" />
      {t(label)}
    </button>
  )
}
