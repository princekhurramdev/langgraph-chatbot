import { cn } from '../lib/utils'

/**
 * The app's logo: the purple orb from the start page, at any size.
 * `spinning` slowly rotates it to show the assistant is working.
 */
export function OrbLogo({ size = 20, spinning, className }: { size?: number; spinning?: boolean; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn('orb-logo', spinning && 'orb-logo-spin', className)}
      style={{ width: size, height: size }}
    />
  )
}
