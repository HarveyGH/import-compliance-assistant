import { useState, type FormEvent } from 'react'
import { loginCustomer, loginDeveloper } from '../api/auth'
import type { User } from '../types'

type RealLoginProps = {
  onLoggedIn: (user: User, token: string) => void
}

// The two login forms used when the back end is running:
// a customer logs in with email + password, the developer with a password only
// (there is just one developer account, so a user name would add nothing).
function RealLogin({ onLoggedIn }: RealLoginProps) {
  const [email, setEmail] = useState('')
  const [customerPassword, setCustomerPassword] = useState('')
  const [developerPassword, setDeveloperPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false) // true while waiting for the back end

  // Shared by both forms: stop the page reload, call the back end, report the result.
  async function submit(event: FormEvent<HTMLFormElement>, send: () => Promise<{ user: User; token: string }>) {
    event.preventDefault() // a form would otherwise reload the whole page
    setBusy(true)
    setError(null)
    try {
      const { user, token } = await send()
      onLoggedIn(user, token)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="login-forms">
        <form
          className="login-card"
          onSubmit={(e) => submit(e, () => loginCustomer(email, customerPassword))}
        >
          <h2>Customer</h2>
          <p className="subtitle">Sees the document questions plus their own questions.</p>
          <label>
            Email
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="username"
              required
            />
          </label>
          <label>
            Password
            <input
              type="password"
              value={customerPassword}
              onChange={(e) => setCustomerPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
          <button className="role-button" type="submit" disabled={busy}>
            Log in as customer
          </button>
        </form>

        <form className="login-card" onSubmit={(e) => submit(e, () => loginDeveloper(developerPassword))}>
          <h2>Developer</h2>
          <p className="subtitle">Sees every question, the execution trace and the evaluation pages.</p>
          <label>
            Password
            <input
              type="password"
              value={developerPassword}
              onChange={(e) => setDeveloperPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
          <button className="role-button" type="submit" disabled={busy}>
            Log in as developer
          </button>
        </form>
      </div>

      {error && <p className="status error">{error}</p>}
    </>
  )
}

export default RealLogin
