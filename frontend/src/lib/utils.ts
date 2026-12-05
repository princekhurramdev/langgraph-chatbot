import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'
import type { Chat } from './api'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** Group chats like ChatGPT: Today, Yesterday, Previous 7 days, Previous 30 days, Older. */
export function groupChats(chats: Chat[]) {
  const startOfToday = new Date()
  startOfToday.setHours(0, 0, 0, 0)
  const today = startOfToday.getTime() / 1000
  const day = 86400
  const groups: { label: string; chats: Chat[] }[] = [
    { label: 'Today', chats: [] },
    { label: 'Yesterday', chats: [] },
    { label: 'Previous 7 days', chats: [] },
    { label: 'Previous 30 days', chats: [] },
    { label: 'Older', chats: [] },
  ]
  for (const chat of chats) {
    const t = chat.updated_at
    const index = t >= today ? 0 : t >= today - day ? 1 : t >= today - 7 * day ? 2 : t >= today - 30 * day ? 3 : 4
    groups[index].chats.push(chat)
  }
  return groups.filter((group) => group.chats.length > 0)
}

export function domainOf(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

/** Seconds as a short countdown: 45 -> "45s", 113 -> "1:53". */
export function formatCountdown(seconds: number) {
  if (seconds < 60) return `${seconds}s`
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}
