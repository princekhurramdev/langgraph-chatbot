import { Check, Globe, X } from 'lucide-react'
import type { ToolApproval } from '../lib/api'

export function ApprovalCard({ pending, onDecide }: { pending: ToolApproval; onDecide: (approved: boolean) => void }) {
  return (
    <div className="ml-11 animate-fade-up rounded-2xl border border-line bg-surface/70 p-4">
      <div className="flex items-center gap-2 font-medium">
        <Globe className="size-4 text-accent" />
        Search the web?
      </div>
      <p className="mt-1 text-sm text-muted">The assistant wants to run {pending.tool_calls.length > 1 ? 'these searches' : 'this search'}:</p>
      <ul className="mt-2 space-y-1">
        {pending.tool_calls.map((call, index) => (
          <li key={index} className="rounded-lg bg-app/60 px-3 py-2 text-sm">
            “{String(call.args.query ?? JSON.stringify(call.args))}”
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-faint">Approving also lets it run a few follow-up searches for this question.</p>
      <div className="mt-3 flex gap-2">
        <button
          type="button"
          onClick={() => onDecide(true)}
          className="inline-flex items-center gap-1.5 rounded-full bg-accent px-4 py-1.5 text-sm font-medium text-white shadow-lg shadow-accent/25 transition-opacity hover:opacity-85"
        >
          <Check className="size-4" /> Approve
        </button>
        <button
          type="button"
          onClick={() => onDecide(false)}
          className="inline-flex items-center gap-1.5 rounded-full border border-line px-4 py-1.5 text-sm font-medium transition-colors hover:bg-surface"
        >
          <X className="size-4" /> Deny
        </button>
      </div>
    </div>
  )
}
