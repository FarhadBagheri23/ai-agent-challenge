import { useCallback } from 'react'

import fa from '@/locales/fa.json'

export type TranslationKey = keyof typeof fa

/** Persian, and only Persian.
 *
 * Liara's documentation is Persian, the corpus is Persian and every question
 * the eval set was built from is Persian - so an English half of the interface
 * was a second set of strings to keep true about a product nobody would use in
 * English. It is deleted rather than left to drift.
 *
 * The document's `lang` and `dir` are in index.html, so the direction is right
 * in the first frame and no stored preference can flip it.
 *
 * ponytail: a dictionary lookup instead of i18next. One language and one flat
 * file do not need a framework; reach for one when a second language is
 * actually going to ship.
 */
export function useI18n() {
  const t = useCallback((key: TranslationKey) => fa[key] ?? key, [])
  return { t }
}
