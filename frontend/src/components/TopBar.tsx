import { AlertTriangle, Check, ChevronDown, FileText, Globe, MessageCircle, Moon, NotebookPen, PanelLeft, Share, Sun } from 'lucide-react'
import type { ReactNode } from 'react'
import type { Theme } from '../hooks/useTheme'
import type { Config, Mode } from '../lib/api'
import { cn } from '../lib/utils'
import { Menu, MenuContent, MenuItem, MenuLabel, MenuTrigger } from './ui'

export const MODE_ICONS: Record<Mode, ReactNode> = {
  chat: <MessageCircle className="size-4" />,
  web: <Globe className="size-4" />,
  docs: <FileText className="size-4" />,
}

export const pill =
  'inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-full border border-line bg-frame/40 px-3.5 py-1.5 text-[13px] backdrop-blur transition-colors hover:bg-surface data-[state=open]:bg-surface disabled:opacity-40 disabled:hover:bg-transparent'

interface TopBarProps {
  config?: Config
  model: string
  theme: Theme
  sidebarOpen: boolean
  canExport: boolean
  hasInstructions: boolean
  onEditInstructions: () => void
  onOpenSidebar: () => void
  onModelChange: (model: string) => void
  onToggleTheme: () => void
  onExport: () => void
}

export function TopBar(props: TopBarProps) {
  const { config, model, theme } = props

  return (
    <header className="relative z-10 flex shrink-0 items-center gap-2 px-4 pt-4 pb-2 sm:px-6">
      {!props.sidebarOpen && (
        <button type="button" onClick={props.onOpenSidebar} className={cn(pill, 'px-2.5')} title="Open sidebar" aria-label="Open sidebar">
          <PanelLeft className="size-4" />
        </button>
      )}

      <ModelPicker models={config?.models ?? []} model={model} onChange={props.onModelChange} />
      {config && <KeyWarning keys={config.keys} />}

      <div className="ml-auto flex items-center gap-2">
        <button
          type="button"
          className={pill}
          onClick={props.onEditInstructions}
          title={props.hasInstructions ? 'Edit this chat’s custom instructions' : 'Add custom instructions for this chat'}
        >
          <NotebookPen className="size-4" />
          <span className="hidden sm:inline">Instructions</span>
          {props.hasInstructions && <span className="size-1.5 rounded-full bg-accent" aria-label="(set)" />}
        </button>

        <button
          type="button"
          role="switch"
          aria-checked={theme === 'dark'}
          onClick={props.onToggleTheme}
          className={pill}
          title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          aria-label="Dark mode"
        >
          <Sun className={cn('size-4', theme === 'light' ? 'text-fg' : 'text-muted')} />
          <span className={cn('relative h-5 w-9 rounded-full transition-colors', theme === 'dark' ? 'bg-accent' : 'bg-surface-2')}>
            <span className={cn('absolute top-0.5 left-0.5 size-4 rounded-full bg-white shadow transition-transform', theme === 'dark' && 'translate-x-4')} />
          </span>
          <Moon className={cn('size-4', theme === 'dark' ? 'text-fg' : 'text-muted')} />
        </button>

        <button type="button" className={pill} onClick={props.onExport} disabled={!props.canExport} title="Export this chat as Markdown">
          <span className="hidden sm:inline">Export</span>
          <Share className="size-4" />
        </button>
      </div>
    </header>
  )
}

export function ModelPicker({ models, model, onChange }: { models: string[]; model: string; onChange: (model: string) => void }) {
  return (
    <Menu>
      <MenuTrigger asChild>
        <button type="button" className={pill}>
          {model || 'Model'}
          <ChevronDown className="size-4 text-muted" />
        </button>
      </MenuTrigger>
      <MenuContent align="start" className="w-56">
        <MenuLabel>Model</MenuLabel>
        {models.map((name) => (
          <MenuItem key={name} onSelect={() => onChange(name)}>
            <span className="flex-1">{name}</span>
            {name === model && <Check className="size-4" />}
          </MenuItem>
        ))}
      </MenuContent>
    </Menu>
  )
}

/** Shown next to the model picker only when a key is missing; hidden when both keys are set. */
function KeyWarning({ keys }: { keys: Config['keys'] }) {
  const missing = [!keys.openai && 'OPENAI_API_KEY', !keys.tavily && 'TAVILY_API_KEY'].filter(Boolean) as string[]
  if (missing.length === 0) return null
  const effect = keys.openai ? 'Web Search and AI News won’t work until it’s added.' : 'The chatbot can’t answer until it’s added.'
  return (
    <div
      role="alert"
      className="flex min-w-0 items-start gap-2 rounded-2xl border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-[12px] leading-snug text-amber-700 dark:text-amber-300"
    >
      <AlertTriangle className="mt-px size-4 shrink-0" />
      <span className="min-w-0">
        <span className="font-medium">{missing.join(' and ')} {missing.length > 1 ? 'are' : 'is'} missing.</span>{' '}
        <span className="hidden opacity-90 md:inline">
          Add {missing.length > 1 ? 'them' : 'it'} to the <code className="font-mono">.env</code> file in the project folder. {effect}
        </span>
      </span>
    </div>
  )
}
