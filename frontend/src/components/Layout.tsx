import { Suspense } from 'react'
import { Outlet, Link, useNavigate } from 'react-router-dom'
import { useAuth, useRefreshAuth } from '../hooks/useAuth'
import { logout } from '../api/auth'
import { Icon } from './Icon'

export default function Layout() {
  const { isAuthenticated, username, role } = useAuth()
  const refreshAuth = useRefreshAuth()
  const navigate = useNavigate()

  const handleLogout = async () => {
    try {
      await logout()
    } finally {
      await refreshAuth()
      navigate('/login')
    }
  }

  return (
    <div className="min-h-screen flex flex-col bg-background-light dark:bg-background-dark">
      {/* Sticky header */}
      <header className="flex items-center justify-between gap-2 whitespace-nowrap border-b border-slate-200 dark:border-slate-800 px-4 sm:px-6 py-3 bg-background-light/95 dark:bg-background-dark/95 backdrop-blur sticky top-0 z-50">
        <div className="flex items-center gap-4 min-w-0">
          <Link to="/" className="flex items-center gap-2 sm:gap-3 group min-w-0 rounded-lg">
            <div className="size-8 bg-primary rounded-lg flex items-center justify-center text-white shrink-0">
              <Icon name="auto_awesome" className="text-[18px]" />
            </div>
            <h2 className="text-slate-900 dark:text-white text-base sm:text-lg font-bold leading-tight tracking-[-0.015em] truncate">
              Sumarizador.ai
            </h2>
          </Link>
        </div>

        <nav aria-label="Principal" className="flex items-center gap-2 sm:gap-3 shrink-0">
          <Link
            to="/"
            aria-label="Novo resumo"
            className="flex items-center justify-center rounded-lg h-10 w-10 sm:w-auto sm:px-4 bg-primary text-white text-sm font-bold transition hover:opacity-90"
          >
            <Icon name="add" className="text-[18px] sm:mr-1.5" />
            <span className="hidden sm:inline">Novo Resumo</span>
          </Link>

          <Link
            to="/historico"
            className="flex items-center justify-center rounded-lg h-10 w-10 bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-white transition hover:bg-primary/20"
            aria-label="Histórico"
          >
            <Icon name="history" className="text-[20px]" />
          </Link>

          {isAuthenticated ? (
            <>
              {username && (
                <span className="hidden sm:block text-sm text-slate-500 dark:text-slate-400 max-w-[120px] truncate">
                  {username}
                </span>
              )}
              {role === 'admin' && (
                <Link
                  to="/configuracoes"
                  className="flex items-center justify-center rounded-lg h-10 w-10 bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-white transition hover:bg-primary/20"
                  aria-label="Configurações"
                >
                  <Icon name="settings" className="text-[20px]" />
                </Link>
              )}
              <button
                onClick={handleLogout}
                className="flex items-center gap-1.5 rounded-lg h-10 px-3 bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-white text-sm font-medium transition hover:bg-red-100 dark:hover:bg-red-900/30 hover:text-red-600 dark:hover:text-red-400"
                aria-label="Sair da conta"
              >
                <Icon name="logout" className="text-[18px]" />
                <span className="hidden sm:block">Sair</span>
              </button>
            </>
          ) : (
            <Link
              to="/login"
              className="flex items-center justify-center rounded-lg h-10 px-3 sm:px-4 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 text-sm font-medium hover:bg-slate-100 dark:hover:bg-slate-800 transition"
            >
              Entrar
            </Link>
          )}
        </nav>
      </header>

      {/* Page content */}
      <main className="flex-1">
        <Suspense
          fallback={
            <div role="status" aria-label="Carregando" className="flex justify-center py-24">
              <Icon name="refresh" className="text-[32px] animate-spin text-slate-400" />
            </div>
          }
        >
          <Outlet />
        </Suspense>
      </main>

      {/* Footer */}
      <footer className="border-t border-slate-200 dark:border-slate-800 py-5 px-6">
        <p className="text-center text-xs text-slate-600 dark:text-slate-400">
          &copy; {new Date().getFullYear()} Sumarizador.ai — Powered by Clean Architecture Flask + React
          {' · '}
          <Link to="/privacidade" className="underline underline-offset-2 hover:text-primary">
            Termos e privacidade
          </Link>
        </p>
      </footer>
    </div>
  )
}
