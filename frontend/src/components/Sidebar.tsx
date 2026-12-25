import { ChevronDown, Ellipsis, FileText, Globe, LogOut, MessageCircle, MessagesSquare, Newspaper, PanelLeft, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { usePersistentState } from '../hooks/usePersistentState'
import type { Chat, Mode, User } from '../lib/api'
import { cn } from '../lib/utils'
import { OrbLogo } from './OrbLogo'
import { Menu, MenuContent, MenuItem, MenuTrigger } from './ui'

interface SidebarProps {
  chats: Chat[]
  activeChatId: string | null
  activeMode: Mode
  newsActive: boolean
  onNewChat: (mode?: Mode) => void
  onOpenChat: (id: string) => void
  onOpenNews: () => void
  onRename: (id: string, title: string) => void
  onDelete: (id: string) => void
  onClose: () => void
  user: User
  onSignOut: () => void
}

const MODE_ICON: Record<Mode, typeof MessageCircle> = { chat: MessageCircle, web: Globe, docs: FileText }

export function Sidebar(props: SidebarProps) {
  const { chats, activeChatId, activeMode, newsActive } = props
  const onChatPage = !newsActive
  const [featuresOpen, setFeaturesOpen] = usePersistentState('sidebar-features-open', true)

  return (
    <aside className="flex h-full w-[250px] flex-col overflow-y-auto bg-sidebar px-3 pt-4 pb-3">
      {/* Brand */}
      <div className="flex items-center justify-between px-1">
        <div className="flex items-center gap-2.5">
          <OrbLogo size={30} />
          <span className="text-[17px] font-medium tracking-tight">LangGraph AI</span>
        </div>
        <button type="button" onClick={props.onClose} className="rounded-md p-1.5 text-muted transition-colors hover:text-fg pointer-coarse:p-3" title="Close sidebar" aria-label="Close sidebar">
          <PanelLeft className="size-4" />
        </button>
      </div>

      {/* New chat */}
      <button
        type="button"
        onClick={() => props.onNewChat()}
        className="mt-6 flex items-center gap-2 rounded-lg bg-surface-2 px-3 py-2 text-sm transition-colors hover:bg-surface-2/70"
      >
        <span className="flex size-4 items-center justify-center rounded-full border border-current">
          <Plus className="size-3" />
        </span>
        New Chat
      </button>

      {/* Features */}
      <button
        type="button"
        onClick={() => setFeaturesOpen(!featuresOpen)}
        aria-expanded={featuresOpen}
        className="mt-5 flex w-full pointer-coarse:mt-3 pointer-coarse:py-2 items-center justify-between rounded-md px-1 text-[13px] text-muted transition-colors hover:text-fg"
      >
        Features
        <ChevronDown className={cn('size-4 transition-transform duration-200', !featuresOpen && '-rotate-90')} />
      </button>
      <nav className={cn('mt-2 space-y-0.5', !featuresOpen && 'hidden')}>
        <NavItem icon={<MessageCircle className="size-4" />} label="Chat" active={onChatPage && activeMode === 'chat'} onClick={() => props.onNewChat('chat')} />
        <NavItem icon={<Globe className="size-4" />} label="Web Search" active={onChatPage && activeMode === 'web'} onClick={() => props.onNewChat('web')} />
        <NavItem icon={<FileText className="size-4" />} label="Chat with Docs" active={onChatPage && activeMode === 'docs'} onClick={() => props.onNewChat('docs')} />
        <NavItem icon={<Newspaper className="size-4" />} label="AI News" active={newsActive} onClick={props.onOpenNews} />
      </nav>

      <div className="mx-1 mt-4 h-px bg-line" />

      {/* Chats */}
      <div className="mt-4 px-1 text-[13px] text-muted">Recent Chats</div>
      <div className="mt-2 min-h-0 flex-1 space-y-0.5 overflow-y-auto [@media(max-height:500px)]:flex-none">
        {chats.length === 0 && <p className="px-2 py-1.5 text-sm text-faint">Your chats will appear here.</p>}
        {chats.map((chat) => (
          <ChatRow
            key={chat.id}
            chat={chat}
            active={chat.id === activeChatId}
            onOpen={() => props.onOpenChat(chat.id)}
            onRename={(title) => props.onRename(chat.id, title)}
            onDelete={() => props.onDelete(chat.id)}
          />
        ))}
      </div>

      {/* Account */}
      <div className="mt-2 flex items-center gap-2.5 border-t border-line px-1 pt-3">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-accent/15 text-sm font-semibold text-accent uppercase">
          {props.user.username.slice(0, 1)}
        </span>
        <div className="min-w-0 flex-1 leading-tight">
          <div className="truncate text-sm">{props.user.username}</div>
          <div className="truncate text-xs text-faint">{props.user.email ?? 'Local account'}</div>
        </div>
        <button
          type="button"
          onClick={props.onSignOut}
          className="rounded-md p-1.5 text-muted transition-colors hover:bg-surface hover:text-fg pointer-coarse:p-3"
          title="Sign out"
          aria-label="Sign out"
        >
          <LogOut className="size-4" />
        </button>
      </div>
    </aside>
  )
}

function NavItem({ icon, label, active, onClick }: { icon: ReactNode; label: string; active?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-sm transition-colors hover:bg-surface pointer-coarse:py-2.5',
        active ? 'bg-surface text-fg' : 'text-fg/90',
      )}
    >
      <span className="text-muted">{icon}</span>
      {label}
    </button>
  )
}

