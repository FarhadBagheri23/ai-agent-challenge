import { Check, Copy } from 'lucide-react'
import { useState, type ComponentPropsWithoutRef, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'

import { CitationChip } from '@/features/chat/components/Citations'
import type { Source } from '@/features/chat/lib/sources'

/** Renders the model's answer.
 *
 * This component is the XSS boundary. `react-markdown` renders no raw HTML
 * unless `rehype-raw` is added - do not add it. Model output is untrusted
 * input: it is assembled from documentation pages written by other people and,
 * in the ticket path, from the user's own words echoed back. Everything here
 * reaches the DOM as React children, which escape on the way in.
 */
export function Markdown({ children, sources }: { children: string; sources: Source[] }) {
  // Citations are matched by URL, so a link the model invented finds nothing
  // here and renders as an ordinary external link rather than a numbered
  // citation. Fabricated sources cannot borrow the credibility of real ones.
  const byUrl = new Map(sources.map((source) => [source.url, source]))

  return (
    <div className="text-[0.95rem] leading-[1.85] break-words [&>*:first-child]:mt-0 [&>*:last-child]:mb-0">
      <ReactMarkdown
        components={{
          a({ href, children }) {
            const source = href ? byUrl.get(href) : undefined
            if (source) return <CitationChip source={source} />
            return (
              <a
                href={href}
                target="_blank"
                rel="noreferrer noopener"
                className="text-brand-text cursor-pointer underline decoration-dotted underline-offset-4"
              >
                {children}
              </a>
            )
          },

          p: ({ children }) => <p className="my-3">{children}</p>,
          ul: ({ children }) => <ul className="my-3 list-disc space-y-1 ps-5">{children}</ul>,
          ol: ({ children }) => <ol className="my-3 list-decimal space-y-1 ps-5">{children}</ol>,
          li: ({ children }) => <li className="ps-1">{children}</li>,
          h1: ({ children }) => <h3 className="mt-5 mb-2 text-base font-bold">{children}</h3>,
          h2: ({ children }) => <h3 className="mt-5 mb-2 text-base font-bold">{children}</h3>,
          h3: ({ children }) => <h4 className="mt-4 mb-2 font-semibold">{children}</h4>,
          strong: ({ children }) => <strong className="font-bold">{children}</strong>,
          hr: () => <hr className="border-border my-4" />,
          blockquote: ({ children }) => (
            <blockquote className="border-brand text-muted-foreground my-3 border-s-2 ps-3">
              {children}
            </blockquote>
          ),
          table: ({ children }) => (
            // Wide tables scroll inside their own box; the answer never does.
            <div className="my-3 overflow-x-auto">
              <table className="w-full text-sm">{children}</table>
            </div>
          ),
          th: ({ children }) => (
            <th className="border-border border-b px-2 py-1 text-start font-semibold">{children}</th>
          ),
          td: ({ children }) => <td className="border-border/60 border-b px-2 py-1">{children}</td>,
          code: CodeBlock,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  )
}

/** Inline identifiers stay inline. Fenced blocks get a copy button, because
 *  most of what this assistant returns is a command or a `liara.json` meant to
 *  be pasted, and re-typing it by hand is where the mistakes come from. */
function CodeBlock({ className, children, ...props }: ComponentPropsWithoutRef<'code'>) {
  const language = /language-(\w+)/.exec(className ?? '')?.[1]

  if (!language) {
    return (
      <code className="bg-muted rounded-[var(--radius-control)] px-1.5 py-0.5" {...props}>
        {children}
      </code>
    )
  }

  return (
    <span className="not-prose my-3 block">
      <span className="bg-muted/70 border-border flex items-center justify-between rounded-t-[var(--radius)] border border-b-0 px-3 py-1.5">
        <span className="text-muted-foreground font-mono text-[0.7rem] tracking-wide uppercase">
          {language}
        </span>
        <CopyButton value={String(children)} />
      </span>
      {/* dir="ltr": code is left-to-right even inside a Persian answer. */}
      <code
        dir="ltr"
        className="bg-muted/40 border-border block overflow-x-auto rounded-b-[var(--radius)] border p-3 text-start font-mono text-[0.8rem] leading-relaxed"
        {...props}
      >
        {children}
      </code>
    </span>
  )
}

function CopyButton({ value }: { value: string }) {
  const [copied, setCopied] = useState(false)

  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard.writeText(value.replace(/\n$/, ''))
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      }}
      aria-label={copied ? 'Copied' : 'Copy code'}
      className="text-muted-foreground hover:text-foreground focus-visible:ring-ring/60 cursor-pointer rounded-[var(--radius-control)] p-1 transition-colors focus-visible:ring-2 focus-visible:outline-none"
    >
      {copied ? (
        <Check aria-hidden="true" className="text-brand-text size-3.5" />
      ) : (
        <Copy aria-hidden="true" className="size-3.5" />
      )}
    </button>
  )
}

/** Shared by the panels that render plain text they must not interpret -
 *  a ticket draft quotes the user, and markdown in it would be theirs. */
export function PlainText({ children }: { children: ReactNode }) {
  return <span className="break-words whitespace-pre-wrap">{children}</span>
}
