import { useCallback, useEffect, useState } from 'react'

import { buttonVariants } from '@/components/ui/button'
import { listDocuments, uploadDocument } from '@/features/knowledge/api'
import { useI18n } from '@/hooks/useI18n'
import type { DocumentOut, DocumentStatus } from '@/types/api'

const BADGE: Record<DocumentStatus, string> = {
  pending: 'bg-muted text-muted-foreground',
  ready: 'bg-primary text-primary-foreground',
  failed: 'bg-destructive text-white',
  empty: 'bg-muted text-muted-foreground',
}

export function DocumentsPanel() {
  const { t } = useI18n()
  const [documents, setDocuments] = useState<DocumentOut[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      setDocuments((await listDocuments()).items)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t('error.generic'))
    }
  }, [t])

  useEffect(() => {
    void refresh()
    // Ingestion runs in a worker, so the list is stale until it finishes.
    const timer = setInterval(() => void refresh(), 5000)
    return () => clearInterval(timer)
  }, [refresh])

  async function onPick(file: File | undefined) {
    if (!file) return
    setBusy(true)
    setError(null)
    try {
      await uploadDocument(file)
      await refresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t('error.generic'))
    } finally {
      setBusy(false)
    }
  }

  return (
    // Its own gutter now that the shell no longer adds one. Still narrower than
    // the transcript: this is a list of filenames, not prose with code in it.
    <div className="mx-auto w-full max-w-2xl space-y-4 px-3 py-4 sm:px-4">
      <div className="flex items-center justify-between gap-4">
        <h2 className="text-lg font-medium">{t('knowledge.title')}</h2>
        {/* A label, styled as a button: the native file picker needs no JS and
            keeps keyboard and screen-reader behaviour for free. */}
        <label className={buttonVariants({ size: 'sm' })} aria-busy={busy}>
          {busy ? t('knowledge.uploading') : t('knowledge.upload')}
          <input
            type="file"
            className="sr-only"
            accept=".pdf,.docx,.md,.txt"
            disabled={busy}
            onChange={(event) => void onPick(event.target.files?.[0])}
          />
        </label>
      </div>
      <p className="text-muted-foreground text-xs">{t('knowledge.hint')}</p>

      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}

      {documents === null && <p className="text-muted-foreground text-sm">…</p>}
      {documents?.length === 0 && (
        <p className="text-muted-foreground text-sm">{t('knowledge.empty')}</p>
      )}

      <ul className="divide-border divide-y">
        {documents?.map((document) => (
          <li key={document.id} className="flex items-center justify-between gap-4 py-2">
            <span className="truncate text-sm">{document.filename}</span>
            <span className={`rounded px-2 py-0.5 text-xs ${BADGE[document.status]}`}>
              {t(`status.${document.status}`)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}
