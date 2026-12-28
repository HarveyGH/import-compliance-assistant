import { Navigate, Route, Routes } from 'react-router'
import './App.css'
import RequireAuth from './auth/RequireAuth'
import NavBar from './components/NavBar'
import ChatPage from './pages/ChatPage'
import EvalDetailPage from './pages/EvalDetailPage'
import EvalPage from './pages/EvalPage'
import LoginPage from './pages/LoginPage'
import LogoutPage from './pages/LogoutPage'
import NotFoundPage from './pages/NotFoundPage'

// App is the frame of the site: the nav bar on top,
// and below it whichever page matches the address.
function App() {
  return (
    <div className="layout">
      <NavBar />

      <Routes>
        <Route path="/" element={<Navigate to="/chat" replace />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/logout" element={<LogoutPage />} />

        {/* Any logged-in user */}
        <Route
          path="/chat"
          element={
            <RequireAuth>
              <ChatPage />
            </RequireAuth>
          }
        />

        {/* Developer only */}
        <Route
          path="/eval"
          element={
            <RequireAuth role="developer">
              <EvalPage />
            </RequireAuth>
          }
        />
        <Route
          path="/eval/:id"
          element={
            <RequireAuth role="developer">
              <EvalDetailPage />
            </RequireAuth>
          }
        />

        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </div>
  )
}

export default App
