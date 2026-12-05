import { createClient, type Session, type SupabaseClient } from '@supabase/supabase-js'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { AccountContext, type Account } from '../lib/account'
import { api, setAuth } from '../lib/api'
import { OrbLogo } from './OrbLogo'
import { SignIn } from './SignIn'

/**
 * Shows the app only to signed-in users when the server has login on (Supabase Auth);
 * otherwise shows the app straight away. The access token goes with every API request.
 */
export function AuthGate({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const config = useQuery({ queryKey: ['config'], queryFn: api.config })
  const auth = config.data?.auth
  const url = auth?.enabled ? auth.supabase_url : null
  const key = auth?.enabled ? auth.publishable_key : null

  const client = useMemo<SupabaseClient | null>(() => (url && key ? createClient(url, key) : null), [url, key])

  // undefined = still checking for a saved session
  const [session, setSession] = useState<Session | null | undefined>(undefined)
  const userId = session?.user.id

  const signOut = useCallback(async () => {
    if (!client || !url) return
    const { error } = await client.auth.signOut()
    if (error) {
      // Supabase couldn't be reached: forget the session on this device anyway.
      localStorage.removeItem(`sb-${new URL(url).hostname.split('.')[0]}-auth-token`)
      setSession(null)
    }
  }, [client, url])

  // Every API request carries the access token; a 401 from the server signs the user out.
  useEffect(() => {
    if (!client) return
    setAuth(
      async () => (await client.auth.getSession()).data.session?.access_token ?? null,
      () => void signOut(),
    )
  }, [client, signOut])

  useEffect(() => {
    if (!client) return
    void client.auth.getSession().then(({ data }) => setSession(data.session))
    const { data } = client.auth.onAuthStateChange((_event, next) => setSession(next))
    return () => data.subscription.unsubscribe()
  }, [client])

  // A different person (or nobody) is signed in: forget the previous person's chats, news and usage.
  useEffect(() => {
    queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== 'config' })
  }, [userId, queryClient])

  const account = useMemo<Account | null>(
    () => (client && session ? { email: session.user.email ?? '', signOut: () => void signOut() } : null),
    [client, session, signOut],
  )

  if (config.isPending) return <Splash />
  if (config.isError) {
    return (
      <Splash>
        <p className="text-sm text-muted">Can't reach the server. {config.error.message}</p>
        <button type="button" onClick={() => void config.refetch()} className="mt-3 text-sm text-brand hover:underline">
          Try again
        </button>
      </Splash>
    )
  }
  if (!client) return <>{children}</>
  if (session === undefined) return <Splash />
  if (session === null) return <SignIn client={client} />
  return (
    <AccountContext.Provider value={account} key={userId}>
      {children}
    </AccountContext.Provider>
  )
}

function Splash({ children }: { children?: ReactNode }) {
  return (
    <div className="flex h-dvh flex-col items-center justify-center bg-app p-6 text-center text-fg">
      <OrbLogo size={44} />
      {children && <div className="mt-5">{children}</div>}
    </div>
  )
}
