import { Link } from 'react-router'

// Shown when a logged-in user opens a page their role may not see.
function ForbiddenPage() {
  return (
    <main className="page">
      <h1>No permission</h1>
      <p className="status error">This page is for the developer only.</p>
      <p>
        <Link to="/chat">Back to the chat</Link>
      </p>
    </main>
  )
}

export default ForbiddenPage
