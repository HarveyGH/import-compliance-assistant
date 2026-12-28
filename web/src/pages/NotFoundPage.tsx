import { Link } from 'react-router'

// Shown for any address that no other route matches.
function NotFoundPage() {
  return (
    <main className="page">
      <h1>Page not found</h1>
      <p className="subtitle">There is no page at this address.</p>
      <Link to="/chat">Go to the chat</Link>
    </main>
  )
}

export default NotFoundPage