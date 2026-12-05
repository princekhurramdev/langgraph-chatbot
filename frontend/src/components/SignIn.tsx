import type { SupabaseClient } from '@supabase/supabase-js'
import { LoaderCircle } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { cn } from '../lib/utils'
import { OrbLogo } from './OrbLogo'

type Step = 'sign-in' | 'sign-up'

/** Email + password sign-in and sign-up with Supabase Auth. */
export function SignIn({ client }: { client: SupabaseClient }) {
  const [step, setStep] = useState<Step>('sign-in')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setNotice('')
    try {
      if (step === 'sign-in') {
        const { error } = await client.auth.signInWithPassword({ email, password })
        if (error) setError(error.message)
      } else {
        const { data, error } = await client.auth.signUp({
          email,
          password,
          options: { emailRedirectTo: window.location.origin },
        })
        if (error) setError(error.message)
        else if (!data.session) {
          setNotice(`We sent a confirmation link to ${email}. Open it, then sign in here.`)
          setStep('sign-in')
          setPassword('')
        }
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Something went wrong. Try again.')
    } finally {
      setBusy(false)
    }
  }

  function switchTo(next: Step) {
    setStep(next)
    setError('')
    setNotice('')
  }

  const input =
    'w-full rounded-xl border border-line bg-surface px-3.5 py-2.5 text-sm outline-none transition-colors placeholder:text-faint focus:border-brand'

  return (
    <div className="flex h-dvh items-center justify-center bg-frame p-4 text-fg">
      <div className="w-full max-w-sm rounded-3xl border border-line bg-app p-7 shadow-xl shadow-black/5 animate-fade-up">
        <div className="flex flex-col items-center text-center">
          <OrbLogo size={44} />
          <h1 className="mt-4 text-xl font-medium tracking-tight">
            {step === 'sign-in' ? 'Welcome back' : 'Create your account'}
          </h1>
          <p className="mt-1 text-sm text-muted">
            {step === 'sign-in' ? 'Sign in to LangGraph AI' : 'Your chats stay private to your account'}
          </p>
        </div>

        <form onSubmit={submit} className="mt-6 space-y-3">
          <input
            type="email"
            required
            autoComplete="email"
            placeholder="Email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            className={input}
          />
          <input
            type="password"
            required
            minLength={step === 'sign-up' ? 8 : undefined}
            autoComplete={step === 'sign-in' ? 'current-password' : 'new-password'}
            placeholder={step === 'sign-up' ? 'Password (at least 8 characters)' : 'Password'}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            className={input}
          />

          {error && <p className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400">{error}</p>}
          {notice && <p className="rounded-lg bg-brand/10 px-3 py-2 text-sm text-fg">{notice}</p>}

          <button
            type="submit"
            disabled={busy}
            className={cn(
              'flex w-full items-center justify-center gap-2 rounded-xl bg-brand px-4 py-2.5 text-sm font-medium text-white transition-opacity hover:opacity-90',
              busy && 'opacity-70',
            )}
          >
            {busy && <LoaderCircle className="size-4 animate-spin" />}
            {step === 'sign-in' ? 'Sign in' : 'Create account'}
          </button>
        </form>

        <p className="mt-5 text-center text-sm text-muted">
          {step === 'sign-in' ? "Don't have an account? " : 'Already have an account? '}
          <button
            type="button"
            onClick={() => switchTo(step === 'sign-in' ? 'sign-up' : 'sign-in')}
            className="text-brand hover:underline"
          >
            {step === 'sign-in' ? 'Create one' : 'Sign in'}
          </button>
        </p>
      </div>
    </div>
  )
}
