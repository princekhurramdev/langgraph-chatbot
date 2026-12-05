import { useEffect, useState } from 'react'

export type Route = { page: 'chat'; chatId: string | null } | { page: 'news' } | { page: 'usage' }

function parse(hash: string): Route {
  if (hash.startsWith('#/news')) return { page: 'news' }
  if (hash.startsWith('#/usage')) return { page: 'usage' }
  const match = hash.match(/^#\/c\/([\w-]+)/)
  return { page: 'chat', chatId: match ? match[1] : null }
}

/** Tiny hash router: #/ (new chat), #/c/<id> (a chat), #/news, #/usage. */
export function useRoute() {
  const [route, setRoute] = useState<Route>(() => parse(window.location.hash))
  useEffect(() => {
    const onChange = () => setRoute(parse(window.location.hash))
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return route
}

export const navigate = {
  newChat: () => (window.location.hash = '#/'),
  chat: (id: string) => (window.location.hash = `#/c/${id}`),
  news: () => (window.location.hash = '#/news'),
  usage: () => (window.location.hash = '#/usage'),
}
