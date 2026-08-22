import type { Clarification } from '@/features/chat/hooks/useAgentStream'

/** The agent asking rather than guessing.
 *
 * `ask_clarification` needs no reply plumbing: its `question` and `options`
 * arrive on the `tool_start` event the stream already delivers, and choosing an
 * option just sends that option as the next message. So the most agentic
 * behaviour in the product costs the frontend one component and no new
 * endpoint.
 */
export function ClarifyChips({
  clarification,
  onChoose,
  disabled,
}: {
  clarification: Clarification
  onChoose: (option: string) => void
  disabled: boolean
}) {
  return (
    <div className="border-brand/40 bg-brand-tint/40 mt-3 rounded-[var(--radius)] border p-3">
      <p className="mb-3 text-sm font-medium">{clarification.question}</p>
      <div className="flex flex-wrap gap-2">
        {clarification.options.map((option) => (
          <button
            key={option}
            type="button"
            disabled={disabled}
            onClick={() => onChoose(option)}
            /* 44px minimum touch target: py-2 + text line-height clears it. */
            className="border-border bg-card hover:border-brand hover:text-brand-text focus-visible:ring-ring/60 min-h-11 cursor-pointer rounded-[var(--radius-control)] border px-3 py-2 text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50"
          >
            {option}
          </button>
        ))}
      </div>
    </div>
  )
}
