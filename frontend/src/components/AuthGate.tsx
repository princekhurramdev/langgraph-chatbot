import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect } from 'react'
import App from '../App'
import { api, setSignedOutHandler, type User } from '../lib/api'
import { LoginPage } from './LoginPage'

/** Shows the login page until someone is signed in, then the app. */
export function AuthGate() {
  const queryClient = useQueryClient()
  const me = useQuery({ queryKey: ['me'], queryFn: api.me, retry: false, staleTime: Infinity })

  // Forget everything the last user loaded, so the next one never sees it.
  const setUser = useCallback(
    (user: User | null) => {
      queryClient.setQueryData(['me'], user)
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== 'me' })
    },
    [queryClient],
  )

  useEffect(() => {
    setSignedOutHandler(() => setUser(null))
    return () => setSignedOutHandler(() => {})
  }, [setUser])

  const signOut = async () => {
    try {
      await api.logout()
    } finally {
      setUser(null)
    }
  }

  if (me.isPending) return <div className="h-full bg-frame" />
  if (me.isError) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 bg-frame p-6 text-center">
        <p className="text-muted">Can't reach the server. Is it running?</p>
        <button type="button" onClick={() => void me.refetch()} className="rounded-lg bg-surface-2 px-4 py-2 text-sm hover:bg-surface">
          Try again
        </button>
      </div>
    )
  }
  if (!me.data) return <LoginPage onSignedIn={setUser} />
  return <App user={me.data} onSignOut={() => void signOut()} />
}
