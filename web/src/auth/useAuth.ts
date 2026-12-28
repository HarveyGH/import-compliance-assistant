import { createContext, useContext } from 'react'
import type { User } from '../types'

// What every component can get from useAuth().
export type AuthContextValue = {
  user: User | null // null = nobody is logged in
  token: string | null // the back end's login token; null in demo mode
  login: (user: User, token?: string | null) => void
  logout: () => void
}

// The "channel" the value travels through. It starts empty (null)
// and gets its real value from <AuthProvider>.
export const AuthContext = createContext<AuthContextValue | null>(null)

// Any component calls useAuth() to get { user, token, login, logout }.
export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside <AuthProvider>')
  return value
}
