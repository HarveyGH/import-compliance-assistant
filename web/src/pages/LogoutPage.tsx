import { useEffect } from 'react'
import { Navigate } from 'react-router'
import { useAuth } from '../auth/useAuth'

// Logging out is its own page. The nav bar first moves here (a page with no guard),
// and only then is the user forgotten. If the user were forgotten while still on a
// protected page, its RequireAuth would save that page as "where to go after login",
// and the next person to log in would land on the previous user's page.
function LogoutPage() {
  const { logout } = useAuth()

  useEffect(() => {
    logout()
  }, [logout])

  return <Navigate to="/login" replace />
}

export default LogoutPage
