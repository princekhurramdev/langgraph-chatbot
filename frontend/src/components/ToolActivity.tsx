import { ChevronRight, FileSearch, Globe, Wrench } from 'lucide-react'
import { useState } from 'react'
import type { Item } from '../lib/api'
import { cn, domainOf } from '../lib/utils'

type ToolItem = Extract<Item, { role: 'tool' }>
type ToolCallItem = Extract<Item, { role: 'tool_call' }>

export function ToolCallLine({ item }: { item: ToolCallItem }) {
  const query = String(item.args.query ?? JSON.stringify(item.args))
  const isDocs = item.name === 'search_documents'
  const Icon = isDocs ? FileSearch : Globe
  return (
    <div className="flex items-center gap-2 text-sm text-muted">
      <Icon className="size-4 shrink-0" />
      <span className="truncate">
        {isDocs ? 'Searching your documents for' : 'Searching the web for'} <span className="text-fg">“{query}”</span>
      </span>
    </div>
  )
}

export function ToolResult({ item }: { item: ToolItem }) {
  const [open, setOpen] = useState(false)
  const count = item.kind === 'web' ? item.sources?.length ?? 0 : item.kind === 'docs' ? item.passages?.length ?? 0 : 0
  const label =
    item.kind === 'web'
      ? `Searched the web · ${count} source${count === 1 ? '' : 's'}`
      : item.kind === 'docs'
        ? `Read ${count} passage${count === 1 ? '' : 's'} from your documents`
        : `Used ${item.name}`
  const Icon = item.kind === 'web' ? Globe : item.kind === 'docs' ? FileSearch : Wrench

  return (
    <div className="animate-fade-up">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="group flex items-center gap-2 rounded-lg py-1 text-sm text-muted transition-colors hover:text-fg"
      >
        <Icon className="size-4" />
        <span>{label}</span>
        <ChevronRight className={cn('size-4 transition-transform', open && 'rotate-90')} />
      </button>

      {open && (
        <div className="mt-2 grid gap-2">
          {item.kind === 'web' && (
            <div className="grid gap-2 sm:grid-cols-2">
              {item.sources?.map((source) => (
                <a
                  key={source.url}
                  href={source.url}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-xl border border-line bg-surface/60 p-3 transition-colors hover:bg-surface"
                >
                  <div className="flex items-center gap-2 text-xs text-muted">
                    <span className="flex size-4 items-center justify-center rounded-full bg-surface-2 text-[9px] font-semibold uppercase">
                      {domainOf(source.url).charAt(0)}
                    </span>
                    {domainOf(source.url)}
                  </div>
                  <div className="mt-1 line-clamp-2 text-sm font-medium">{source.title}</div>
                  <div className="mt-1 line-clamp-2 text-xs text-muted">{source.snippet}</div>
                </a>
              ))}
            </div>
          )}
          {item.kind === 'docs' &&
            item.passages?.map((passage, index) => (
              <div key={index} className="rounded-xl border border-line bg-surface/60 p-3">
                <div className="text-xs font-medium text-muted">{passage.citation}</div>
                <div className="mt-1 line-clamp-4 whitespace-pre-wrap text-sm">{passage.text}</div>
              </div>
            ))}
          {(item.kind === 'other' || item.text) && (
            <pre className="max-h-64 overflow-auto rounded-xl border border-line bg-surface/60 p-3 text-xs whitespace-pre-wrap">
              {item.text}
            </pre>
          )}
        </div>
      )}
    </div>
  )
}
