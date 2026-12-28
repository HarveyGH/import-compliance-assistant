import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { User } from '../types'
import RequireAuth from './RequireAuth'
import { AuthContext } from './useAuth'

// Draw a tiny app: a login page and a developer-only page, starting at /eval.
// MemoryRouter is a router for tests: it keeps the address in memory, not in a browser.
function renderAt(user: User | null) {
  render(
    <AuthContext.Provider value={{ user, token: null, login: () => {}, logout: () => {} }}>
      <MemoryRouter initialEntries={['/eval']}>
        <Routes>
          <Route path="/login" element={<p>Login page</p>} />
          <Route
            path="/eval"
            element={
              <RequireAuth role="developer">
                <p>Secret dashboard</p>
              </RequireAuth>
            }
          />
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  )
}

describe('RequireAuth', () => {
  it('sends a visitor who is not logged in to the login page', () => {
    renderAt(null)
    expect(screen.getByText('Login page')).toBeInTheDocument()
    expect(screen.queryByText('Secret dashboard')).not.toBeInTheDocument()
  })

  it('shows a customer "No permission" on a developer page', () => {
    renderAt({ role: 'customer', customerId: 22 })
    expect(screen.getByText('No permission')).toBeInTheDocument()
    expect(screen.queryByText('Secret dashboard')).not.toBeInTheDocument()
  })

  it('lets the developer in', () => {
    renderAt({ role: 'developer' })
    expect(screen.getByText('Secret dashboard')).toBeInTheDocument()
  })
})
