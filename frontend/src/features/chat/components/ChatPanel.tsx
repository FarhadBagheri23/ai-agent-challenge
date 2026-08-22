import { AlertTriangle, PanelLeft, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Composer } from '@/features/chat/components/Composer'
import { ConversationList } from '@/features/chat/components/ConversationList'
import { EmptyState } from '@/features/chat/components/EmptyState'
import { Message } from '@/features/chat/components/Message'
import { TicketCard } from '@/features/chat/components/TicketCard'
import { useAgentStream } from '@/features/chat/hooks/useAgentStream'
import { useConversations } from '@/features/chat/hooks/useConversations'
import { useI18n } from '@/hooks/useI18n'
import { useSession } from '@/hooks/useSession'

export function ChatPanel() {
  const { t } = useI18n()
  const { session, refresh } = useSession()
  const me = session.status === 'signed-in' ? session.me : null

  // Scoped to the signed-in user, so two accounts on one browser keep separate
  // histories - which is the whole point of having two.
  const conversations = useConversations(me?.email ?? 'anonymous')
  const { list, activeId, turns, setTurns, persist, select, create, remove } = conversations

  const { streaming, error, confirmation, send, approve, reject, stop } = useAgentStream(
    activeId,
    setTurns,
  )

  const [draft, setDraft] = useState('')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const bottom = useRef<HTMLDivElement>(null)
  const wasStreaming = useRef(false)

  // Follow the answer as it streams. `block: 'end'` keeps the composer in view
  // rather than scrolling it off the bottom on short viewports.
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [turns, confirmation])

  useEffect(() => {
    if (wasStreaming.current === streaming) return
    const finished = wasStreaming.current && !streaming
    wasStreaming.current = streaming

    // Both edges. On the way *in*, so the question is already stored if the
    // page is reloaded while the answer is still arriving - otherwise a refresh
    // mid-answer loses the whole conversation and the sidebar stays empty. On
    // the way out, to store the answer.
    void persist()

    // Only on the way out: the quota is spent by a completed run, and a cached
    // answer spends none - which the client has no way to work out for itself.
    if (finished) void refresh()
  }, [streaming, persist, refresh])

  const spent = me !== null && me.remaining === 0

  function submit(message = draft) {
    const text = message.trim()
    if (!text || streaming || spent) return
    setDraft('')
    void send(text)
  }

  /** Answer the last question again.
   *
   * Only ever offered on the last turn. Regenerating something further up would
   * invalidate every answer after it, and quietly rewriting history a reader
   * has already acted on is worse than making them ask again.
   */
  function retry() {
    const question = turns.findLast((turn) => turn.role === 'user')?.content
    if (!question || streaming || spent) return
    void send(question, [], 'retry')
  }

  // Shown on the last turn only, and never while one is in flight or the
  // allowance is spent - a button that cannot work should not be there.
  const canRetry = !streaming && !spent && turns.length > 0

  function pick(id: string) {
    void select(id)
    setDrawerOpen(false)
  }

  const sidebar = (
    <ConversationList
      list={list}
      activeId={activeId}
      onSelect={pick}
      onCreate={() => {
        create()
        setDrawerOpen(false)
      }}
      onRemove={(id) => void remove(id)}
      busy={streaming}
    />
  )

  return (
    // Full width, not a centred slab. Centring the pair left dead space
    // outboard of the sidebar on a wide screen, which read as the sidebar
    // being oversized and the transcript being crowded. The sidebar is flush
    // to the edge; the transcript gets its own centred column inside whatever
    // is left, so text stays a readable width without wasting the screen.
    <div className="flex h-full w-full gap-3 ps-0 pe-3 sm:pe-4">
      {/* Always there from md up. Below that it would eat the transcript, so it
          becomes the drawer below. */}
      <aside className="hidden w-60 shrink-0 py-3 pe-1 ps-3 md:block">{sidebar}</aside>

      {drawerOpen && (
        <div className="fixed inset-0 z-40 md:hidden">
          <button
            type="button"
            aria-label={t('chat.closeConversations')}
            onClick={() => setDrawerOpen(false)}
            className="bg-background/80 absolute inset-0 cursor-default backdrop-blur-sm"
          />
          <div className="bg-card border-border absolute inset-y-0 start-0 flex w-72 max-w-[85vw] flex-col border-e p-3">
            <div className="mb-2 flex justify-end">
              <Button
                size="icon-sm"
                variant="ghost"
                onClick={() => setDrawerOpen(false)}
                aria-label={t('chat.closeConversations')}
                className="cursor-pointer"
              >
                <X aria-hidden="true" className="size-4" />
              </Button>
            </div>
            {sidebar}
          </div>
        </div>
      )}

      {/* min-w-0 so a wide code block scrolls inside itself instead of
          stretching this column past the viewport. max-w-5xl keeps the answer
          a readable measure on a wide monitor; mx-auto centres it in the space
          the sidebar leaves rather than pinning it to one edge. */}
      <div className="mx-auto flex h-full w-full min-w-0 max-w-5xl flex-1 flex-col ps-3 md:ps-0">
        <div className="flex items-center gap-2 pt-2 md:hidden">
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setDrawerOpen(true)}
            className="text-muted-foreground cursor-pointer"
          >
            <PanelLeft aria-hidden="true" className="size-4 rtl:-scale-x-100" />
            {t('chat.conversations')}
          </Button>
        </div>

        <div
          className="scroll-invisible flex-1 overflow-y-auto"
          aria-live="polite"
          aria-busy={streaming}
        >
          {turns.length === 0 ? (
            <EmptyState onPick={submit} />
          ) : (
            <div className="flex flex-col gap-7 py-4">
              {turns.map((turn, index) => (
                <Message
                  key={index}
                  turn={turn}
                  streaming={streaming && index === turns.length - 1}
                  onChooseOption={submit}
                  onRetry={canRetry && index === turns.length - 1 ? retry : undefined}
                />
              ))}
            </div>
          )}

          {confirmation && (
            <TicketCard
              confirmation={confirmation}
              onApprove={() => void approve()}
              onReject={reject}
              busy={streaming}
            />
          )}

          {error && (
            <p
              role="alert"
              className="text-destructive border-destructive/40 bg-destructive/10 mt-3 flex items-center gap-2 rounded-[var(--radius)] border p-3 text-sm"
            >
              <AlertTriangle aria-hidden="true" className="size-4 shrink-0" />
              {error}
            </p>
          )}

          <div ref={bottom} />
        </div>

        <div className="bg-background/80 sticky bottom-0 pt-3 pb-4 backdrop-blur">
          {spent ? (
            // Said plainly instead of letting them type a question and collect a
            // 429. The server refuses either way - this is the version that does
            // not waste the user's time first.
            <p
              role="status"
              className="border-warning/50 bg-card text-muted-foreground flex items-center gap-2 rounded-[var(--radius)] border p-3 text-sm"
            >
              <AlertTriangle aria-hidden="true" className="text-warning size-4 shrink-0" />
              {t('quota.spentBody')}
            </p>
          ) : (
            <Composer
              value={draft}
              onChange={setDraft}
              onSubmit={() => submit()}
              onStop={stop}
              streaming={streaming}
            />
          )}
        </div>
      </div>
    </div>
  )
}
