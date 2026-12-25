import { Check, Copy, FileText } from 'lucide-react'
import { isValidElement, useState, type ReactNode } from 'react'
import ReactMarkdown, { type Components, type Options } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { copyText } from '../lib/clipboard'
import { rehypeHighlightCode } from '../lib/highlight'
import { cn } from '../lib/utils'

const CITE_HREF = '#cite'
// A code block in a language that isn't loaded is simply shown without colors.
const REHYPE_PLUGINS: NonNullable<Options['rehypePlugins']> = [rehypeHighlightCode]
// Citations from Chat with Docs, e.g. [report.pdf p.3] or [notes.txt]
const CITATION = /\[([^\]\n]+?\.(?:pdf|txt|md)(?: p\.\d+)?)\](?!\()/gi

function textOf(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join('')
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children)
  return ''
}

export function CopyButton({ text, label = 'Copy', className }: { text: string; label?: string; className?: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      type="button"
      onClick={() => {
        void copyText(text).then((done) => {
          if (!done) return
          setCopied(true)
          setTimeout(() => setCopied(false), 1500)
        })
      }}
      className={cn('inline-flex items-center gap-1.5 rounded-md text-xs transition-colors', className)}
      aria-label={label}
      title={label}
    >
      {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
      {label && <span>{copied ? 'Copied' : label}</span>}
    </button>
  )
}

const components: Components = {
  a({ href, children }) {
    if (href === CITE_HREF) {
      return (
        <span className="mx-0.5 inline-flex items-center gap-1 rounded-full bg-surface px-2 py-0.5 align-middle text-xs font-medium text-muted">
          <FileText className="size-3" />
          {children}
        </span>
      )
    }
    // Web search citations: [1](url) -> a small numbered chip that opens the source.
    if (/^\d{1,2}$/.test(textOf(children).trim())) {
      return (
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          title={href}
          className="cite-chip"
        >
          {children}
        </a>
      )
    }
    return (
      <a href={href} target="_blank" rel="noreferrer">
        {children}
      </a>
    )
  },
  pre({ children }) {
    const code = isValidElement<{ className?: string }>(children) ? children : null
    const language = code?.props.className?.match(/language-(\w+)/)?.[1] ?? 'text'
    return (
      <div className="my-4 overflow-hidden rounded-xl border border-line bg-[#0d0d0d]">
        <div className="flex items-center justify-between bg-[#2f2f2f] px-4 py-1.5 text-xs text-[#b4b4b4]">
          <span>{language}</span>
          <CopyButton text={textOf(children).replace(/\n$/, '')} className="text-[#b4b4b4] hover:text-white pointer-coarse:min-h-8 pointer-coarse:px-1" />
        </div>
        <pre className="overflow-x-auto p-4 text-[13px] leading-relaxed text-[#ececec]">{children}</pre>
      </div>
    )
  },
}

export function Markdown({ content, streaming, className }: { content: string; streaming?: boolean; className?: string }) {
  const withCitations = content.replace(CITATION, (_, cite: string) => `[${cite}](${CITE_HREF})`)
  return (
    <div className={cn('markdown', streaming && 'streaming', className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={REHYPE_PLUGINS} components={components}>
        {withCitations}
      </ReactMarkdown>
    </div>
  )
}
