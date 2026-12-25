import { useQuery } from '@tanstack/react-query'
import {
  ArrowRight,
  Check,
  Copy,
  Eye,
  EyeOff,
  FileText,
  Globe,
  Loader2,
  Lock,
  Mail,
  MessageCircle,
  Moon,
  Newspaper,
  ShieldCheck,
  Sun,
  User as UserIcon,
  X,
  type LucideIcon,
} from 'lucide-react'
import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useTheme } from '../hooks/useTheme'
import { api, type User } from '../lib/api'
import { copyText } from '../lib/clipboard'
import { OrbLogo } from './OrbLogo'

const MIN_PASSWORD = 8
const RESET_COMMAND = '.\\run.ps1 -ResetPassword'

const FEATURES: { icon: LucideIcon; title: string; text: string }[] = [
  { icon: MessageCircle, title: 'Chat', text: 'Talk with your OpenAI models' },
  { icon: Globe, title: 'Web Search', text: 'Fresh answers with sources' },
  { icon: FileText, title: 'Chat with Docs', text: 'Ask your PDFs and notes' },
  { icon: Newspaper, title: 'AI News', text: 'Daily, weekly and monthly digests' },
]

type Mode = 'login' | 'register'

export function LoginPage({ onSignedIn }: { onSignedIn: (user: User) => void }) {
  const { theme, toggle } = useTheme()
  const status = useQuery({ queryKey: ['auth-status'], queryFn: api.authStatus, staleTime: Infinity })
  const firstRun = status.data?.has_users === false
  const [chosenMode, setMode] = useState<Mode | null>(null)
  const mode: Mode = chosenMode ?? (firstRun ? 'register' : 'login')
  const [forgotOpen, setForgotOpen] = useState(false)

  return (
    <div className="relative flex min-h-full flex-col overflow-x-hidden overflow-y-auto bg-frame">
      <div aria-hidden className="login-backdrop pointer-events-none absolute inset-0" />

      <header className="relative z-10 flex items-center justify-between px-6 py-5 lg:px-10">
        <div className="flex items-center gap-2.5">
          <OrbLogo size={30} />
          <span className="text-[17px] font-medium tracking-tight">LangGraph AI</span>
        </div>
        <button
          type="button"
          onClick={toggle}
          title={theme === 'dark' ? 'Light mode' : 'Dark mode'}
          aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          className="flex size-10 items-center justify-center rounded-full border border-line bg-surface/60 text-muted backdrop-blur transition-colors hover:text-fg"
        >
          {theme === 'dark' ? <Sun className="size-[18px]" /> : <Moon className="size-[18px]" />}
        </button>
      </header>

      <main className="relative z-10 mx-auto grid w-full max-w-6xl flex-1 grid-cols-[minmax(0,1fr)] items-center gap-16 px-4 pb-14 sm:px-6 lg:grid-cols-[1fr_440px] lg:px-10">
        {/* Left: what the app is (desktop only) */}
        <section className="hidden animate-fade-up lg:block">
          <span className="inline-flex items-center gap-2 rounded-full border border-line bg-surface/60 px-3 py-1 text-xs text-muted backdrop-blur">
            <ShieldCheck className="size-3.5 text-accent" />
            Your own account and chats
          </span>
          <h1 className="mt-6 max-w-xl text-5xl leading-[1.08] font-semibold tracking-tight">
            Your AI workspace,
            <br />
            <span className="login-gradient-text">all in one place.</span>
          </h1>
          <p className="mt-5 max-w-md text-[17px] leading-relaxed text-muted">
            Chat, search the web, ask your documents and keep up with AI news. Your messages and files are sent to OpenAI to write the answers.
          </p>
          <div className="mt-10 grid max-w-xl grid-cols-2 gap-3">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <div key={title} className="flex items-start gap-3 rounded-2xl border border-line bg-surface/50 p-4 backdrop-blur">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-accent/15 text-accent">
                  <Icon className="size-[18px]" />
                </span>
                <div>
                  <div className="text-sm font-medium">{title}</div>
                  <div className="mt-0.5 text-[13px] text-muted">{text}</div>
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* Right: the glass card */}
        <section className="relative mx-auto w-full max-w-[440px] animate-fade-up">
          <span aria-hidden className="login-ball -top-10 -right-8 size-36" />
          <span aria-hidden className="login-ball -bottom-8 -left-10 size-28 opacity-80" />
          <div className="glass-card relative rounded-[28px] px-5 pt-9 pb-8 sm:px-10">
            <div className="flex flex-col items-center text-center">
              <span className="flex size-16 items-center justify-center rounded-2xl border border-line bg-surface/80 shadow-[0_10px_30px_-12px_var(--glow-1)]">
                <OrbLogo size={34} />
              </span>
              <h2 className="mt-5 text-[26px] font-semibold tracking-tight">{mode === 'login' ? 'Welcome Back' : 'Create your account'}</h2>
              <p className="mt-1 text-sm text-muted">{mode === 'login' ? 'Sign in to continue' : 'Set up a local account to continue'}</p>
            </div>

            {mode === 'login' ? (
              <LoginForm onSignedIn={onSignedIn} onForgot={() => setForgotOpen(true)} />
            ) : (
              <RegisterForm onSignedIn={onSignedIn} firstRun={firstRun} />
            )}

            {!(mode === 'register' && firstRun) && (
              <p className="mt-6 text-center text-sm text-muted">
                {mode === 'login' ? "Don't have an account? " : 'Already have an account? '}
                <button type="button" onClick={() => setMode(mode === 'login' ? 'register' : 'login')} className="font-medium text-accent hover:underline pointer-coarse:py-2">
                  {mode === 'login' ? 'Create one' : 'Sign in'}
                </button>
              </p>
            )}
          </div>
          <p className="mt-5 flex items-center justify-center gap-1.5 text-xs text-faint">
            <Lock className="size-3" />
            Accounts and chats are stored on this app's server.
          </p>
        </section>
      </main>

      {forgotOpen && <ForgotPasswordDialog onClose={() => setForgotOpen(false)} />}
    </div>
  )
}

