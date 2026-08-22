import { ArrowUp, Mic, Square } from 'lucide-react'
import { useEffect, useRef } from 'react'

import { Button } from '@/components/ui/button'
import { useSpeechRecognition } from '@/features/chat/hooks/useSpeechRecognition'
import { useI18n } from '@/hooks/useI18n'

/** Grows with the message, up to a point, then scrolls. */
const MAX_HEIGHT_PX = 160

/** Dictation locale. The docs are Persian and so are the questions; left unset
 *  the engine assumes the browser's UI language and returns nonsense. */
const SPEECH_LANG = 'fa-IR'

export function Composer({
  value,
  onChange,
  onSubmit,
  onStop,
  streaming,
}: {
  value: string
  onChange: (value: string) => void
  onSubmit: () => void
  onStop: () => void
  streaming: boolean
}) {
  const { t } = useI18n()
  const textarea = useRef<HTMLTextAreaElement>(null)

  // Dictation appends rather than replaces, so speaking twice builds one
  // message and a spoken phrase can be corrected by typing after it.
  const speech = useSpeechRecognition(SPEECH_LANG, (text) => {
    onChange(value ? `${value} ${text}`.trim() : text)
    textarea.current?.focus()
  })

  // Reset before measuring, or the box can only ever grow.
  useEffect(() => {
    const element = textarea.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${Math.min(element.scrollHeight, MAX_HEIGHT_PX)}px`
  }, [value])

  return (
    <form
      className="border-border bg-card focus-within:border-brand/60 flex items-end gap-2 rounded-[var(--radius)] border p-2 transition-colors"
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit()
      }}
    >
      <label htmlFor="prompt" className="sr-only">
        {t('chat.placeholder')}
      </label>
      <textarea
        id="prompt"
        ref={textarea}
        rows={1}
        value={value}
        placeholder={speech.listening ? t('chat.listening') : t('chat.placeholder')}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          // Enter sends, Shift+Enter breaks the line. IME composition must not
          // be interrupted, or every Persian keyboard that uses one sends early.
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault()
            onSubmit()
          }
        }}
        className="max-h-40 flex-1 resize-none bg-transparent px-2 py-2 text-[0.95rem] outline-none"
      />

      {/* Absent, not disabled, where the browser cannot do it: Firefox has no
          Web Speech API, and a greyed-out microphone explains nothing. */}
      {speech.supported && !streaming && (
        <Button
          type="button"
          size="icon-lg"
          variant="ghost"
          onClick={speech.toggle}
          aria-label={t(speech.listening ? 'chat.stopDictation' : 'chat.dictate')}
          aria-pressed={speech.listening}
          className="cursor-pointer"
        >
          <Mic
            aria-hidden="true"
            className={
              speech.listening ? 'text-destructive size-4 animate-pulse' : 'text-muted-foreground size-4'
            }
          />
        </Button>
      )}

      {streaming ? (
        <Button
          type="button"
          size="icon-lg"
          variant="secondary"
          onClick={onStop}
          aria-label={t('chat.stop')}
          className="cursor-pointer"
        >
          <Square aria-hidden="true" className="size-3.5 fill-current" />
        </Button>
      ) : (
        <Button
          type="submit"
          size="icon-lg"
          disabled={!value.trim()}
          aria-label={t('chat.send')}
          className="cursor-pointer"
        >
          <ArrowUp aria-hidden="true" className="size-4" />
        </Button>
      )}
    </form>
  )
}
