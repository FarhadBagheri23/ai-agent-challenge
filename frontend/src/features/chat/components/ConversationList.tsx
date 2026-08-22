import { MessageSquare, Plus, Trash2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import type { Summary } from '@/features/chat/lib/conversations'
import { useI18n } from '@/hooks/useI18n'

/** Every conversation this account has, newest first.
 *
 * A plain list of buttons rather than a virtualised tree: the cap is 50 rows,
 * and 50 buttons is not a performance problem worth a library.
 */
export function ConversationList({
  list,
  activeId,
  onSelect,
  onCreate,
  onRemove,
  busy,
}: {
  list: Summary[]
  activeId: string
  onSelect: (id: string) => void
  onCreate: () => void
  onRemove: (id: string) => void
  /** A run is streaming. Switching away mid-answer would abandon it, so the
   *  list goes quiet until it settles rather than silently losing the answer. */
  busy: boolean
}) {
  const { t } = useI18n()

  return (
    <div className="flex h-full flex-col gap-2">
      <Button
        size="lg"
        variant="outline"
        onClick={onCreate}
        disabled={busy}
        className="h-12 w-full cursor-pointer justify-start gap-2.5 rounded-[var(--radius)] px-3 text-[0.9rem]"
      >
        <Plus aria-hidden="true" className="size-4" />
        {t('chat.newConversation')}
      </Button>

      {list.length === 0 ? (
        <p className="text-muted-foreground px-2 py-3 text-xs leading-relaxed">
          {t('chat.noConversations')}
        </p>
      ) : (
        <nav aria-label={t('chat.conversations')} className="scroll-invisible flex-1 overflow-y-auto">
          <ul className="flex flex-col gap-0.5">
            {list.map((conversation) => {
              const active = conversation.id === activeId
              return (
                <li key={conversation.id} className="group/row relative">
                  <button
                    type="button"
                    onClick={() => onSelect(conversation.id)}
                    disabled={busy}
                    aria-current={active}
                    // Roomier than a menu item: these are the user's own words,
                    // and a Persian title at 13px in a 32px row is a list you
                    // scan rather than read. min-h-12 also clears the 44px
                    // touch target once the drawer is open on a phone.
                    className={`flex min-h-12 w-full cursor-pointer items-center gap-2.5 rounded-[var(--radius)] px-3 py-2.5 pe-9 text-start text-[0.9rem] leading-snug transition-colors disabled:cursor-not-allowed ${
                      active
                        ? 'bg-brand-tint text-brand-text font-medium'
                        : 'text-muted-foreground hover:bg-muted/60 hover:text-foreground'
                    }`}
                  >
                    <MessageSquare aria-hidden="true" className="size-4 shrink-0" />
                    {/* min-w-0 so a long Persian title truncates instead of
                        pushing the delete button out of the row. */}
                    <span className="min-w-0 flex-1 truncate">{conversation.title}</span>
                  </button>

                  {/* Sits on top of the row rather than inside its button: a
                      button inside a button is invalid, and a click on delete
                      must not also select. */}
                  <button
                    type="button"
                    onClick={() => onRemove(conversation.id)}
                    disabled={busy}
                    aria-label={`${t('chat.deleteConversation')}: ${conversation.title}`}
                    className="text-muted-foreground hover:text-destructive focus-visible:ring-ring/60 absolute end-1.5 top-1/2 -translate-y-1/2 cursor-pointer rounded-[var(--radius-control)] p-1.5 opacity-0 transition-opacity group-hover/row:opacity-100 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:outline-none"
                  >
                    <Trash2 aria-hidden="true" className="size-4" />
                  </button>
                </li>
              )
            })}
          </ul>
        </nav>
      )}
    </div>
  )
}
