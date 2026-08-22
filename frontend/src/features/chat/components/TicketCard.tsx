import { FileCheck2, TicketPlus } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { PlainText } from '@/features/chat/components/Markdown'
import type { PendingConfirmation } from '@/features/chat/hooks/useAgentStream'
import { useI18n } from '@/hooks/useI18n'

/** `open_ticket`'s arguments. Validated by a Pydantic model on the server;
 *  this mirror exists so the card can read them without `any`. */
interface TicketDraft {
  summary?: string
  stack?: string
  docs_checked?: string[]
}

/** The escalation card - the moment the product admits it cannot answer.
 *
 * The list of pages already checked is the point of the whole feature. A ticket
 * that says "I searched these six pages and none of them cover it" is worth
 * more to Liara's support team than the question alone, and it is the only
 * honest way to show a user that "not in the docs" was a conclusion rather than
 * a shrug.
 *
 * Nothing is sent anywhere. The server drafts it, the human approves it, and
 * approval is an opaque id the server minted - the client cannot name a tool it
 * wants waved through.
 */
export function TicketCard({
  confirmation,
  onApprove,
  onReject,
  busy,
}: {
  confirmation: PendingConfirmation
  onApprove: () => void
  onReject: () => void
  busy: boolean
}) {
  const { t } = useI18n()
  const draft = confirmation.arguments as TicketDraft
  const checked = draft.docs_checked ?? []

  // Any other confirmable tool falls back to showing its arguments verbatim,
  // so a tool added later cannot be approved through an empty card.
  const isTicket = confirmation.tool === 'open_ticket'

  return (
    <div
      role="alertdialog"
      aria-labelledby="confirm-title"
      className="border-warning/50 bg-card mt-2 rounded-[var(--radius)] border p-4"
    >
      <div className="mb-3 flex items-center gap-2">
        <TicketPlus aria-hidden="true" className="text-warning size-4" />
        <h2 id="confirm-title" className="text-sm font-semibold">
          {isTicket ? t('ticket.title') : t('chat.confirmTitle')}
        </h2>
      </div>

      {isTicket ? (
        <div className="space-y-3 text-sm">
          <Field label={t('ticket.summary')}>
            {/* The user's own words, relayed back through the model. Plain
                text on purpose: markdown here would be the user's markdown. */}
            <PlainText>{draft.summary}</PlainText>
          </Field>

          {draft.stack && <Field label={t('ticket.stack')}>{draft.stack}</Field>}

          {checked.length > 0 && (
            <Field label={t('ticket.checked')}>
              <ul className="mt-1 space-y-1">
                {checked.map((title) => (
                  <li key={title} className="text-muted-foreground flex items-start gap-2 text-xs">
                    <FileCheck2 aria-hidden="true" className="text-brand-text mt-0.5 size-3.5 shrink-0" />
                    <PlainText>{title}</PlainText>
                  </li>
                ))}
              </ul>
            </Field>
          )}
        </div>
      ) : (
        <pre className="bg-muted overflow-x-auto rounded-[var(--radius-control)] p-2 text-xs" dir="ltr">
          {confirmation.tool}({JSON.stringify(confirmation.arguments, null, 2)})
        </pre>
      )}

      <p className="text-muted-foreground mt-3 text-xs">{t('ticket.hint')}</p>

      <div className="mt-3 flex gap-2">
        <Button size="lg" disabled={busy} onClick={onApprove} className="cursor-pointer">
          {t('ticket.approve')}
        </Button>
        <Button size="lg" variant="ghost" disabled={busy} onClick={onReject} className="cursor-pointer">
          {t('chat.reject')}
        </Button>
      </div>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <span className="text-muted-foreground block text-[0.7rem] font-medium tracking-wide uppercase">
        {label}
      </span>
      <div className="mt-0.5">{children}</div>
    </div>
  )
}
