import { ArrowUp, Check, FileText, LayoutGrid, Link2, Loader2, Mic, SlidersHorizontal, Square, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { Config, Mode } from '../lib/api'
import { cn } from '../lib/utils'
import { OrbLogo } from './OrbLogo'
import { MODE_ICONS } from './modeIcons'
import { Menu, MenuContent, MenuItem, MenuLabel, MenuTrigger, Switch } from './ui'

interface ComposerProps {
  onSend: (text: string) => void
  onStop: () => void
  busy: boolean
  disabled?: boolean
  placeholder: string
  config?: Config
  mode: Mode
  onModeChange: (mode: Mode) => void
  model: string
  onModelChange: (model: string) => void
  askBeforeSearch: boolean
  onAskBeforeSearchChange: (value: boolean) => void
  documents: string[]
  uploading: string[]
  /** 0-100 while uploading files; at 100 the server is reading and indexing them. */
  uploadProgress?: number
  onFiles: (files: File[]) => void
  onRemoveDocument: (name: string) => void
  tall?: boolean
  /** The most characters one message may have. */
  maxLength?: number
}

// Browser speech-to-text (Chrome / Edge / Safari). Hidden when unsupported, and on plain http:// sites,
// where browsers refuse to open the microphone.
const SpeechRecognitionImpl: any =
  typeof window !== 'undefined' && window.isSecureContext ? (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition : undefined

const toolButton = 'inline-flex items-center gap-1.5 rounded-md px-1.5 py-1 pointer-coarse:min-h-9 pointer-coarse:min-w-8 pointer-coarse:justify-center text-[13px] text-muted transition-colors hover:text-fg data-[state=open]:text-fg'

export function Composer(props: ComposerProps) {
  const { busy, disabled, config, mode } = props
  const [text, setText] = useState('')
  const [listening, setListening] = useState(false)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const recognitionRef = useRef<any>(null)

  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`
  }, [text])

  useEffect(() => {
    // On phones and tablets, focusing would pop up the keyboard before it is wanted.
    if (!disabled && !window.matchMedia?.('(pointer: coarse)').matches) textareaRef.current?.focus()
  }, [disabled, mode])

  const canSend = text.trim().length > 0 && !busy && !disabled
  const submit = () => {
    if (!canSend) return
    recognitionRef.current?.stop()
    props.onSend(text.trim())
    setText('')
  }

  const toggleMic = () => {
    if (listening) {
      recognitionRef.current?.stop()
      return
    }
    const recognition = new SpeechRecognitionImpl()
    recognition.interimResults = false
    recognition.continuous = true
    recognition.lang = navigator.language || 'en-US'
    recognition.onresult = (event: any) => {
      const transcript = Array.from(event.results as ArrayLike<any>)
        .slice(event.resultIndex)
        .map((result) => result[0].transcript)
        .join(' ')
      setText((prev) => (prev ? `${prev.trimEnd()} ${transcript.trim()}` : transcript.trim()))
    }
    recognition.onend = () => setListening(false)
    recognition.onerror = () => setListening(false)
    recognitionRef.current = recognition
    recognition.start()
    setListening(true)
  }

  const chips = [
    ...props.documents.map((name) => ({ name, uploading: false })),
    ...props.uploading.map((name) => ({ name, uploading: true })),
  ]

  return (
    <div className="composer-box w-full rounded-2xl border bg-surface/70 p-3 sm:p-4 [@media(max-height:500px)]:px-3 [@media(max-height:500px)]:py-1.5 backdrop-blur transition-colors">
      {chips.length > 0 && (
        <div className="mb-3 flex flex-wrap gap-2">
          {chips.map((chip) => (
            <span key={chip.name + chip.uploading} className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface-2/60 px-2.5 py-1 text-xs">
              {chip.uploading ? <Loader2 className="size-3.5 animate-spin" /> : <FileText className="size-3.5 text-accent" />}
              <span className="max-w-48 truncate">{chip.name}</span>
              {chip.uploading ? (
                <span className="text-faint">
                  {props.uploadProgress !== undefined && props.uploadProgress < 100 ? `uploading ${props.uploadProgress}%` : 'indexing…'}
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => props.onRemoveDocument(chip.name)}
                  disabled={busy}
                  className="-mr-1 rounded p-0.5 pointer-coarse:-my-1 pointer-coarse:-mr-2 pointer-coarse:p-2.5 text-faint transition-colors hover:bg-surface hover:text-fg disabled:opacity-40"
                  title={`Remove ${chip.name} from this chat`}
                  aria-label={`Remove ${chip.name}`}
                >
                  <X className="size-3" />
                </button>
              )}
            </span>
          ))}
        </div>
      )}

      <div className="flex items-start gap-3">
        <OrbLogo size={20} className="mt-1" />
        <textarea
          ref={textareaRef}
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              submit()
            }
          }}
          rows={1}
          enterKeyHint="send"
          maxLength={props.maxLength}
          placeholder={props.placeholder}
          disabled={disabled}
          className={cn(
            'min-w-0 flex-1 resize-none bg-transparent leading-7 outline-none placeholder:text-muted disabled:cursor-not-allowed',
            props.tall ? 'min-h-14' : 'min-h-7',
          )}
        />
      </div>

      <div className="mt-3 flex items-center [@media(max-height:500px)]:mt-0">
        <div className="flex items-center gap-1">
          <button type="button" className={toolButton} onClick={() => fileRef.current?.click()} title="Attach PDF, TXT or MD files">
            <Link2 className="size-4 -rotate-45" /> <span className="sr-only sm:not-sr-only">Attach</span>
          </button>
          <input
            ref={fileRef}
            type="file"
            multiple
            accept={config?.upload_types.join(',')}
            className="hidden"
            onChange={(event) => {
              const files = Array.from(event.target.files ?? [])
              if (files.length) props.onFiles(files)
              event.target.value = ''
            }}
          />
          <span className="mx-1 h-4 w-px bg-line" />

          <Menu>
            <MenuTrigger asChild>
              <button type="button" className={toolButton}>
                <SlidersHorizontal className="size-4" /> <span className="sr-only sm:not-sr-only">Settings</span>
              </button>
            </MenuTrigger>
            <MenuContent align="start" side="top" className="w-64">
              <MenuLabel>Model</MenuLabel>
              {config?.models.map((name) => (
                <MenuItem key={name} onSelect={() => props.onModelChange(name)}>
                  <span className="flex-1">{name}</span>
                  {name === props.model && <Check className="size-4" />}
                </MenuItem>
              ))}
              <div className="my-1 h-px bg-line" />
              <label className="flex cursor-pointer items-center justify-between gap-3 rounded-xl px-3 py-2 text-sm">
                Ask before web searches
                <Switch checked={props.askBeforeSearch} onCheckedChange={props.onAskBeforeSearchChange} />
              </label>
            </MenuContent>
          </Menu>
          <span className="mx-1 h-4 w-px bg-line" />

          <Menu>
            <MenuTrigger asChild>
              <button type="button" className={toolButton}>
                <LayoutGrid className="size-4" /> <span className="sr-only sm:not-sr-only">Options</span>
                {mode !== 'chat' && (
                  <span className="ml-0.5 rounded-full bg-accent/15 px-2 py-0.5 text-[11px] text-accent">
                    {config?.modes.find((m) => m.id === mode)?.label}
                  </span>
                )}
              </button>
            </MenuTrigger>
            <MenuContent align="start" side="top" className="w-72">
              <MenuLabel>Mode</MenuLabel>
              {config?.modes.map((m) => (
                <MenuItem key={m.id} onSelect={() => props.onModeChange(m.id)}>
                  <span className="text-muted">{MODE_ICONS[m.id]}</span>
                  <span className="flex-1">
                    <span className="block">{m.label}</span>
                    <span className="block text-xs text-faint">{m.description}</span>
                  </span>
                  {m.id === mode && <Check className="size-4" />}
                </MenuItem>
              ))}
            </MenuContent>
          </Menu>
        </div>

        <div className="ml-auto flex items-center gap-2">
          {SpeechRecognitionImpl && (
            <button
              type="button"
              onClick={toggleMic}
              disabled={disabled}
              className={cn(
                'flex size-8 pointer-coarse:size-10 items-center justify-center rounded-full bg-surface-2 text-muted transition-colors hover:text-fg disabled:opacity-40',
                listening && 'animate-pulse bg-red-500/20 text-red-500',
              )}
              title={
                listening
                  ? 'Stop dictation'
                  : "Dictate (your browser sends the audio to its speech service, e.g. Google or Microsoft, to turn it into text)"
              }
              aria-label={listening ? 'Stop dictation' : 'Dictate'}
            >
              <Mic className="size-4" />
            </button>
          )}
          {busy ? (
            <button
              type="button"
              onClick={props.onStop}
              className="flex size-8 pointer-coarse:size-10 items-center justify-center rounded-full bg-accent text-white shadow-lg shadow-accent/30 transition-opacity hover:opacity-90"
              title="Stop"
              aria-label="Stop generating"
            >
              <Square className="size-3 fill-current" />
            </button>
          ) : (
            <button
              type="button"
              onClick={submit}
              disabled={!canSend}
              className="flex size-8 pointer-coarse:size-10 items-center justify-center rounded-full bg-accent text-white shadow-lg shadow-accent/30 transition-opacity hover:opacity-90 disabled:opacity-40 disabled:shadow-none"
              title="Send"
              aria-label="Send message"
            >
              <ArrowUp className="size-4" />
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
