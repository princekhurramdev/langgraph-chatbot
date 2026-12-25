export type Mode = 'chat' | 'web' | 'docs'

export interface User {
  id: string
  username: string
  email: string | null
}

/** Called when the server answers 401: the session ended (signed out elsewhere, expired, password reset). */
let onSignedOut: () => void = () => {}
export function setSignedOutHandler(handler: () => void) {
  onSignedOut = handler
}

/** A 401 from anywhere but the sign-in endpoints means the session is gone. */
function checkSession(url: string, status: number) {
  if (status === 401 && !url.startsWith('/api/auth/')) onSignedOut()
}

export interface Chat {
  id: string
  title: string
  mode: Mode
  model: string
  created_at: number
  updated_at: number
  instructions: string
}

/** Tokens used by a chat's replies; cost (USD) only when prices are set in app_config.ini. */
export interface Usage {
  input_tokens: number
  output_tokens: number
  total_tokens: number
  cost: number | null
}

export interface Config {
  models: string[]
  modes: { id: Mode; label: string; description: string }[]
  upload_types: string[]
  keys: { openai: boolean; tavily: boolean }
  news_default_topic: string
}

export type UsageKind = 'chat' | 'web' | 'docs' | 'uploads' | 'news'

/** What this account may still do today. A null limit means no limit. */
export interface Allowance {
  owner: boolean
  items: Record<UsageKind, { limit: number | null; left: number | null }>
  /** Web searches left for the whole app (shared by everyone). */
  searches_left: number | null
  message_chars: number | null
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

export interface NewsReview {
  type: 'news_review'
  frequency: string
  summary: string
}

export interface ChatHistory {
  chat: Chat
  items: Item[]
  pending: ToolApproval | null
  documents: string[]
  usage: Usage
}

export interface NewsFile {
  frequency: string
  /** The date (YYYY-MM-DD) of the summary shown, or null if none is saved. */
  entry: string | null
  /** Every saved date for this frequency, newest first. */
  entries: string[]
  markdown: string | null
  updated_at: number | null
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init)
  checkSession(url, response.status)
  if (!response.ok) throw new Error(await errorMessage(response))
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
  /** The signed-in user, or null when nobody is signed in. */
  me: async () => {
    const response = await fetch('/api/auth/me')
    if (response.status === 401) return null
    if (!response.ok) throw new Error(await errorMessage(response))
    return (await response.json()) as User
  },
  authStatus: () => request<{ has_users: boolean }>('/api/auth/status'),
  login: (login: string, password: string, remember: boolean) =>
    request<User>('/api/auth/login', json('POST', { login, password, remember })),
  register: (username: string, email: string, password: string, remember: boolean) =>
    request<User>('/api/auth/register', json('POST', { username, email, password, remember })),
  logout: () => request<void>('/api/auth/logout', { method: 'POST' }),
  config: () => request<Config>('/api/config'),
  chats: () => request<Chat[]>('/api/chats'),
  allowance: () => request<Allowance>('/api/usage'),
  createChat: (mode: Mode, model: string, instructions = '') =>
    request<Chat>('/api/chats', json('POST', { mode, model, instructions })),
  updateChat: (id: string, fields: Partial<Pick<Chat, 'title' | 'mode' | 'model' | 'instructions'>>) =>
    request<Chat>(`/api/chats/${id}`, json('PATCH', fields)),
  deleteChat: (id: string) => request<void>(`/api/chats/${id}`, { method: 'DELETE' }),
  history: (id: string) => request<ChatHistory>(`/api/chats/${id}/messages`),
  /** Upload files to a Docs chat. onProgress gets 0-100 while the files are sent (fetch can't report that). */
  uploadDocuments: (id: string, files: File[], onProgress?: (percent: number) => void) =>
    new Promise<{ documents: string[]; chunks: number }>((resolve, reject) => {
      const form = new FormData()
      files.forEach((file) => form.append('files', file))
      const xhr = new XMLHttpRequest()
      xhr.open('POST', `/api/chats/${id}/documents`)
      xhr.responseType = 'json'
      xhr.upload.onprogress = (event) => event.lengthComputable && onProgress?.(Math.round((event.loaded / event.total) * 100))
      xhr.onload = () => {
        checkSession('/api/chats', xhr.status)
        if (xhr.status >= 200 && xhr.status < 300) return resolve(xhr.response)
        const detail = xhr.response?.detail
        reject(new Error(typeof detail === 'string' ? detail : `${xhr.status} ${xhr.statusText}`))
      }
      xhr.onerror = () => reject(new Error('The upload failed. Is the server running?'))
      xhr.send(form)
    }),
  removeDocument: (id: string, name: string) =>
    request<{ documents: string[] }>(`/api/chats/${id}/documents/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  news: (frequency: string, entry?: string | null) =>
    request<NewsFile>(`/api/news/${frequency}${entry ? `?entry=${encodeURIComponent(entry)}` : ''}`),
  resumeNews: (runId: string, action: 'save' | 'discard', summary?: string) =>
    request<{ status: string; frequency: string }>(`/api/news/runs/${runId}/resume`, json('POST', { action, summary })),
}

export type StreamHandler = (event: string, data: any) => void

/** POST a JSON body and read the Server-Sent Events response, calling onEvent for each event. */
export async function streamSSE(url: string, body: unknown, onEvent: StreamHandler, signal?: AbortSignal) {
  const response = await fetch(url, { ...json('POST', body), signal })
  checkSession(url, response.status)
  if (!response.ok || !response.body) throw new Error(await errorMessage(response))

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