function ChatRow({ chat, active, onOpen, onRename, onDelete }: { chat: Chat; active: boolean; onOpen: () => void; onRename: (title: string) => void; onDelete: () => void }) {
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState(chat.title)
  const Icon = chat.mode === 'chat' ? MessagesSquare : MODE_ICON[chat.mode]

  if (editing) {
    return (
      <input
        autoFocus
        value={title}
        onChange={(event) => setTitle(event.target.value)}
        onBlur={() => {
          setEditing(false)
          if (title.trim() && title !== chat.title) onRename(title.trim())
        }}
        onKeyDown={(event) => {
          if (event.key === 'Enter') event.currentTarget.blur()
          if (event.key === 'Escape') {
            setTitle(chat.title)
            setEditing(false)
          }
        }}
        className="w-full rounded-lg border border-line bg-surface px-2 py-1.5 text-sm outline-none"
      />
    )
  }

  return (
    <div className={cn('group flex items-center rounded-lg transition-colors hover:bg-surface', active && 'bg-surface')}>
      <button type="button" onClick={onOpen} className="flex min-w-0 flex-1 items-center gap-2.5 px-2 py-1.5 text-left text-sm pointer-coarse:py-2.5" title={chat.title}>
        <Icon className="size-4 shrink-0 text-muted" />
        <span className="truncate">{chat.title}</span>
      </button>
      <Menu>
        <MenuTrigger asChild>
          <button
            type="button"
            className="mr-1 flex size-6 items-center justify-center rounded-md text-muted opacity-0 transition-opacity group-hover:opacity-100 hover:text-fg focus:opacity-100 data-[state=open]:opacity-100 pointer-coarse:size-9 pointer-coarse:opacity-100"
            aria-label="Chat options"
          >
            <Ellipsis className="size-4" />
          </button>
        </MenuTrigger>
        <MenuContent align="start">
          <MenuItem
            onSelect={() => {
              setTitle(chat.title)
              setEditing(true)
            }}
          >
            <Pencil className="size-4" /> Rename
          </MenuItem>
          <MenuItem
            className="text-red-500"
            onSelect={() => {
              if (window.confirm(`Delete “${chat.title}”? This can't be undone.`)) onDelete()
            }}
          >
            <Trash2 className="size-4" /> Delete
          </MenuItem>
        </MenuContent>
      </Menu>
    </div>
  )
}
