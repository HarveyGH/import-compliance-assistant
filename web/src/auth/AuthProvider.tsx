import { useCallback, useState, type ReactNode } from 'react'
import type { User } from '../types'
import { AuthContext } from './useAuth'

// The keys under which the user and the token are saved in the browser's localStorage.
const USER_KEY = 'demo-user'
const TOKEN_KEY = 'auth-token'

// Read the saved user, if any. Returns null when nothing (or something broken) is saved.
function readSavedUser(): User | null {
  try {
    const saved = localStorage.getItem(USER_KEY)
    return saved ? (JSON.parse(saved) as User) : null
  } catch {
    return null
  }
}

function readSavedToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

// Wrap the whole app in this, so every page can reach the current user.
function AuthProvider({ children }: { children: ReactNode }) {
  // Passing the function (not calling it) means it runs only on the first render.
  const [user, setUser] = useState<User | null>(readSavedUser)
  const [token, setToken] = useState<string | null>(readSavedToken)

  // A real login passes the back end's token; a demo login has none.
  // useCallback keeps the same function between renders, so components that list
  // login or logout as an effect dependency do not re-run that effect for nothing.
  const login = useCallback((next: User, nextToken: string | null = null) => {
    localStorage.setItem(USER_KEY, JSON.stringify(next))
    if (nextToken) localStorage.setItem(TOKEN_KEY, nextToken)
    else localStorage.removeItem(TOKEN_KEY)
    setUser(next)
    setToken(nextToken)
  }, [])

  const logout = useCallback(() => {
    localStorage.removeItem(USER_KEY)
    localStorage.removeItem(TOKEN_KEY)
    setUser(null)
    setToken(null)
  }, [])

  return (
    <AuthContext.Provider value={{ user, token, login, logout }}>{children}</AuthContext.Provider>
  )
}

export default AuthProvider
