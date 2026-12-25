import type { Allowance, Mode } from './api'

const NAMES: Record<Mode, string> = { chat: 'chat questions', web: 'web search questions', docs: 'document questions' }

/** The line under the message box, e.g. "3 of 5 web search questions left today". Null when there is no limit. */
export function allowanceHint(allowance: Allowance | undefined, mode: Mode): string | null {
  if (!allowance) return null
  if (mode === 'web' && allowance.searches_left === 0) return "The app's web searches for today are used up."
  const { limit, left } = allowance.items[mode]
  if (limit === null) return null
  const parts = [`${left} of ${limit} ${NAMES[mode]} left today`]
  const uploads = allowance.items.uploads
  if (mode === 'docs' && uploads.limit !== null) parts.push(`${uploads.left} of ${uploads.limit} uploads left`)
  return parts.join(' · ')
}
