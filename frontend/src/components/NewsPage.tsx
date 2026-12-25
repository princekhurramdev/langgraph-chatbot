import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, History, Loader2, Newspaper, PanelLeftOpen, Search } from 'lucide-react'
import { useState } from 'react'
import { usePersistentState } from '../hooks/usePersistentState'
import { api, streamSSE } from '../lib/api'
import { cn } from '../lib/utils'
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
  // Blank topic = the server's default AI news search.
  const [topic, setTopic] = usePersistentState('news-topic', '')
  // A member's own summary: shown, but not saved, because saved news is shared by everyone.
  const [preview, setPreview] = useState<string | null>(null)
  const allowance = useQuery({ queryKey: ['allowance'], queryFn: api.allowance })
  const news = allowance.data?.items.news
  const usedUp = news?.left === 0 || allowance.data?.searches_left === 0
  // null = the latest saved summary; otherwise a past date picked from the history list.
  const [entry, setEntry] = useState<string | null>(null)
  const config = useQuery({ queryKey: ['config'], queryFn: api.config })
  const saved = useQuery({ queryKey: ['news', frequency, entry], queryFn: () => api.news(frequency, entry) })
  const entries = saved.data?.entries ?? []

  const fetchNews = async () => {
    setNotice(null)
    setPreview(null)
    setPhase({ kind: 'fetching', draft: '' })
    let draft = ''
    try {
      // The owner's summary is saved as soon as it is written; anyone else gets a preview.
      await streamSSE('/api/news/runs', { frequency, review: false, model, topic: topic.trim() || null }, (event, data) => {
        if (event === 'token') {
          draft += data.text
          setPhase({ kind: 'fetching', draft })
        }
        if (event === 'saved') setNotice({ tone: 'ok', text: `Saved to AINews/${frequency}/${data.entry}.md` })
        if (event === 'preview') {
          setPreview(data.summary)
          setNotice({ tone: 'info', text: 'This summary is only for you and is not saved. It disappears when you leave this page.' })
        }
        if (event === 'error') setNotice({ tone: 'error', text: data.message })
      })
    } catch (error) {
      setNotice({ tone: 'error', text: error instanceof Error ? error.message : String(error) })
    }
    setPhase({ kind: 'idle' })
    setEntry(null) // show the summary that was just saved
    void queryClient.invalidateQueries({ queryKey: ['news', frequency] })
    void queryClient.invalidateQueries({ queryKey: ['allowance'] })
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
          <p className="text-muted">
            {allowance.data && !allowance.data.owner
              ? 'Read the saved AI news summaries, or fetch a fresh one just for you.'
              : 'Fetch the latest AI news; each summary is saved by date in your AINews folder.'}
          </p>

          {/* Controls */}
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <div className="inline-flex rounded-full bg-surface p-1">
              {FREQUENCIES.map((f) => (
                <button
                  key={f}
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setPreview(null)
                    setNotice(null)
                    setFrequency(f)
                    setEntry(null)
                  }}
                  className={cn(
                    'rounded-full px-4 py-1.5 text-sm capitalize pointer-coarse:py-2 transition-colors disabled:opacity-60',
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
              disabled={busy || usedUp}
              className="ml-auto inline-flex w-full items-center justify-center gap-2 rounded-full sm:w-auto bg-accent px-5 py-2 text-sm font-medium text-white shadow-lg shadow-accent/25 transition-opacity hover:opacity-85 disabled:opacity-40"
            >
              <OrbLogo size={18} spinning={phase.kind === 'fetching'} className="ring-2 ring-white/70" />
              Fetch latest news
            </button>
          </div>

          <label className="mt-3 flex items-center gap-2 rounded-full border border-line bg-surface/40 px-4 py-2 text-sm focus-within:border-accent">
            <Search className="size-4 shrink-0 text-muted" />
            <span className="shrink-0 text-muted">Topic</span>
            <input
              value={topic}
              onChange={(event) => setTopic(event.target.value)}
              onKeyDown={(event) => event.key === 'Enter' && !busy && !usedUp && void fetchNews()}
              disabled={busy}
              maxLength={200}
              placeholder={config.data?.news_default_topic ?? 'AI technology news'}
              className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-faint disabled:opacity-60"
            />
            {topic && !busy && (
              <button type="button" onClick={() => setTopic('')} className="shrink-0 text-xs text-muted hover:text-fg">
                Reset
              </button>
            )}
          </label>

          {news && news.limit !== null && (
            <p className="mt-2 text-right text-xs text-faint">
              {allowance.data?.searches_left === 0
                ? "The app's web searches for today are used up."
                : `${news.left} of ${news.limit} news runs left today`}
            </p>
          )}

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

          {phase.kind === 'idle' && preview !== null && (
            <section className="mt-6 rounded-2xl border border-line p-4 sm:p-6">
              <NewsDigest content={preview} />
              <button type="button" onClick={() => setPreview(null)} className="mt-4 text-sm text-accent hover:underline">
                Back to the saved summary
              </button>
            </section>
          )}

          {/* Saved summary */}
          {phase.kind === 'idle' && preview === null && (
            <section className="mt-6">
              {saved.isLoading ? (
                <Loader2 className="size-5 animate-spin text-muted" />
              ) : saved.data?.markdown ? (
                <div className="rounded-2xl border border-line p-4 sm:p-6">
                  <div className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-faint">
                    <span>
                      Saved {new Date((saved.data.updated_at ?? 0) * 1000).toLocaleString()} · AINews/{frequency}/{saved.data.entry}.md
                    </span>
                    {entries.length > 1 && (
                      <label className="ml-auto inline-flex items-center gap-1.5">
                        <History className="size-3.5" />
                        <span className="sr-only">Show the summary from</span>
                        <select
                          value={saved.data.entry ?? ''}
                          onChange={(event) => setEntry(event.target.value === entries[0] ? null : event.target.value)}
                          className="rounded-lg border border-line bg-app px-2 py-1 text-xs text-fg outline-none dark:bg-surface"
                        >
                          {entries.map((date, index) => (
                            <option key={date} value={date}>
                              {date}
                              {index === 0 ? ' (latest)' : ''}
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
