import { useEffect, useState } from 'react'

export type ApiStatus = 'checking' | 'online' | 'offline'

// Asks the back end's /api/health once, after the first render.
// "offline" covers every failure: the back end is not running (the dev proxy answers
// with an error), or there is no back end at all (the public site answers with the
// HTML page instead of JSON).
export function useApiStatus(): ApiStatus {
  const [status, setStatus] = useState<ApiStatus>('checking')

  useEffect(() => {
    let cancelled = false

    async function check() {
      try {
        const response = await fetch('/api/health')
        const body: { status?: string } = await response.json()
        if (!cancelled) setStatus(response.ok && body.status === 'ok' ? 'online' : 'offline')
      } catch {
        if (!cancelled) setStatus('offline')
      }
    }

    check()
    return () => {
      cancelled = true
    }
  }, [])

  return status
}
