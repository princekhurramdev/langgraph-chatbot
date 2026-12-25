import { FileText, Globe, Lightbulb, ListChecks, Loader2, Newspaper, Search, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, type ComponentProps } from 'react'
import type { Item, Mode, ToolApproval } from '../lib/api'
import { ApprovalCard } from './ApprovalCard'
import { Composer } from './Composer'
import { Message, ThinkingIndicator } from './Message'

const CHIPS: Record<Mode, { label: string; icon: LucideIcon; prompt: string }[]> = {
  chat: [
    { label: 'Brainstorm', icon: Lightbulb, prompt: 'Brainstorm 5 creative ideas for an AI side project.' },
    { label: 'Make a plan', icon: ListChecks, prompt: 'Make a step-by-step plan to learn LangGraph in two weeks.' },
    { label: 'Explain', icon: FileText, prompt: 'Explain how LangGraph agents work in simple terms.' },
  ],
  web: [
    { label: 'Latest AI news', icon: Newspaper, prompt: 'What are the most important AI headlines today?' },
    { label: 'Compare', icon: Search, prompt: 'Compare the newest open-source LLMs released this month.' },
    { label: 'Look it up', icon: Globe, prompt: 'What is the latest stable version of LangGraph?' },
  ],
  docs: [
    { label: 'Summarize', icon: FileText, prompt: 'Summarize my documents in a few bullet points.' },
    { label: 'Key dates', icon: ListChecks, prompt: 'List the key dates and deadlines in my documents.' },
    { label: 'Main points', icon: Lightbulb, prompt: 'What are the main points of my documents?' },
  ],
}

const PLACEHOLDERS: Record<Mode, string> = {
  chat: 'Ask Anything...',
  web: 'Ask Anything... I can search the web',
  docs: 'Ask about your documents...',
}

/** Web and document search steps stay off screen: only the question and the answer are shown. */
const isSearchActivity = (item: Item) =>
  item.role === 'tool_call' ||
  item.role === 'tool' ||
  (item.role === 'event' && item.content.startsWith('Web search '))

type ComposerPassThrough = Omit<ComponentProps<typeof Composer>, 'placeholder' | 'disabled' | 'tall'>

interface ChatViewProps extends ComposerPassThrough {
  items: Item[]
  pending: ToolApproval | null
  loading: boolean
  onDecide: (approved: boolean) => void
  /** What is left of today's allowance, or null when there is no limit. */
  hint: string | null
}

export function ChatView(props: ChatViewProps) {
  const { items, pending, busy, mode, loading, onDecide, hint, ...composerProps } = props
  const scrollRef = useRef<HTMLDivElement>(null)
  const stickRef = useRef(true)

  useEffect(() => {
    const el = scrollRef.current
    if (el && stickRef.current) el.scrollTo({ top: el.scrollHeight })
  }, [items, pending, busy])

  const needsDocs = mode === 'docs' && props.documents.length === 0
  const composer = (tall: boolean) => (
    <Composer
      {...composerProps}
      mode={mode}
      busy={busy}
      tall={tall}
      disabled={!!pending || needsDocs || props.uploading.length > 0}
      placeholder={
        pending ? 'Approve or deny the search above' : needsDocs ? 'Attach a PDF, TXT or MD file to start chatting with it' : PLACEHOLDERS[mode]
      }
    />
  )

  if (loading) {
    return (
      <div className="flex flex-1 items-center justify-center text-muted">
        <Loader2 className="size-6 animate-spin" />
      </div>
    )
  }

  if (items.length === 0 && !busy) {
    return (
      <div className="flex flex-1 flex-col overflow-y-auto px-4 pb-6 sm:px-6">
        <div className="flex flex-1 flex-col items-center justify-center gap-6 py-10 animate-fade-up [@media(max-height:500px)]:gap-2 [@media(max-height:500px)]:py-2">
          <div className="orb [@media(max-height:500px)]:hidden" />
          <h1 className="text-center text-2xl font-normal tracking-tight sm:text-[28px]">Ready to Create Something New?</h1>
        </div>

        <div className="mx-auto w-full max-w-[600px] animate-fade-up">
          <div className="mb-3 flex flex-wrap gap-2">
            {CHIPS[mode].map(({ label, icon: Icon, prompt }) => (
              <button
                key={label}
                type="button"
                disabled={needsDocs}
                onClick={() => props.onSend(prompt)}
                className="inline-flex items-center gap-2 rounded-full border border-line bg-frame/30 px-3.5 py-1.5 text-[13px] transition-colors hover:bg-surface disabled:opacity-40"
              >
                {label}
                <Icon className="size-4 text-muted" />
              </button>
            ))}
          </div>

          {composer(true)}
          {hint && <p className="mt-2 text-center text-xs text-faint">{hint}</p>}
        </div>
      </div>
    )
  }

  const last = items[items.length - 1]
  const thinking = busy && !(last?.role === 'assistant' && last.streaming)

  return (
    <>
      <div
        ref={scrollRef}
        onScroll={(event) => {
          const el = event.currentTarget
          stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
        }}
        className="flex-1 overflow-y-auto"
      >
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 pt-4 pb-10 sm:px-6">
          {items.map((item, index) => (isSearchActivity(item) ? null : <Message key={index} item={item} />))}
          {thinking && <ThinkingIndicator />}
          {pending && !busy && <ApprovalCard pending={pending} onDecide={onDecide} />}
        </div>
      </div>
      <div className="mx-auto w-full max-w-3xl px-4 pb-4 sm:px-6 [@media(max-height:500px)]:pb-1">
        {composer(false)}
        <p className="mt-2 text-center text-xs text-faint [@media(max-height:500px)]:mt-0.5">
          {hint}
          <span className="[@media(max-height:500px)]:hidden">{hint && ' · '}AI can make mistakes. Check important info.</span>
        </p>
      </div>
    </>
  )
}
