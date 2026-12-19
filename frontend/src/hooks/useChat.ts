import { useCallback, useEffect, useRef, useState } from 'react'
import { api, streamSSE, type Chat, type Item, type ToolApproval, type Usage } from '../lib/api'

interface StreamOptions {
  model: string
  askBeforeSearch: boolean
}

/** A reply being streamed for one chat. It keeps going when you switch to another chat. */
interface Run {
  controller: AbortController
  items: Item[]
  pending: ToolApproval | null
}

type StreamEvent = { event: string; data: any }

export const finishStreaming = (items: Item[]) =>
  items.map((item) => (item.role === 'assistant' && item.streaming ? { ...item, streaming: false } : item))

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error))

/** Apply one SSE event to a transcript. */
export function applyEvent(items: Item[], { event, data }: StreamEvent): Item[] {
  switch (event) {
    case 'token': {
      const last = items[items.length - 1]
      if (last?.role === 'assistant' && last.streaming) {
        return [...items.slice(0, -1), { ...last, content: last.content + data.text }]
      }
      return [...items, { role: 'assistant', content: data.text, streaming: true }]
    }
    case 'tool_call':
    case 'tool_result':
      return [...finishStreaming(items), data as Item]
    case 'error':
      return [...items, { role: 'error', content: data.message }]
    default:
      return items
  }
}

/**
 * State for the chat on screen: its transcript, a pending approval, uploaded documents and token usage.
 * Replies stream in the background per chat, so switching chats doesn't stop them; coming back to a
 * chat that is still answering shows the reply so far and keeps it updating.
 */
export function useChat(chatId: string | null, onChatsChanged: () => void) {
  const [items, setItems] = useState<Item[]>([])
  const [pending, setPending] = useState<ToolApproval | null>(null)
  const [documents, setDocuments] = useState<string[]>([])
  const [meta, setMeta] = useState<Chat | null>(null)
  const [usage, setUsage] = useState<Usage | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)

  const runsRef = useRef(new Map<string, Run>())
  const currentRef = useRef<string | null>(null) // the chat on screen
  const itemsRef = useRef<Item[]>([]) // mirror of `items`, readable inside callbacks
  const skipLoadRef = useRef<string | null>(null)

  const show = useCallback((next: Item[]) => {
    itemsRef.current = next
    setItems(next)
  }, [])

  /** Change a chat's transcript: its live run (if any) and the screen (if it is the chat on screen). */
  const update = useCallback(
    (id: string, change: (items: Item[]) => Item[]) => {
      const run = runsRef.current.get(id)
      if (run) run.items = change(run.items)
      if (currentRef.current === id) show(run ? run.items : change(itemsRef.current))
    },
    [show],
  )

  // Show the chat when switching to it: its live run if it is still answering, otherwise its saved history.
  useEffect(() => {
    currentRef.current = chatId
    if (chatId && skipLoadRef.current === chatId) {
      skipLoadRef.current = null // a chat just created on this page: keep what is already on screen
      return
    }
    const run = chatId ? runsRef.current.get(chatId) : undefined
    setPending(run?.pending ?? null)
    setBusy(!!run)
    setUsage(null)
    show(run ? run.items : [])
    if (!chatId) {
      setDocuments([])
      return
    }
    let cancelled = false
    setLoading(!run)
    api
      .history(chatId)
      .then((history) => {
        if (cancelled) return
        setMeta(history.chat)
        setDocuments(history.documents)
        setUsage(history.usage)
        if (!runsRef.current.has(chatId)) {
          show(history.items)
          setPending(history.pending)
        }
      })
      .catch((error: unknown) => !cancelled && show([{ role: 'error', content: errorText(error) }]))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [chatId, show])

  const run = useCallback(
    async (id: string, url: string, body: unknown) => {
      const controller = new AbortController()
      const live: Run = { controller, items: currentRef.current === id ? itemsRef.current : [], pending: null }
      runsRef.current.set(id, live)
      if (currentRef.current === id) setBusy(true)

      const onEvent = (event: string, data: any) => {
        if (event === 'interrupt' && data?.type === 'tool_approval') {
          live.pending = data
          if (currentRef.current === id) setPending(data)
        } else if (event === 'usage') {
          if (currentRef.current === id) setUsage(data)
        } else if (event === 'title') {
          onChatsChanged()
        } else {
          update(id, (items) => applyEvent(items, { event, data }))
        }
      }

      try {
        await streamSSE(url, body, onEvent, controller.signal)
      } catch (error) {
        const stopped = error instanceof DOMException && error.name === 'AbortError'
        update(id, (items) => [...items, stopped ? { role: 'event', content: 'Stopped' } : { role: 'error', content: errorText(error) }])
      } finally {
        update(id, finishStreaming)
        runsRef.current.delete(id)
        if (currentRef.current === id) setBusy(false)
        onChatsChanged()
      }
    },
    [update, onChatsChanged],
  )

  const send = useCallback(
    (id: string, content: string, options: StreamOptions) => {
      update(id, (items) => [...items, { role: 'user', content }])
      return run(id, `/api/chats/${id}/messages`, { content, model: options.model, ask_before_search: options.askBeforeSearch })
    },
    [run, update],
  )

  const resume = useCallback(
    (approved: boolean, options: StreamOptions) => {
      if (!chatId) return
      setPending(null)
      update(chatId, (items) => [...items, { role: 'event', content: approved ? 'Web search approved' : 'Web search declined' }])
      return run(chatId, `/api/chats/${chatId}/resume`, { approved, model: options.model, ask_before_search: options.askBeforeSearch })
    },
    [chatId, run, update],
  )

  return {
    /** The chat's details as returned with its history (covers chats not yet in the sidebar list). */
    meta,
    items,
    pending,
    documents,
    setDocuments,
    usage,
    loading,
    busy,
    send,
    resume,
    /** True while the given chat is still answering (possibly in the background). */
    isRunning: (id: string) => runsRef.current.has(id),
    stop: () => {
      if (currentRef.current) runsRef.current.get(currentRef.current)?.controller.abort()
    },
    pushItem: (item: Item) => show([...itemsRef.current, item]),
    /** Call before navigating to a chat created on this page, so its optimistic state isn't wiped by a reload. */
    adoptNewChat: (id: string) => {
      skipLoadRef.current = id
      currentRef.current = id
    },
  }
}
