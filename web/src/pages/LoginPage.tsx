import { useLocation, useNavigate } from 'react-router'
import { DEMO_CUSTOMER_ID, describeUser } from '../auth/describeUser'
import { useAuth } from '../auth/useAuth'
import { CUSTOMER_TYPES } from '../auth/visibleCases'
import RealLogin from '../components/RealLogin'
import { useApiStatus } from '../hooks/useApiStatus'
import { useEvalData } from '../hooks/useEvalData'
import type { User } from '../types'

// Log in. With the back end running: real login forms.
// Without it (for example the public site): pick a demo role.
function LoginPage() {
  const { user, token, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const { data, error, loading } = useEvalData()
  const apiStatus = useApiStatus()

  // If RequireAuth sent us here, it saved the page we wanted in location.state.
  // After logging in we go back there; otherwise to the chat.
  const from = (location.state as { from?: string } | null)?.from ?? '/chat'

  // Every customer who has questions of their own, each listed once.
  // A Set (like a Python set) keeps only one copy of each id.
  const ids = new Set<number>()
  for (const item of data?.cases ?? []) {
    if (CUSTOMER_TYPES.includes(item.type) && item.customerId !== null) {
      ids.add(item.customerId)
    }
  }
  const customerIds = [...ids].sort((a, b) => a - b) // smallest id first

  // Save the chosen user (and the back end's token, if any), then go to the page we came from.
  function handleLogin(next: User, nextToken: string | null = null) {
    login(next, nextToken)
    navigate(from, { replace: true })
  }

  return (
    <main className="page">
      <h1>Login</h1>

      {/* Is the FastAPI back end running? */}
      <p className="api-status">
        <span className={`dot ${apiStatus}`} />
        {apiStatus === 'checking' && 'Checking the back end...'}
        {apiStatus === 'online' && 'Back end connected: real login.'}
        {apiStatus === 'offline' && 'Back end not running: demo mode only.'}
      </p>

      {user && (
        <p className="subtitle">
          You are logged in as {describeUser(user)}
          {token ? ' through the back end.' : ' in demo mode.'}
        </p>
      )}

      {apiStatus === 'online' && <RealLogin onLoggedIn={handleLogin} />}

      {apiStatus === 'offline' && (
        <>
          <p className="demo-note">
            Demo mode: the role is switched in the browser only. There is no password and no real
            security.
          </p>

          <h2>Developer</h2>
          <p className="subtitle">Sees every question, the execution trace and the evaluation pages.</p>
          <button className="role-button" onClick={() => handleLogin({ role: 'developer' })}>
            Developer
          </button>

          <h2>Customer</h2>
          <p className="subtitle">Sees the public document questions plus their own questions.</p>

          {loading && <p className="status">Loading customers...</p>}
          {error && <p className="status error">Could not load eval.json ({error}).</p>}

          {/* The public version publishes no customer questions, so offer one demo customer instead */}
          {data && customerIds.length === 0 && (
            <>
              <p className="subtitle">
                This public version contains only the document questions. The demo customer sees
                them without the execution trace.
              </p>
              <button
                className="role-button"
                onClick={() => handleLogin({ role: 'customer', customerId: DEMO_CUSTOMER_ID })}
              >
                Demo customer
              </button>
            </>
          )}

          <div className="customer-grid">
            {customerIds.map((id) => (
              <button
                key={id}
                className="role-button"
                onClick={() => handleLogin({ role: 'customer', customerId: id })}
              >
                Customer {id}
              </button>
            ))}
          </div>
        </>
      )}
    </main>
  )
}

export default LoginPage
