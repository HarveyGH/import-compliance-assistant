import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import ForbiddenPage from '../pages/ForbiddenPage'
import type { User } from '../types'
import { useAuth } from './useAuth'

type RequireAuthProps = {
  children: ReactNode
  role?: User['role'] // optional: if given, only this role may enter
}

// A guard around a page:
//   - nobody logged in  -> go to the login page (and remember where we were going)
//   - wrong role        -> show "no permission" instead of the page
//   - otherwise         -> show the page
function RequireAuth({ children, role }: RequireAuthProps) {
  const { user } = useAuth()
  const location = useLocation()

  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />
  }

  if (role && user.role !== role) {
    return <ForbiddenPage />
  }

  return children
}

export default RequireAuth
