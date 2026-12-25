import { useQuery, useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import { ChatView } from './components/ChatView'
import { InstructionsDialog } from './components/InstructionsDialog'
import { Sidebar } from './components/Sidebar'
import { TopBar } from './components/TopBar'
import { useChat } from './hooks/useChat'
import { usePersistentState } from './hooks/usePersistentState'
import { navigate, useRoute } from './hooks/useRoute'
import { useTheme } from './hooks/useTheme'
import { api, type Chat, type Item, type Mode, type User } from './lib/api'
import { allowanceHint } from './lib/allowance'
import { cn } from './lib/utils'

// The News page loads only when opened, keeping the first download smaller.
const NewsPage = lazy(() => import('./components/NewsPage').then((module) => ({ default: module.NewsPage })))

function useIsDesktop() {
  const query = '(min-width: 768px)'
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const media = window.matchMedia(query)
    const onChange = () => setMatches(media.matches)
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])
  return matches
}

function exportMarkdown(title: string, items: Item[]) {
  const lines = [`# ${title}`, '']
  for (const item of items) {
    if (item.role === 'user') lines.push('## You', '', item.content, '')
    else if (item.role === 'assistant') lines.push('## Assistant', '', item.content, '')
    else if (item.role === 'tool' && item.kind === 'web')
      lines.push(`> Sources: ${(item.sources ?? []).map((s) => `[${s.title}](${s.url})`).join(', ')}`, '')
  }
  const url = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/markdown' }))
  const link = Object.assign(document.createElement('a'), { href: url, download: `${title.replace(/[^\w\- ]+/g, '').trim() || 'chat'}.md` })
  link.click()
  URL.revokeObjectURL(url)
}

