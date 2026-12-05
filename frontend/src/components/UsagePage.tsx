import { useQuery } from '@tanstack/react-query'
import { BarChart3, Loader2, PanelLeftOpen, RefreshCw } from 'lucide-react'
import { api, type UsageTotals } from '../lib/api'
import { IconButton } from './ui'

const KIND_LABELS: Record<string, string> = {
  chat: 'Chat',
  web: 'Web Search',
  docs: 'Chat with Docs',
  news: 'AI News',
  title: 'Chat titles',
}

const number = (value: number) => value.toLocaleString()

/** OpenAI tokens used by the app: today, the last 7 days, all time, and where they went. */
export function UsagePage({ sidebarOpen, onOpenSidebar }: { sidebarOpen: boolean; onOpenSidebar: () => void }) {
  const usage = useQuery({ queryKey: ['usage'], queryFn: api.usage, refetchOnWindowFocus: true })

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      <header className="flex h-14 shrink-0 items-center gap-2 px-3">
        {!sidebarOpen && (
          <IconButton onClick={onOpenSidebar} title="Open sidebar" aria-label="Open sidebar">
            <PanelLeftOpen className="size-5" />
          </IconButton>
        )}
        <div className="flex items-center gap-2 px-2 text-lg font-semibold">
          <BarChart3 className="size-5" /> Usage
        </div>
        <IconButton className="ml-auto" onClick={() => void usage.refetch()} title="Refresh" aria-label="Refresh">
          <RefreshCw className={usage.isFetching ? 'size-4 animate-spin' : 'size-4'} />
        </IconButton>
      </header>

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-4xl px-4 pt-2 pb-12">
          <p className="text-muted">
            OpenAI tokens used by chats, web searches, documents and AI News. Your OpenAI bill is based on these tokens;
            see your OpenAI dashboard for prices. Document embeddings and Tavily searches are not included.
          </p>

          {usage.isLoading ? (
            <Loader2 className="mt-6 size-5 animate-spin text-muted" />
          ) : usage.error ? (
            <div className="mt-6 rounded-xl bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-300">{String(usage.error)}</div>
          ) : usage.data ? (
            <>
              <div className="mt-6 grid gap-3 sm:grid-cols-3">
                <StatCard label="Today" totals={usage.data.today} />
                <StatCard label="Last 7 days" totals={usage.data.last_7_days} />
                <StatCard label="All time" totals={usage.data.all_time} />
              </div>
              <div className="mt-6 grid gap-4 md:grid-cols-2">
                <Breakdown title="By feature" rows={usage.data.by_kind.map((row) => ({ ...row, name: KIND_LABELS[row.name] ?? row.name }))} />
                <Breakdown title="By model" rows={usage.data.by_model} />
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  )
}

function StatCard({ label, totals }: { label: string; totals: UsageTotals }) {
  return (
    <div className="rounded-2xl border border-line bg-surface/40 p-4">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{number(totals.input_tokens + totals.output_tokens)}</div>
      <div className="text-xs text-faint">tokens · {number(totals.requests)} requests</div>
      <div className="mt-3 flex gap-4 text-xs text-muted tabular-nums">
        <span>In {number(totals.input_tokens)}</span>
        <span>Out {number(totals.output_tokens)}</span>
      </div>
    </div>
  )
}

function Breakdown({ title, rows }: { title: string; rows: (UsageTotals & { name: string })[] }) {
  const max = Math.max(1, ...rows.map((row) => row.input_tokens + row.output_tokens))
  return (
    <section className="rounded-2xl border border-line p-4">
      <h2 className="text-sm font-semibold">{title}</h2>
      {rows.length === 0 ? (
        <p className="mt-3 text-sm text-muted">No usage yet.</p>
      ) : (
        <ul className="mt-3 space-y-3">
          {rows.map((row) => {
            const total = row.input_tokens + row.output_tokens
            return (
              <li key={row.name}>
                <div className="flex justify-between gap-3 text-sm">
                  <span className="truncate">{row.name}</span>
                  <span className="shrink-0 text-muted tabular-nums">{number(total)}</span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-2">
                  <div className="h-full rounded-full bg-accent" style={{ width: `${(total / max) * 100}%` }} />
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
