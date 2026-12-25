import { AlertCircle } from 'lucide-react'
import type { Item } from '../lib/api'
import { CopyButton, Markdown } from './Markdown'
import { OrbLogo } from './OrbLogo'
import { ToolCallLine, ToolResult } from './ToolActivity'

export function Message({ item }: { item: Item }) {
  switch (item.role) {
    case 'user':
      return (
        <div className="flex justify-end animate-fade-up">
          <div className="max-w-[85%] rounded-3xl bg-surface-2 px-5 py-2.5 whitespace-pre-wrap sm:max-w-[70%]">{item.content}</div>
        </div>
      )
    case 'assistant':
      return (
        <div className="group flex gap-2.5 animate-fade-up sm:gap-4">
          <OrbLogo size={26} spinning={item.streaming} className="mt-1" />
          <div className="min-w-0 flex-1">
            <Markdown content={item.content} streaming={item.streaming} />
            {!item.streaming && (
              <div className="mt-2 flex opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 pointer-coarse:opacity-100">
                <CopyButton text={item.content} label="" className="rounded-md p-1.5 pointer-coarse:p-3 text-muted hover:bg-surface hover:text-fg" />
              </div>
            )}
          </div>
        </div>
      )
    case 'tool_call':
      return (
        <div className="pl-11">
          <ToolCallLine item={item} />
        </div>
      )
    case 'tool':
      return (
        <div className="pl-11">
          <ToolResult item={item} />
        </div>
      )
    case 'event':
      return <div className="text-center text-xs text-faint">{item.content}</div>
    case 'error':
      return (
        <div className="flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">
          <AlertCircle className="mt-0.5 size-4 shrink-0" />
          <span>{item.content}</span>
        </div>
      )
  }
}

export function ThinkingIndicator() {
  return (
    <div className="flex items-center gap-4">
      <OrbLogo size={26} spinning />
      <div className="flex gap-1">
        {[0, 150, 300].map((delay) => (
          <span key={delay} className="size-1.5 animate-bounce rounded-full bg-muted" style={{ animationDelay: `${delay}ms` }} />
        ))}
      </div>
    </div>
  )
}
