/** Turns a `search_documents` tool result into the sources shown under an answer.
 *
 * The block is built by `format_chunks` in app/tools/retriever.py and looks
 * like this, once per chunk:
 *
 *     <document title="..." section="..." url="...">
 *     ...content...
 *     </document>
 *
 * Everything inside it is HTML-escaped on the server, because those delimiters
 * are the only thing separating a document written by someone else from the
 * model's own instructions. Unescaping here is safe and necessary: the result
 * is placed in React text nodes, which escape again on the way to the DOM.
 * It must never be handed to `dangerouslySetInnerHTML`.
 */
export interface Source {
  /** 1-based, and the number actually printed in the citation chip. */
  index: number
  title: string
  section: string
  url: string
  excerpt: string
}

const DOCUMENT =
  /<document title="([^"]*)" section="([^"]*)" url="([^"]*)">\n([\s\S]*?)\n<\/document>/g

const ENTITIES: Record<string, string> = {
  '&amp;': '&',
  '&lt;': '<',
  '&gt;': '>',
  '&quot;': '"',
  '&#x27;': "'",
  '&#39;': "'",
}

const unescape = (text: string) => text.replace(/&(?:amp|lt|gt|quot|#x27|#39);/g, (m) => ENTITIES[m])

/** How much of a chunk a hover card can show before it stops being a preview. */
const EXCERPT_CHARS = 320

/** Numbering is assigned by `mergeSources`, which is the only thing that knows
 *  what an answer has already cited. */
type ParsedSource = Omit<Source, 'index'>

export function parseSources(toolResult: string): ParsedSource[] {
  return [...toolResult.matchAll(DOCUMENT)].map(([, title, section, url, content]) => {
    const text = unescape(content).trim()
    return {
      title: unescape(title),
      section: unescape(section),
      url: unescape(url),
      excerpt: text.length > EXCERPT_CHARS ? `${text.slice(0, EXCERPT_CHARS).trimEnd()}…` : text,
    }
  })
}

/** The same page can come back from two searches in one answer. Cite it once,
 *  keeping the number it was first given so the text never renumbers mid-read. */
export function mergeSources(existing: Source[], incoming: ParsedSource[]): Source[] {
  const seen = new Set(existing.map((source) => source.url))
  const added: Source[] = []

  for (const source of incoming) {
    if (source.url === '' || seen.has(source.url)) continue
    seen.add(source.url)
    added.push({ ...source, index: existing.length + added.length + 1 })
  }

  return added.length > 0 ? [...existing, ...added] : existing
}
