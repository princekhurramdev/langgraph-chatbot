import { X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { IconButton } from './ui'

const MAX_LENGTH = 4000

interface InstructionsDialogProps {
  initial: string
  /** True for a chat that doesn't exist yet: the instructions apply to the next new chat. */
  forNewChat: boolean
  onSave: (instructions: string) => void
  onClose: () => void
}

/** Edit the custom instructions the assistant follows in this chat. */
export function InstructionsDialog({ initial, forNewChat, onSave, onClose }: InstructionsDialogProps) {
  const [text, setText] = useState(initial)
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    textareaRef.current?.focus()
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const save = () => onSave(text.trim())

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="instructions-title"
        className="relative max-h-full w-full max-w-lg overflow-y-auto rounded-2xl border border-line bg-app p-5 shadow-2xl animate-fade-up dark:bg-surface"
      >
        <div className="flex items-start gap-3">
          <div className="flex-1">
            <h2 id="instructions-title" className="text-base font-semibold">
              Custom instructions
            </h2>
            <p className="mt-1 text-sm text-muted">
              {forNewChat ? 'Used by the next chat you start.' : 'The assistant follows these in every reply in this chat.'}
            </p>
          </div>
          <IconButton onClick={onClose} aria-label="Close" title="Close" className="-mt-1 -mr-1">
            <X className="size-4" />
          </IconButton>
        </div>

        <textarea
          ref={textareaRef}
          value={text}
          maxLength={MAX_LENGTH}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) save()
          }}
          rows={7}
          placeholder="For example: Answer in simple English. Use short bullet points. I'm a Python developer."
          className="mt-4 w-full resize-y [@media(max-height:500px)]:h-24 rounded-xl border border-line bg-surface/50 p-3 text-sm leading-6 outline-none placeholder:text-faint focus:border-accent dark:bg-surface-2/50"
        />
        <div className="mt-1 text-right text-xs text-faint">
          {text.length} / {MAX_LENGTH}
        </div>

        <div className="mt-3 flex items-center justify-end gap-2">
          {initial && (
            <button type="button" onClick={() => onSave('')} className="mr-auto text-sm text-muted hover:text-fg">
              Clear
            </button>
          )}
          <button type="button" onClick={onClose} className="rounded-full px-4 py-2 text-sm text-muted hover:bg-surface hover:text-fg">
            Cancel
          </button>
          <button
            type="button"
            onClick={save}
            className="rounded-full bg-accent px-5 py-2 text-sm font-medium text-white shadow-lg shadow-accent/25 hover:opacity-90"
          >
            Save
          </button>
        </div>
      </div>
    </div>
  )
}
