import { describe, expect, it } from 'vitest'
import { parseDigest } from './digest'
import { domainOf, formatCountdown } from './utils'

const DIGEST = `# Daily AI News Summary

### 2026-12-05

#### New model released

![New model released](https://cdn.example.com/pic.jpg)

The lab released a new model. It is faster.

[Read more · Example News](https://example.com/story)

#### Chip deal signed

A summary without a picture.

[Read more · Tech Daily](https://tech.example.org/chips)
`

describe('parseDigest', () => {
  it('splits the digest into a title, a date and one story per headline', () => {
    const blocks = parseDigest(DIGEST)
    expect(blocks.map((block) => block.kind)).toEqual(['title', 'date', 'story', 'story'])
    expect(blocks[0]).toEqual({ kind: 'title', text: 'Daily AI News Summary' })
    expect(blocks[1]).toEqual({ kind: 'date', text: '2026-12-05' })
  })

  it('reads the picture, summary and link of a story', () => {
    const story = parseDigest(DIGEST)[2]
    if (story.kind !== 'story') throw new Error('expected a story')
    expect(story.story.title).toBe('New model released')
    expect(story.story.image).toBe('https://cdn.example.com/pic.jpg')
    expect(story.story.body.join('\n').trim()).toBe('The lab released a new model. It is faster.')
    expect(story.story.link).toEqual({ label: 'Read more · Example News', href: 'https://example.com/story' })
  })

  it('leaves the picture out when the story has none', () => {
    const story = parseDigest(DIGEST)[3]
    if (story.kind !== 'story') throw new Error('expected a story')
    expect(story.story.image).toBeUndefined()
  })

  it('ignores an image line that is still streaming in', () => {
    const story = parseDigest('#### Headline\n\n![Head')[0]
    if (story.kind !== 'story') throw new Error('expected a story')
    expect(story.story.image).toBeUndefined()
    expect(story.story.body.join('').trim()).toBe('')
  })

  it('does not accept non-http links as pictures', () => {
    const story = parseDigest('#### Headline\n\n![x](javascript:alert(1))\n\nText')[0]
    if (story.kind !== 'story') throw new Error('expected a story')
    expect(story.story.image).toBeUndefined()
  })
})

describe('utils', () => {
  it('formats a countdown', () => {
    expect(formatCountdown(45)).toBe('45s')
    expect(formatCountdown(113)).toBe('1:53')
    expect(formatCountdown(300)).toBe('5:00')
  })

  it('shows the site of a link', () => {
    expect(domainOf('https://www.example.com/a/b')).toBe('example.com')
    expect(domainOf('not a url')).toBe('not a url')
  })
})
