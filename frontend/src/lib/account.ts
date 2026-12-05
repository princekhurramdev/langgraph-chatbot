import { createContext, useContext } from 'react'

export interface Account {
  email: string
  signOut: () => void
}

export const AccountContext = createContext<Account | null>(null)

/** The signed-in account, or null when login is off. */
export function useAccount() {
  return useContext(AccountContext)
}