function LoginForm({ onSignedIn, onForgot }: { onSignedIn: (user: User) => void; onForgot: () => void }) {
  const [login, setLogin] = useState('')
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onSignedIn(await api.login(login.trim(), password, remember))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure))
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="mt-8 space-y-4">
      <Field label="Username or Email" icon={UserIcon}>
        <input
          autoFocus
          required
          value={login}
          onChange={(event) => setLogin(event.target.value)}
          autoComplete="username"
          placeholder="Enter your username or email"
          className="login-input"
        />
      </Field>
      <PasswordField label="Password" value={password} onChange={setPassword} autoComplete="current-password" placeholder="Enter your password" />

      <div className="flex items-center justify-between pt-0.5 text-sm">
        <label className="flex cursor-pointer items-center gap-2 text-muted select-none">
          <input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} className="size-4 accent-accent" />
          Remember me
        </label>
        <button type="button" onClick={onForgot} className="text-accent hover:underline pointer-coarse:py-2">
          Forgot Password?
        </button>
      </div>

      {error && <ErrorNote>{error}</ErrorNote>}
      <SubmitButton busy={busy}>Login</SubmitButton>
    </form>
  )
}

function RegisterForm({ onSignedIn, firstRun }: { onSignedIn: (user: User) => void; firstRun: boolean }) {
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (password.length < MIN_PASSWORD) return setError(`Password must be at least ${MIN_PASSWORD} characters.`)
    if (password !== confirm) return setError("The two passwords don't match.")
    setBusy(true)
    setError(null)
    try {
      onSignedIn(await api.register(username.trim(), email.trim(), password, true))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure))
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="mt-8 space-y-4">
      {firstRun && (
        <p className="rounded-xl border border-accent/25 bg-accent/10 px-3.5 py-2.5 text-[13px] leading-relaxed text-fg/90">
          This is the first account on this computer. Your existing chats will move into it.
        </p>
      )}
      <Field label="Username" icon={UserIcon}>
        <input
          autoFocus
          required
          minLength={3}
          maxLength={32}
          pattern="[A-Za-z0-9_.\-]+"
          title="Letters, numbers, dots, dashes or underscores"
          value={username}
          onChange={(event) => setUsername(event.target.value)}
          autoComplete="username"
          placeholder="Choose a username"
          className="login-input"
        />
      </Field>
      <Field label="Email (optional)" icon={Mail}>
        <input
          type="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          autoComplete="email"
          placeholder="you@example.com"
          className="login-input"
        />
      </Field>
      <PasswordField label="Password" value={password} onChange={setPassword} autoComplete="new-password" placeholder={`At least ${MIN_PASSWORD} characters`} />
      <PasswordField label="Confirm password" value={confirm} onChange={setConfirm} autoComplete="new-password" placeholder="Type it again" />

      {error && <ErrorNote>{error}</ErrorNote>}
      <SubmitButton busy={busy}>Create account</SubmitButton>
    </form>
  )
}

