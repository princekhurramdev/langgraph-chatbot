import { useCallback, useEffect, useRef, useState } from 'react'
import { api, streamSSE, type Chat, type Item, type ToolApproval } from '../lib/api'

interface StreamOptions {
  model: string
  askBeforeSearch: boolean
}

/**
 * State for one chat: its transcript, a pending approval, uploaded documents,
 * and the live SSE stream (send / resume / stop).
 */
export function useChat(chatId: string | null, onChatsChanged: () => void) {
  const [items, setItems] = useState<Item[]>([])
  const [pending, setPending] = useState<ToolApproval | null>(null)
  const [documents, setDocuments] = useState<string[]>([])
  const [meta, setMeta] = useState<Chat | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const skipLoadRef = useRef<string | null>(null)

  // Load history when switching chats (skipped for a chat we just created locally).
  useEffect(() => {
    if (chatId && skipLoadRef.current === chatId) {
      skipLoadRef.current = null // keep the stream that is already running for this new chat
      return
    }
    abortRef.current?.abort()
    setPending(null)
    if (!chatId) {
      setItems([])
      setDocuments([])
      return
    }
    let cancelled = false
    setLoading(true)
    setItems([])
    api
      .history(chatId)
      .then((history) => {
        if (cancelled) return
        setMeta(history.chat)
        setItems(history.items)
        setPending(history.pending)
        setDocuments(history.documents)
      })
      .catch((error: Error) => !cancelled && setItems([{ role: 'error', content: error.message }]))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [chatId])

  const finishStreaming = () =>
    setItems((prev) => prev.map((item) => (item.role === 'assistant' && item.streaming ? { ...item, streaming: false } : item)))

  const handleEvent = useCallback(
    (event: string, data: any) => {
      switch (event) {
        case 'token':
          setItems((prev) => {
            const last = prev[prev.length - 1]
            if (last?.role === 'assistant' && last.streaming) {
              return [...prev.slice(0, -1), { ...last, content: last.content + data.text }]
            }
            return [...prev, { role: 'assistant', content: data.text, streaming: true }]
          })
          break
        case 'tool_call':
        case 'tool_result':
          finishStreaming()
          setItems((prev) => [...prev, data as Item])
          break
        case 'interrupt':
          if (data?.type === 'tool_approval') setPending(data)
          break
        case 'title':
          onChatsChanged()
          break
        case 'error':
          setItems((prev) => [...prev, { role: 'error', content: data.message }])
          break
      }
    },
    [onChatsChanged],
  )

  const run = useCallback(
    async (url: string, body: unknown) => {
      const controller = new AbortController()
      abortRef.current = controller
      setBusy(true)
      try {
        await streamSSE(url, body, handleEvent, controller.signal)
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error)
        const stopped = error instanceof DOMException && error.name === 'AbortError'
        setItems((prev) => [...prev, stopped ? { role: 'event', content: 'Stopped' } : { role: 'error', content: message }])
      } finally {
        finishStreaming()
        setBusy(false)
        abortRef.current = null
        onChatsChanged()
      }
    },
    [handleEvent, onChatsChanged],
  )

  const send = useCallback(
    (id: string, content: string, options: StreamOptions) => {
      setItems((prev) => [...prev, { role: 'user', content }])
      return run(`/api/chats/${id}/messages`, { content, model: options.model, ask_before_search: options.askBeforeSearch })
    },
    [run],
  )

  const resume = useCallback(
    (approved: boolean, options: StreamOptions) => {
      if (!chatId) return
      setPending(null)
      setItems((prev) => [...prev, { role: 'event', content: approved ? 'Web search approved' : 'Web search declined' }])
      return run(`/api/chats/${chatId}/resume`, { approved, model: options.model, ask_before_search: options.askBeforeSearch })
    },
    [chatId, run],
  )

  return {
    /** The chat's details as returned with its history (covers chats not yet in the sidebar list). */
    meta,
    items,
    pending,
    documents,
    setDocuments,
    loading,
    busy,
    send,
    resume,
    stop: () => abortRef.current?.abort(),
    pushItem: (item: Item) => setItems((prev) => [...prev, item]),
    /** Call before navigating to a chat created on this page, so its optimistic state isn't wiped by a reload. */
    adoptNewChat: (id: string) => {
      skipLoadRef.current = id
    },
  }
}
