import { useEffect, useState } from 'react'

export type Theme = 'dark' | 'light'

// Saved only when someone uses the switch. (The old key, 'theme', was saved for every visitor, chosen or
// not, so it is ignored.) index.html reads the same key.
const KEY = 'theme-choice'

/** Light unless this browser's user switched to dark. */
export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem(KEY) === 'dark' ? 'dark' : 'light'))

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark')
  }, [theme])

  const toggle = () => {
    const next = theme === 'dark' ? 'light' : 'dark'
    localStorage.setItem(KEY, next)
    setTheme(next)
  }
  return { theme, toggle }
}