function Field({ label, icon: Icon, trailing, children }: { label: string; icon: LucideIcon; trailing?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[13px] font-medium text-muted">{label}</span>
      <span className="login-field group">
        <Icon className="size-[18px] shrink-0 text-faint transition-colors group-focus-within:text-accent" />
        {children}
        {trailing}
      </span>
    </label>
  )
}

function PasswordField(props: { label: string; value: string; onChange: (value: string) => void; autoComplete: string; placeholder: string }) {
  const [visible, setVisible] = useState(false)
  return (
    <Field
      label={props.label}
      icon={Lock}
      trailing={
        <button
          type="button"
          onClick={() => setVisible(!visible)}
          className="-mr-1 rounded-md p-1 pointer-coarse:-mr-3 pointer-coarse:p-3 text-faint transition-colors hover:text-fg"
          aria-label={visible ? 'Hide password' : 'Show password'}
          title={visible ? 'Hide password' : 'Show password'}
        >
          {visible ? <EyeOff className="size-[18px]" /> : <Eye className="size-[18px]" />}
        </button>
      }
    >
      <input
        required
        type={visible ? 'text' : 'password'}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
        autoComplete={props.autoComplete}
        placeholder={props.placeholder}
        className="login-input"
      />
    </Field>
  )
}

function SubmitButton({ busy, children }: { busy: boolean; children: ReactNode }) {
  return (
    <button
      type="submit"
      disabled={busy}
      className="group relative flex h-12 w-full items-center justify-center rounded-xl bg-accent text-[15px] font-medium text-white shadow-[0_12px_30px_-10px_var(--accent)] transition hover:brightness-110 disabled:opacity-70"
    >
      {busy ? <Loader2 className="size-5 animate-spin" /> : children}
      <span className="absolute right-1.5 flex size-9 items-center justify-center rounded-lg bg-white/15 transition-transform group-hover:translate-x-0.5">
        <ArrowRight className="size-4" />
      </span>
    </button>
  )
}

function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-xl border border-red-500/25 bg-red-500/10 px-3.5 py-2.5 text-[13px] text-red-600 dark:text-red-400">
      {children}
    </p>
  )
}

function ForgotPasswordDialog({ onClose }: { onClose: () => void }) {
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const copy = async () => {
    if (!(await copyText(RESET_COMMAND))) return
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/50 backdrop-blur-sm" onClick={onClose} />
      <div role="dialog" aria-modal="true" aria-labelledby="forgot-title" className="glass-card relative max-h-full w-full max-w-md animate-fade-up overflow-y-auto rounded-3xl p-7">
        <button type="button" onClick={onClose} aria-label="Close" className="absolute top-4 right-4 rounded-md p-1.5 pointer-coarse:p-3 text-muted hover:text-fg">
          <X className="size-4" />
        </button>
        <h3 id="forgot-title" className="text-lg font-semibold">
          Reset your password
        </h3>
        <p className="mt-2 text-sm leading-relaxed text-muted">
          Accounts are stored on this app's server, and there is no reset email. Open PowerShell in the project folder and run:
        </p>
        <div className="mt-4 flex items-center justify-between gap-3 rounded-xl border border-line bg-surface px-4 py-3 font-mono text-sm">
          <code>{RESET_COMMAND}</code>
          <button type="button" onClick={() => void copy()} className="text-muted hover:text-fg" aria-label="Copy command" title="Copy">
            {copied ? <Check className="size-4 text-accent" /> : <Copy className="size-4" />}
          </button>
        </div>
        <p className="mt-3 text-sm leading-relaxed text-muted">It asks for your username and a new password, then you can sign in here.</p>
        <button type="button" onClick={onClose} className="mt-6 h-11 w-full rounded-xl bg-surface-2 text-sm font-medium transition-colors hover:bg-surface">
          Got it
        </button>
      </div>
    </div>
  )
}
