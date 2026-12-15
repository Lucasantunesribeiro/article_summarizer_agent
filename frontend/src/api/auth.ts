import { apiClient } from './client'

export interface AuthUser {
  id: string
  username: string
  role: string
}

export async function login(username: string, password: string): Promise<void> {
  await apiClient.post('/api/auth/login', { username, password })
}

/** Sessão de visitante: sem cadastro, vê os próprios resumos e os exemplos. */
export async function loginAsGuest(): Promise<void> {
  await apiClient.post('/api/auth/guest')
}

export async function logout(): Promise<void> {
  await apiClient.post('/api/auth/logout')
}

/** Usuário da sessão atual, ou null para visitante sem login. */
export async function getCurrentUser(): Promise<AuthUser | null> {
  const res = await apiClient.get('/api/auth/me')
  return (res.data.user ?? null) as AuthUser | null
}

export async function refreshToken(): Promise<string> {
  const res = await apiClient.post('/api/auth/refresh')
  return res.data.access_token as string
}

export async function register(username: string, password: string): Promise<void> {
  await apiClient.post('/api/auth/register', { username, password })
}
