/** Parse the AI News digest Markdown into blocks the news cards can show. */

export interface Story {
  title: string
  image?: string
  body: string[]
  link?: { label: string; href: string }
}

export type Block = { kind: 'title'; text: string } | { kind: 'date'; text: string } | { kind: 'story'; story: Story } | { kind: 'text'; text: string }

const IMAGE_LINE = /^!\[[^\]]*\]\((https?:\/\/[^)\s]+)\)\s*$/
const LINK_LINE = /^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)\s*$/

/** Split the digest Markdown into a title, date headings and one story per "#### Headline". */
export function parseDigest(markdown: string): Block[] {
  const blocks: Block[] = []
  let story: Story | null = null
  let loose: string[] = []

  const flushLoose = () => {
    const text = loose.join('\n').trim()
    if (text) blocks.push({ kind: 'text', text })
    loose = []
  }

  for (const raw of markdown.split('\n')) {
    const line = raw.trim()
    if (line.startsWith('# ')) {
      flushLoose()
      story = null
      blocks.push({ kind: 'title', text: line.slice(2) })
    } else if (line.startsWith('### ')) {
      flushLoose()
      story = null
      blocks.push({ kind: 'date', text: line.slice(4) })
    } else if (line.startsWith('#### ')) {
      flushLoose()
      story = { title: line.slice(5), body: [] }
      blocks.push({ kind: 'story', story })
    } else if (story) {
      const image = line.match(IMAGE_LINE)
      const link = line.match(LINK_LINE)
      if (image) story.image = image[1]
      else if (link) story.link = { label: link[1], href: link[2] }
      else if (!line.startsWith('![')) story.body.push(raw) // skip an image line that is still streaming in
    } else {
      loose.push(raw)
    }
  }
  flushLoose()
  return blocks
}
