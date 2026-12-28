import { useEffect, useState } from 'react'
import { ApiError, getJson } from '../api/client'
import { useAuth } from '../auth/useAuth'
import type { EvalData } from '../types'

// Which set of data a page needs from the back end:
//   'cases' - the questions this user may see (the chat page)
//   'eval'  - everything, developer only (the evaluation pages)
export type EvalSource = 'cases' | 'eval'

// Loads the evaluation data once, after the first render, and again when the login changes.
//   Logged in through the back end (there is a token): ask the back end, which filters
//   the data for this user on the server.
//   Demo mode (no token): read the public file, which holds the document questions only.
// Returns the data, an error message, and whether it is still loading.
export function useEvalData(source: EvalSource = 'cases') {
  const { token, logout } = useAuth()
  const [data, setData] = useState<EvalData | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    // Set to true if the component goes away before the answer arrives,
    // so we do not update state that nobody is showing any more.
    let cancelled = false

    async function load() {
      try {
        let json: EvalData
        if (token) {
          json = await getJson<EvalData>(`/api/${source}`, token)
        } else {
          const response = await fetch('/data/eval.json')
          if (!response.ok) throw new Error(`HTTP ${response.status}`)
          json = await response.json()
        }
        if (!cancelled) setData(json)
      } catch (err) {
        if (cancelled) return
        // 401: the token expired or is no longer valid. Forget it; RequireAuth then
        // sends the user to the login page, and back here after logging in.
        if (err instanceof ApiError && err.status === 401) {
          logout()
          return
        }
        setError(err instanceof Error ? err.message : String(err))
      }
    }

    load()

    // Clean-up: React calls this when the component is removed or the login changes.
    return () => {
      cancelled = true
    }
  }, [token, source, logout]) // run again when any of these change

  const loading = data === null && error === null
  return { data, error, loading }
}
