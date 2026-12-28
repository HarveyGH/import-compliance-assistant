import { useEffect, useState } from 'react'
import { getCustomers } from '../api/ask'
import { useAuth } from '../auth/useAuth'
import type { CustomerOption } from '../types'

// The developer's "ask as" menu: loaded once when `enabled` turns true.
export function useCustomers(enabled: boolean) {
  const { token } = useAuth()
  const [customers, setCustomers] = useState<CustomerOption[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!enabled || !token) return
    let cancelled = false
    getCustomers(token)
      .then((list) => {
        if (!cancelled) setCustomers(list)
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err))
      })
    return () => {
      cancelled = true
    }
  }, [enabled, token])

  return { customers, error }
}
