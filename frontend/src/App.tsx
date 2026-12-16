import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { lazy, Suspense, type ReactNode } from 'react'
import Layout from './components/Layout'
import ServerWakeBanner from './components/ServerWakeBanner'
import HomePage from './pages/HomePage'
import { useAuth } from './hooks/useAuth'
import { Icon } from './components/Icon'

// A página inicial vai no pacote principal; as outras só baixam quando
// alguém abre a rota (cada uma vira um .js separado no build).
const HistoryPage = lazy(() => import('./pages/HistoryPage'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))
const LoginPage = lazy(() => import('./pages/LoginPage'))
const RegisterPage = lazy(() => import('./pages/RegisterPage'))
const PrivacyPage = lazy(() => import('./pages/PrivacyPage'))

function Carregando() {
  return (
    <div role="status" aria-label="Carregando" className="flex items-center justify-center min-h-[50vh]">
      <Icon name="refresh" className="text-[32px] animate-spin text-slate-400" />
    </div>
  )
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { isAuthenticated, loading } = useAuth()
  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <Icon name="refresh" className="text-[32px] animate-spin text-slate-400" />
      </div>
    )
  }
  if (!isAuthenticated) return <Navigate to="/login" replace />
  return <>{children}</>
}

export default function App() {
  return (
    <BrowserRouter>
      <ServerWakeBanner />
      <Suspense fallback={<Carregando />}>
        <Routes>
          {/* Standalone pages — no nav/footer wrapper */}
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />

          {/* Pages with Layout (header + footer) */}
          <Route path="/" element={<Layout />}>
            <Route index element={<HomePage />} />
            <Route path="privacidade" element={<PrivacyPage />} />
            <Route
              path="historico"
              element={
                <RequireAuth>
                  <HistoryPage />
                </RequireAuth>
              }
            />
            <Route
              path="configuracoes"
              element={
                <RequireAuth>
                  <SettingsPage />
                </RequireAuth>
              }
            />
          </Route>

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}
