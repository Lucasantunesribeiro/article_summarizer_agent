import axios, { type InternalAxiosRequestConfig } from 'axios'
import { looksLikeSleepingServer, reportServerUnavailable } from './serverStatus'

declare module 'axios' {
  interface AxiosRequestConfig {
    /** Marca o pedido já repetido depois de renovar a sessão (evita laço). */
    _retriedAfterRefresh?: boolean
  }
}

export const REFRESH_URL = '/api/auth/refresh'

// Rotas de entrada e saída: um 401 nelas é resposta final (senha errada,
// sessão sem refresh), não sinal de que a sessão expirou.
const SESSION_ENDPOINTS = [
  '/api/auth/login',
  '/api/auth/register',
  '/api/auth/guest',
  '/api/auth/logout',
  REFRESH_URL,
]

export const apiClient = axios.create({
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
})

/**
 * Mensagem para mostrar à pessoa: a que o servidor mandou em `error`, ou o
 * texto padrão. Nunca o "Request failed with status code 400" do axios.
 */
export function apiErrorMessage(err: unknown, fallback: string): string {
  if (axios.isAxiosError(err)) {
    const serverMessage = (err.response?.data as { error?: unknown } | undefined)?.error
    if (typeof serverMessage === 'string' && serverMessage.trim()) return serverMessage
    if (!err.response) return 'Sem conexão com o servidor. Confira a internet e tente de novo.'
  }
  return fallback
}

function readCookie(name: string): string | undefined {
  return document.cookie
    .split('; ')
    .find((row) => row.startsWith(`${name}=`))
    ?.split('=')[1]
}

// Inject CSRF token from cookie on mutating requests. O refresh confere o
// token do cookie de refresh; os demais pedidos, o do cookie de acesso.
apiClient.interceptors.request.use((config) => {
  if (['post', 'put', 'patch', 'delete'].includes(config.method?.toLowerCase() ?? '')) {
    const cookieName = config.url === REFRESH_URL ? 'csrf_refresh_token' : 'csrf_access_token'
    const csrfToken = readCookie(cookieName)
    if (csrfToken) {
      config.headers['X-CSRF-TOKEN'] = csrfToken
    }
  }
  return config
})

// Vários pedidos podem receber 401 ao mesmo tempo: todos esperam a mesma
// renovação, em vez de cada um pedir um token novo.
let pendingRefresh: Promise<void> | null = null

function renewSession(): Promise<void> {
  if (!pendingRefresh) {
    pendingRefresh = apiClient
      .post(REFRESH_URL)
      .then(() => undefined)
      .finally(() => {
        pendingRefresh = null
      })
  }
  return pendingRefresh
}

function shouldRenewSession(status: number | undefined, config?: InternalAxiosRequestConfig): boolean {
  return (
    status === 401 &&
    config !== undefined &&
    !config._retriedAfterRefresh &&
    !SESSION_ENDPOINTS.includes(config.url ?? '')
  )
}

apiClient.interceptors.response.use(undefined, async (error) => {
  if (!axios.isAxiosError(error) || error.code === 'ERR_CANCELED') {
    return Promise.reject(error)
  }

  // Servidor dormindo (cold start do Render) ou reiniciando: mostra o aviso
  // "acordando o servidor" e deixa o erro seguir para quem chamou.
  const contentType = error.response?.headers?.['content-type'] as string | undefined
  if (looksLikeSleepingServer(error.response?.status, contentType)) {
    reportServerUnavailable()
  }

  // Token de acesso vencido: renova com o cookie de refresh e repete o pedido
  // uma vez. Sem refresh válido (visitante, sessão encerrada), o 401 original
  // segue e a tela trata como "não logado".
  const config = error.config
  if (config && shouldRenewSession(error.response?.status, config)) {
    config._retriedAfterRefresh = true
    try {
      await renewSession()
    } catch {
      return Promise.reject(error)
    }
    return apiClient.request(config)
  }

  return Promise.reject(error)
})
