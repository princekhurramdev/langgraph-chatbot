export type Mode = 'chat' | 'web' | 'docs'

export interface Chat {
  id: string
  title: string
  mode: Mode
  model: string
  created_at: number
  updated_at: number
}

export interface Config {
  models: string[]
  modes: { id: Mode; label: string; description: string }[]
  upload_types: string[]
  keys: { openai: boolean; tavily: boolean }
  /** Login with Supabase; both values are public and safe in the browser. */
  auth: { enabled: boolean; supabase_url: string | null; publishable_key: string | null }
}

export interface Source {
  title: string
  url: string
  snippet: string
}

export interface Passage {
  citation: string
  text: string
}

export type Item =
  | { role: 'user'; content: string }
  | { role: 'assistant'; content: string; streaming?: boolean }
  | { role: 'tool_call'; name: string; args: Record<string, unknown> }
  | {
      role: 'tool'
      kind: 'web' | 'docs' | 'other'
      name: string
      query?: string
      sources?: Source[]
      passages?: Passage[]
      text?: string
    }
  | { role: 'event'; content: string }
  | { role: 'error'; content: string }

export interface ToolApproval {
  type: 'tool_approval'
  tool_calls: { name: string; args: Record<string, unknown> }[]
}

export interface ChatHistory {
  chat: Chat
  items: Item[]
  pending: ToolApproval | null
  documents: string[]
}

export interface UsageTotals {
  requests: number
  input_tokens: number
  output_tokens: number
}

export interface Usage {
  today: UsageTotals
  last_7_days: UsageTotals
  all_time: UsageTotals
  by_model: (UsageTotals & { name: string })[]
  by_kind: (UsageTotals & { name: string })[]
}

export interface NewsFile {
  frequency: string
  markdown: string | null
  updated_at: number | null
  /** Where the summary is kept: a file path, or the Supabase table. */
  location?: string | null
}

/** The API's address. Empty = same site (dev proxy, or FastAPI serving the built app); on Vercel, the Render URL. */
export const API_BASE = (import.meta.env.VITE_API_URL ?? '').replace(/\/+$/, '')

let getToken: () => Promise<string | null> = async () => null
let onUnauthorized: () => void = () => {}

/** Called by the sign-in gate: how to get the current access token, and what to do when the server rejects it. */
export function setAuth(tokenSource: () => Promise<string | null>, unauthorized: () => void) {
  getToken = tokenSource
  onUnauthorized = unauthorized
}

/** fetch() against the API with the sign-in token attached. */
async function apiFetch(url: string, init: RequestInit = {}) {
  const token = await getToken()
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(API_BASE + url, { ...init, headers })
  if (response.status === 401 && token) onUnauthorized()
  return response
}

/** An error from the server; `retryAfter` (seconds) is set when a usage limit was reached (HTTP 429). */
export class ApiError extends Error {
  readonly status: number
  readonly retryAfter?: number

  constructor(message: string, status: number, retryAfter?: number) {
    super(message)
    this.status = status
    this.retryAfter = retryAfter
  }
}

async function apiError(response: Response) {
  const retryAfter = Number(response.headers.get('Retry-After')) || undefined
  return new ApiError(await errorMessage(response), response.status, retryAfter)
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(url, init)
  if (!response.ok) throw await apiError(response)
  return (response.status === 204 ? undefined : await response.json()) as T
}

async function errorMessage(response: Response) {
  try {
    const body = await response.json()
    return typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
  } catch {
    return `${response.status} ${response.statusText}`
  }
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const api = {
  config: () => request<Config>('/api/config'),
  chats: () => request<Chat[]>('/api/chats'),
  createChat: (mode: Mode, model: string) => request<Chat>('/api/chats', json('POST', { mode, model })),
  updateChat: (id: string, fields: Partial<Pick<Chat, 'title' | 'mode' | 'model'>>) =>
    request<Chat>(`/api/chats/${id}`, json('PATCH', fields)),
  deleteChat: (id: string) => request<void>(`/api/chats/${id}`, { method: 'DELETE' }),
  history: (id: string) => request<ChatHistory>(`/api/chats/${id}/messages`),
  removeDocument: (id: string, name: string) =>
    request<{ documents: string[] }>(`/api/chats/${id}/documents/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  uploadDocuments: (id: string, files: File[]) => {
    const form = new FormData()
    files.forEach((file) => form.append('files', file))
    return request<{ documents: string[]; chunks: number }>(`/api/chats/${id}/documents`, {
      method: 'POST',
      body: form,
    })
  },
  usage: () => request<Usage>('/api/usage'),
  news: (frequency: string) => request<NewsFile>(`/api/news/${frequency}`),
  newsHistory: (frequency: string) => request<{ id: string; updated_at: number }[]>(`/api/news/${frequency}/history`),
  newsHistoryEntry: (frequency: string, id: string) => request<NewsFile>(`/api/news/${frequency}/history/${id}`),
}

export type StreamHandler = (event: string, data: any) => void

/** POST a JSON body and read the Server-Sent Events response, calling onEvent for each event. */
export async function streamSSE(url: string, body: unknown, onEvent: StreamHandler, signal?: AbortSignal) {
  const response = await apiFetch(url, { ...json('POST', body), signal })
  if (!response.ok || !response.body) throw await apiError(response)

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    let boundary: number
    while ((boundary = buffer.indexOf('\n\n')) >= 0) {
      const block = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      let event = 'message'
      let data = ''
      for (const line of block.split('\n')) {
        if (line.startsWith('event: ')) event = line.slice(7)
        else if (line.startsWith('data: ')) data += line.slice(6)
      }
      onEvent(event, data ? JSON.parse(data) : null)
    }
  }
}
