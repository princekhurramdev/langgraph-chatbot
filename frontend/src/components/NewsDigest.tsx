import { ArrowUpRight, CalendarDays } from 'lucide-react'
import { useState } from 'react'
import { cn, domainOf } from '../lib/utils'
import { parseDigest, type Story } from '../lib/digest'
import { Markdown } from './Markdown'

/**
 * The AI News digest as cards: picture, headline, summary and a small "Read more" link.
 * Falls back to plain Markdown for summaries saved in the older one-line format.
 */
export function NewsDigest({ content, streaming }: { content: string; streaming?: boolean }) {
  if (!/^#### /m.test(content)) return <Markdown content={content} streaming={streaming} className="news-digest" />

  const blocks = parseDigest(content)
  return (
    <div className="@container space-y-4">
      {blocks.map((block, index) => {
        if (block.kind === 'title') return <h2 key={index} className="text-xl font-semibold tracking-tight">{block.text}</h2>
        if (block.kind === 'date')
          return (
            <div key={index} className="flex items-center gap-3 pt-2 text-xs font-medium text-muted">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1">
                <CalendarDays className="size-3.5" /> {block.text}
              </span>
              <span className="h-px flex-1 bg-line" />
            </div>
          )
        if (block.kind === 'text') return <Markdown key={index} content={block.text} className="news-digest" />
        return <StoryCard key={index} story={block.story} />
      })}
      {streaming && <span className="inline-block h-4 w-2 animate-pulse rounded-sm bg-accent/70" />}
    </div>
  )
}

function StoryCard({ story }: { story: Story }) {
  const [imageFailed, setImageFailed] = useState(false)
  const showImage = story.image && !imageFailed
  const site = story.link ? story.link.label.replace(/^Read more\s*[·:-]?\s*/i, '') || domainOf(story.link.href) : ''

  return (
    <article className="group flex flex-col overflow-hidden rounded-2xl border border-line bg-surface/40 transition-colors hover:border-accent/40 @xl:flex-row">
      {/* Only the article's own picture; a story without one shows text only. */}
      {showImage && (
        <a
          href={story.link?.href}
          target="_blank"
          rel="noreferrer"
          tabIndex={-1}
          aria-hidden
          className="relative block shrink-0 overflow-hidden bg-surface-2 @xl:w-56"
        >
          <img
            src={story.image}
            alt=""
            loading="lazy"
            referrerPolicy="no-referrer"
            onError={() => setImageFailed(true)}
            className="aspect-[16/9] h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.03] @xl:aspect-auto @xl:min-h-[150px]"
          />
        </a>
      )}

      <div className="flex min-w-0 flex-1 flex-col gap-2 p-4">
        <h3 className="text-[15px] leading-snug font-semibold">{story.title}</h3>
        <Markdown content={story.body.join('\n').trim()} className="text-sm leading-relaxed text-fg/85" />
        {story.link && (
          <a
            href={story.link.href}
            target="_blank"
            rel="noreferrer"
            className={cn(
              'mt-auto inline-flex w-fit items-center gap-1 rounded-full border border-line px-2.5 py-0.5 text-xs text-muted transition-colors',
              'hover:border-accent hover:text-accent',
            )}
          >
            Read more{site && ` · ${site}`}
            <ArrowUpRight className="size-3.5" />
          </a>
        )}
      </div>
    </article>
  )
}
