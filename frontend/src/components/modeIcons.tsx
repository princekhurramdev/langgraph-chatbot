import { FileText, Globe, MessageCircle } from 'lucide-react'
import type { ReactNode } from 'react'
import type { Mode } from '../lib/api'

/** Icon for each chat mode (kept apart from components so hot reload keeps working). */
export const MODE_ICONS: Record<Mode, ReactNode> = {
  chat: <MessageCircle className="size-4" />,
  web: <Globe className="size-4" />,
  docs: <FileText className="size-4" />,
}
