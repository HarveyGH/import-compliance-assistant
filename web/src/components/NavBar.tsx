import { NavLink, useNavigate } from 'react-router'
import { useAuth } from '../auth/useAuth'
import { describeUser } from '../auth/describeUser'

// The bar across the top of every page.
// NavLink adds the class "active" to the link of the page you are on.
function NavBar() {
  const { user } = useAuth()
  const navigate = useNavigate()

  // Logging out happens on its own page; see LogoutPage for why.
  function handleLogout() {
    navigate('/logout')
  }

  return (
    <header className="navbar">
      <span className="brand">Import Compliance Assistant</span>
      {/* Only show the links this user may open */}
      <nav>
        {user && <NavLink to="/chat">Chat</NavLink>}
        {user?.role === 'developer' && <NavLink to="/eval">Evaluation</NavLink>}
      </nav>

      {/* Right side: who is logged in, or a link to log in */}
      <div className="user-area">
        {user ? (
          <>
            <span className="user-label">{describeUser(user)}</span>
            <button className="small-button" onClick={handleLogout}>
              Logout
            </button>
          </>
        ) : (
          <NavLink to="/login">Login</NavLink>
        )}
      </div>
    </header>
  )
}

export default NavBar
