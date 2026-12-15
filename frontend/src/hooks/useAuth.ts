import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getCurrentUser } from '../api/auth'

export interface AuthState {
  isAuthenticated: boolean
  loading: boolean
  username: string | null
  role: string | null
}

export const AUTH_QUERY_KEY = ['auth', 'me'] as const

/**
 * Sessão do usuário. Todos os componentes que chamam useAuth compartilham
 * a mesma consulta (uma requisição só), e um erro de rede conta como
 * "não logado" em vez de quebrar a tela.
 */
export function useAuth(): AuthState {
  const { data, isPending } = useQuery({
    queryKey: AUTH_QUERY_KEY,
    queryFn: getCurrentUser,
    staleTime: 5 * 60 * 1000,
    retry: false,
  })

  return {
    isAuthenticated: Boolean(data),
    loading: isPending,
    username: data?.username ?? null,
    role: data?.role ?? null,
  }
}

/** Força a releitura da sessão depois de login ou logout. */
export function useRefreshAuth(): () => Promise<void> {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY })
}
