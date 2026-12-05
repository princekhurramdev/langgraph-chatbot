import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, History, Loader2, Newspaper, PanelLeftOpen } from 'lucide-react'
import { useEffect, useState } from 'react'
import { usePersistentState } from '../hooks/usePersistentState'
import { api, ApiError, streamSSE } from '../lib/api'
import { cn, formatCountdown } from '../lib/utils'
import { NewsDigest } from './NewsDigest'
import { OrbLogo } from './OrbLogo'
import { IconButton } from './ui'

const FREQUENCIES = ['daily', 'weekly', 'monthly'] as const
type Frequency = (typeof FREQUENCIES)[number]

type Phase =
  | { kind: 'idle' }
  | { kind: 'fetching'; draft: string }

export function NewsPage({ model, sidebarOpen, onOpenSidebar }: { model: string; sidebarOpen: boolean; onOpenSidebar: () => void }) {
  const queryClient = useQueryClient()
  const [frequency, setFrequency] = usePersistentState<Frequency>('news-frequency', 'daily')
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' })
  const [notice, setNotice] = useState<{ tone: 'ok' | 'info' | 'error'; text: string } | null>(null)
  const latest = useQuery({ queryKey: ['news', frequency], queryFn: () => api.news(frequency) })
  // "Past summaries": null shows the latest summary, otherwise a dated copy from AINews/history.
  const [selected, setSelected] = useState<string | null>(null)
  const history = useQuery({ queryKey: ['news-history', frequency], queryFn: () => api.newsHistory(frequency) })
  const past = useQuery({
    queryKey: ['news-history', frequency, selected],
    queryFn: () => api.newsHistoryEntry(frequency, selected!),
    enabled: selected !== null,
  })
  const saved = selected === null ? latest : past
  useEffect(() => setSelected(null), [frequency])
  // When the server says "try again later", keep the button disabled until then (per frequency).
  const [waitUntil, setWaitUntil] = useState<Partial<Record<Frequency, number>>>({})
  const [now, setNow] = useState(() => Date.now())
  const waitSeconds = Math.max(0, Math.ceil(((waitUntil[frequency] ?? 0) - now) / 1000))
  useEffect(() => {
    if (waitSeconds <= 0) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [waitSeconds])

  const fetchNews = async () => {
    setNotice(null)
    setPhase({ kind: 'fetching', draft: '' })
    let draft = ''
    try {
      // The summary is saved as soon as it is written.
      await streamSSE('/api/news/runs', { frequency, model }, (event, data) => {
        if (event === 'token') {
          draft += data.text
          setPhase({ kind: 'fetching', draft })
        }
        if (event === 'saved') setNotice({ tone: 'ok', text: `Saved to AINews/${frequency}_summary.md` })
        if (event === 'error') setNotice({ tone: 'error', text: data.message })
      })
    } catch (error) {
      if (error instanceof ApiError && error.retryAfter) {
        setNow(Date.now())
        setWaitUntil((prev) => ({ ...prev, [frequency]: Date.now() + error.retryAfter! * 1000 }))
      }
      setNotice({ tone: 'error', text: error instanceof Error ? error.message : String(error) })
    }
    setPhase({ kind: 'idle' })
    setSelected(null)
    void queryClient.invalidateQueries({ queryKey: ['news', frequency] })
    void queryClient.invalidateQueries({ queryKey: ['news-history', frequency] })
  }

  const busy = phase.kind === 'fetching'

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      <header className="flex h-14 shrink-0 items-center gap-2 px-3">
        {!sidebarOpen && (
          <IconButton onClick={onOpenSidebar} title="Open sidebar" aria-label="Open sidebar">
            <PanelLeftOpen className="size-5" />
          </IconButton>
        )}
        <div className="flex items-center gap-2 px-2 text-lg font-semibold">
          <Newspaper className="size-5" /> AI News
        </div>
      </header>

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-4xl px-4 pt-2 pb-12">
          <p className="text-muted">Fetch the latest AI news; the summary is saved to your AINews folder.</p>

          {/* Controls */}
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <div className="inline-flex rounded-full bg-surface p-1">
              {FREQUENCIES.map((f) => (
                <button
                  key={f}
                  type="button"
                  disabled={busy}
                  onClick={() => setFrequency(f)}
                  className={cn(
                    'rounded-full px-4 py-1.5 text-sm capitalize transition-colors disabled:opacity-60',
                    f === frequency ? 'bg-app font-medium shadow-sm dark:bg-surface-2' : 'text-muted hover:text-fg',
                  )}
                >
                  {f}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={fetchNews}
              disabled={busy || waitSeconds > 0}
              title={waitSeconds > 0 ? `Available again in ${waitSeconds}s` : undefined}
              className="ml-auto inline-flex items-center gap-2 rounded-full bg-accent px-5 py-2 text-sm font-medium text-white shadow-lg shadow-accent/25 transition-opacity hover:opacity-85 disabled:opacity-40"
            >
              <OrbLogo size={18} spinning={phase.kind === 'fetching'} className="ring-2 ring-white/70" />
              {waitSeconds > 0 ? `Try again in ${formatCountdown(waitSeconds)}` : 'Fetch latest news'}
            </button>
          </div>

          {notice && (
            <div
              className={cn(
                'mt-4 flex items-center gap-2 rounded-xl px-4 py-3 text-sm animate-fade-up',
                notice.tone === 'ok' && 'bg-accent/10 text-accent',
                notice.tone === 'info' && 'bg-surface text-muted',
                notice.tone === 'error' && 'bg-red-500/10 text-red-600 dark:text-red-300',
              )}
            >
              {notice.tone === 'ok' && <CheckCircle2 className="size-4" />}
              {notice.text}
            </div>
          )}

          {/* Streaming draft */}
          {phase.kind === 'fetching' && (
            <section className="mt-6 rounded-2xl border border-line p-5 animate-fade-up">
              <div className="mb-3 flex items-center gap-2 text-sm text-muted">
                <Loader2 className="size-4 animate-spin" />
                {phase.draft ? 'Writing the summary…' : 'Searching for the latest AI news…'}
              </div>
              {phase.draft && <NewsDigest content={phase.draft} streaming />}
            </section>
          )}

          {/* Saved summary */}
          {phase.kind === 'idle' && (
            <section className="mt-6">
              {saved.isLoading ? (
                <Loader2 className="size-5 animate-spin text-muted" />
              ) : saved.data?.markdown ? (
                <div className="rounded-2xl border border-line p-6">
                  <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-xs text-faint">
                    <span>
                      {selected === null ? 'Last saved' : 'Saved'} {new Date((saved.data.updated_at ?? 0) * 1000).toLocaleString()} ·{' '}
                      {selected === null ? `AINews/${frequency}_summary.md` : `AINews/history/${frequency}/${selected}.md`}
                    </span>
                    {(history.data?.length ?? 0) > 1 && (
                      <label className="inline-flex items-center gap-2">
                        <History className="size-3.5" />
                        <span className="sr-only">Past summaries</span>
                        <select
                          value={selected ?? ''}
                          onChange={(event) => setSelected(event.target.value || null)}
                          className="rounded-full border border-line bg-app px-3 py-1 text-xs text-fg outline-none focus:border-accent"
                        >
                          <option value="">Latest summary</option>
                          {history.data!.slice(1).map((entry) => (
                            <option key={entry.id} value={entry.id}>
                              {new Date(entry.updated_at * 1000).toLocaleString()}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                  </div>
                  <NewsDigest content={saved.data.markdown} />
                </div>
              ) : (
                <div className="rounded-2xl border border-dashed border-line p-10 text-center text-muted">
                  No {frequency} summary saved yet. Click <span className="text-fg">Fetch latest news</span> to create one.
                </div>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  )
}
