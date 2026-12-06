import { describe, expect, it } from 'vitest'
import type { Item } from '../lib/api'
import { applyEvent, finishStreaming } from './useChat'

describe('applyEvent', () => {
  it('joins tokens into one streaming reply', () => {
    let items: Item[] = [{ role: 'user', content: 'hi' }]
    items = applyEvent(items, { event: 'token', data: { text: 'Hel' } })
    items = applyEvent(items, { event: 'token', data: { text: 'lo' } })
    expect(items).toEqual([
      { role: 'user', content: 'hi' },
      { role: 'assistant', content: 'Hello', streaming: true },
    ])
  })

  it('ends the reply when a tool runs, so later tokens start a new one', () => {
    let items: Item[] = applyEvent([], { event: 'token', data: { text: 'Searching' } })
    items = applyEvent(items, { event: 'tool_call', data: { role: 'tool_call', name: 'tavily_search', args: {} } })
    items = applyEvent(items, { event: 'token', data: { text: 'Answer' } })
    expect(items.map((item) => item.role)).toEqual(['assistant', 'tool_call', 'assistant'])
    expect(items[0]).toMatchObject({ content: 'Searching', streaming: false })
  })

  it('adds errors and ignores unknown events', () => {
    const items = applyEvent([], { event: 'error', data: { message: 'Boom' } })
    expect(items).toEqual([{ role: 'error', content: 'Boom' }])
    expect(applyEvent(items, { event: 'something-new', data: {} })).toBe(items)
  })

  it('finishStreaming marks streaming replies as done', () => {
    expect(finishStreaming([{ role: 'assistant', content: 'x', streaming: true }])).toEqual([{ role: 'assistant', content: 'x', streaming: false }])
  })
})
