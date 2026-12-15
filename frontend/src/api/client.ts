import axios from 'axios'
import { looksLikeSleepingServer, reportServerUnavailable } from './serverStatus'

export const apiClient = axios.create({
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
})

// Inject CSRF token from cookie on mutating requests
apiClient.interceptors.request.use((config) => {
  if (['post', 'put', 'patch', 'delete'].includes(config.method?.toLowerCase() ?? '')) {
    const csrfToken = document.cookie
      .split('; ')
      .find((row) => row.startsWith('csrf_access_token='))
      ?.split('=')[1]
    if (csrfToken) {
      config.headers['X-CSRF-TOKEN'] = csrfToken
    }
  }
  return config
})

// Servidor dormindo (cold start do Render) ou reiniciando: mostra o aviso
// "acordando o servidor" e deixa o erro seguir para quem chamou.
apiClient.interceptors.response.use(undefined, (error) => {
  if (axios.isAxiosError(error) && error.code !== 'ERR_CANCELED') {
    const contentType = error.response?.headers?.['content-type'] as string | undefined
    if (looksLikeSleepingServer(error.response?.status, contentType)) {
      reportServerUnavailable()
    }
  }
  return Promise.reject(error)
})
