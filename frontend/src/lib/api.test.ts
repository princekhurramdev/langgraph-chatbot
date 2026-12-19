import { afterEach, describe, expect, it, vi } from 'vitest'
import { streamSSE } from './api'

/** A fetch Response whose body arrives in the given pieces, like a real network stream. */
function streamingResponse(pieces: string[], status = 200) {
  const encoder = new TextEncoder()
  const body = new ReadableStream({
    start(controller) {
      pieces.forEach((piece) => controller.enqueue(encoder.encode(piece)))
      controller.close()
    },
  })
  return new Response(body, { status, headers: { 'Content-Type': 'text/event-stream' } })
}

afterEach(() => vi.unstubAllGlobals())

describe('streamSSE', () => {
  it('parses events, even when one is split across network chunks', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => streamingResponse(['event: token\ndata: {"text":"Hel', 'lo"}\n\nevent: done\ndata: {}\n\n'])))
    const events: [string, unknown][] = []
    await streamSSE('/api/x', {}, (event, data) => events.push([event, data]))
    expect(events).toEqual([
      ['token', { text: 'Hello' }],
      ['done', {}],
    ])
  })

  it('keeps non-ASCII text intact', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => streamingResponse(['event: token\ndata: {"text":"سلام 👋"}\n\n'])))
    const events: unknown[] = []
    await streamSSE('/api/x', {}, (_event, data) => events.push(data))
    expect(events).toEqual([{ text: 'سلام 👋' }])
  })

  it('throws the server error message', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail: 'This chat is still answering.' }), { status: 409 })))
    await expect(streamSSE('/api/x', {}, () => {})).rejects.toThrow('This chat is still answering.')
  })
})