export default function App({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const route = useRoute()
  const queryClient = useQueryClient()
  const { theme, toggle: toggleTheme } = useTheme()
  const isDesktop = useIsDesktop()

  const config = useQuery({ queryKey: ['config'], queryFn: api.config })
  const chats = useQuery({ queryKey: ['chats'], queryFn: api.chats })
  const allowance = useQuery({ queryKey: ['allowance'], queryFn: api.allowance })

  const [desktopSidebar, setDesktopSidebar] = usePersistentState('sidebar-open', true)
  const [mobileSidebar, setMobileSidebar] = useState(false)
  const sidebarOpen = isDesktop ? desktopSidebar : mobileSidebar
  const setSidebarOpen = isDesktop ? setDesktopSidebar : setMobileSidebar

  const [draftMode, setDraftMode] = usePersistentState<Mode>('mode', 'chat')
  // A model picked on the empty page applies to the next new chat only; otherwise new chats use the default (first) model.
  const [draftModel, setDraftModel] = useState('')
  const [askBeforeSearch, setAskBeforeSearch] = usePersistentState('ask-before-search', true)
  const [uploading, setUploading] = useState<string[]>([])
  const [uploadProgress, setUploadProgress] = useState(0)
  // Instructions typed on the empty page are used when that chat is created.
  const [draftInstructions, setDraftInstructions] = useState('')
  const [editingInstructions, setEditingInstructions] = useState(false)

  const chatId = route.page === 'chat' ? route.chatId : null
  // Runs after every reply and upload, so the remaining daily allowance is refreshed with the list.
  const refreshChats = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['chats'] })
    void queryClient.invalidateQueries({ queryKey: ['allowance'] })
  }, [queryClient])
  const chat = useChat(chatId, refreshChats)

  const activeChat = chats.data?.find((c) => c.id === chatId) ?? (chat.meta?.id === chatId ? chat.meta : undefined)
  const mode: Mode = activeChat?.mode ?? draftMode
  const models = config.data?.models ?? []
  const defaultModel = models[0] ?? ''
  const preferred = activeChat?.model ?? draftModel
  const model = models.includes(preferred) ? preferred : defaultModel

  // Opening an existing chat restores its mode.
  useEffect(() => {
    if (activeChat) setDraftMode(activeChat.mode)
  }, [activeChat?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  // Leaving a chat for the empty page goes back to the default model and no instructions.
  // (Adjusted while rendering, React's recommended alternative to an effect that sets state.)
  const [draftsFor, setDraftsFor] = useState(chatId)
  if (draftsFor !== chatId) {
    setDraftsFor(chatId)
    if (!chatId) {
      setDraftModel('')
      setDraftInstructions('')
    }
  }

  const closeOnMobile = () => !isDesktop && setMobileSidebar(false)

  const startNewChat = (nextMode?: Mode) => {
    if (nextMode) setDraftMode(nextMode)
    navigate.newChat()
    closeOnMobile()
  }

  /** The current chat id, creating the chat on first use. */
  const ensureChat = async () => {
    if (chatId) return chatId
    const created = await api.createChat(mode, model, draftInstructions)
    chat.adoptNewChat(created.id)
    navigate.chat(created.id)
    refreshChats()
    return created.id
  }

  const handleSend = async (text: string) => {
    try {
      const id = await ensureChat()
      await chat.send(id, text, { model, askBeforeSearch })
    } catch (error) {
      chat.pushItem({ role: 'error', content: error instanceof Error ? error.message : String(error) })
    }
  }

  const handleFiles = async (files: File[]) => {
    try {
      setUploading(files.map((f) => f.name))
      setUploadProgress(0)
      let id: string
      if (mode === 'docs' && chatId) {
        id = chatId
      } else {
        // Attaching outside a Docs chat starts a new Docs chat.
        setDraftMode('docs')
        const created = await api.createChat('docs', model, chatId ? '' : draftInstructions)
        if (!chatId) chat.adoptNewChat(created.id) // empty page: keep the local state
        navigate.chat(created.id)
        refreshChats()
        id = created.id
      }
      const result = await api.uploadDocuments(id, files, setUploadProgress)
      chat.setDocuments(result.documents)
      refreshChats()
    } catch (error) {
      chat.pushItem({ role: 'error', content: error instanceof Error ? error.message : String(error) })
      refreshChats()
    } finally {
      setUploading([])
    }
  }

  const handleModeChange = (next: Mode) => {
    if (next === mode) return
    setDraftMode(next)
    if (activeChat && chat.items.length === 0) {
      void api.updateChat(activeChat.id, { mode: next }).then(refreshChats)
    } else if (activeChat) {
      navigate.newChat() // a chat keeps its mode; switching starts a fresh one
    }
  }

  const handleModelChange = (next: string) => {
    if (!activeChat) return setDraftModel(next)
    // Show the new model at once, then save it on the chat.
    queryClient.setQueryData<Chat[]>(['chats'], (list) => list?.map((c) => (c.id === activeChat.id ? { ...c, model: next } : c)))
    void api.updateChat(activeChat.id, { model: next }).then(refreshChats)
  }

  const instructions = activeChat?.instructions ?? draftInstructions

  const handleSaveInstructions = async (next: string) => {
    setEditingInstructions(false)
    if (!activeChat) return setDraftInstructions(next)
    queryClient.setQueryData<Chat[]>(['chats'], (list) => list?.map((c) => (c.id === activeChat.id ? { ...c, instructions: next } : c)))
    try {
      await api.updateChat(activeChat.id, { instructions: next })
    } catch (error) {
      chat.pushItem({ role: 'error', content: error instanceof Error ? error.message : String(error) })
    }
    refreshChats()
  }

  const handleRemoveDocument = async (name: string) => {
    if (!chatId) return
    try {
      const result = await api.removeDocument(chatId, name)
      chat.setDocuments(result.documents)
      refreshChats()
    } catch (error) {
      chat.pushItem({ role: 'error', content: error instanceof Error ? error.message : String(error) })
    }
  }

  const showError = (error: unknown) => chat.pushItem({ role: 'error', content: error instanceof Error ? error.message : String(error) })

  const handleDelete = async (id: string) => {
    try {
      await api.deleteChat(id)
      if (id === chatId) navigate.newChat()
    } catch (error) {
      showError(error)
    }
    refreshChats()
  }

  const handleRename = async (id: string, title: string) => {
    try {
      await api.updateChat(id, { title })
    } catch (error) {
      showError(error)
    }
    refreshChats()
  }

  const sidebar = (
    <Sidebar
      chats={chats.data ?? []}
      activeChatId={chatId}
      activeMode={mode}
      newsActive={route.page === 'news'}
      onNewChat={startNewChat}
      onOpenChat={(id) => {
        navigate.chat(id)
        closeOnMobile()
      }}
      onOpenNews={() => {
        navigate.news()
        closeOnMobile()
      }}
      onRename={(id, title) => void handleRename(id, title)}
      onDelete={(id) => void handleDelete(id)}
      onClose={() => setSidebarOpen(false)}
      user={user}
      onSignOut={onSignOut}
    />
  )

  return (
    <div className="flex h-full overflow-hidden bg-frame">
      {/* Desktop sidebar */}
      <div className={cn('hidden shrink-0 overflow-hidden transition-[width] duration-200 md:block', desktopSidebar ? 'w-[250px]' : 'w-0')}>
        {sidebar}
      </div>

      {/* Mobile drawer */}
      {!isDesktop && mobileSidebar && (
        <div className="fixed inset-0 z-40 md:hidden">
          <div className="absolute inset-0 bg-black/60" onClick={() => setMobileSidebar(false)} />
          <div className="absolute inset-y-0 left-0 shadow-2xl animate-fade-up">{sidebar}</div>
        </div>
      )}

      {/* Main panel */}
      <main className="panel-glow relative m-0 flex min-w-0 flex-1 flex-col overflow-hidden border-line md:my-2 md:mr-2 md:rounded-[22px] md:border">
        {route.page === 'news' ? (
          <Suspense fallback={null}>
            <NewsPage model={model} sidebarOpen={sidebarOpen} onOpenSidebar={() => setSidebarOpen(true)} />
          </Suspense>
        ) : (
          <>
            <TopBar
              config={config.data}
              model={model}
              theme={theme}
              sidebarOpen={sidebarOpen}
              canExport={chat.items.length > 0}
              hasInstructions={instructions.length > 0}
              usage={chatId ? chat.usage : null}
              onEditInstructions={() => setEditingInstructions(true)}
              onOpenSidebar={() => setSidebarOpen(true)}
              onModelChange={handleModelChange}
              onToggleTheme={toggleTheme}
              onExport={() => exportMarkdown(activeChat?.title ?? 'Chat', chat.items)}
            />
            <ChatView
              items={chat.items}
              pending={chat.pending}
              loading={chat.loading}
              busy={chat.busy}
              onSend={(text) => void handleSend(text)}
              onStop={chat.stop}
              onDecide={(approved) => void chat.resume(approved, { model, askBeforeSearch })}
              config={config.data}
              mode={mode}
              hint={allowanceHint(allowance.data, mode)}
              maxLength={allowance.data?.message_chars ?? undefined}
              onModeChange={handleModeChange}
              model={model}
              onModelChange={handleModelChange}
              askBeforeSearch={askBeforeSearch}
              onAskBeforeSearchChange={setAskBeforeSearch}
              documents={chat.documents}
              uploading={uploading}
              uploadProgress={uploadProgress}
              onFiles={(files) => void handleFiles(files)}
              onRemoveDocument={(name) => void handleRemoveDocument(name)}
            />
          </>
        )}
      </main>

      {editingInstructions && (
        <InstructionsDialog
          initial={instructions}
          forNewChat={!activeChat}
          onSave={(next) => void handleSaveInstructions(next)}
          onClose={() => setEditingInstructions(false)}
        />
      )}
    </div>
  )
}
