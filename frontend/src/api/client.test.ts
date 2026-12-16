// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { AxiosAdapter, InternalAxiosRequestConfig } from 'axios'
import { apiClient, REFRESH_URL } from './client'

interface Call {
  method: string
  url: string
  csrf: string | undefined
}

/**
 * Servidor de mentira: guarda cada pedido e responde conforme `respond`.
 * Substitui o adaptador HTTP do axios, então os interceptadores reais rodam.
 */
function fakeServer(respond: (config: InternalAxiosRequestConfig, calls: Call[]) => number) {
  const calls: Call[] = []
  const adapter: AxiosAdapter = async (config) => {
    calls.push({
      method: (config.method ?? 'get').toUpperCase(),
      url: config.url ?? '',
      csrf: config.headers?.['X-CSRF-TOKEN'] as string | undefined,
    })
    const status = respond(config, calls)
    const response = { data: {}, status, statusText: '', headers: {}, config }
    if (status >= 400) {
      const error = Object.assign(new Error(`HTTP ${status}`), {
        isAxiosError: true,
        config,
        response,
      })
      throw error
    }
    return response
  }
  return { adapter, calls }
}

const originalAdapter = apiClient.defaults.adapter

function setCookie(name: string, value: string) {
  document.cookie = `${name}=${value}; path=/`
}

describe('apiClient: renovação da sessão', () => {
  beforeEach(() => {
    setCookie('csrf_access_token', 'csrf-acesso')
    setCookie('csrf_refresh_token', 'csrf-refresh')
  })

  afterEach(() => {
    apiClient.defaults.adapter = originalAdapter
  })

  it('renova o token e repete o pedido quando o acesso venceu', async () => {
    let renewed = false
    const server = fakeServer((config) => {
      if (config.url === REFRESH_URL) {
        renewed = true
        return 200
      }
      return renewed ? 200 : 401
    })
    apiClient.defaults.adapter = server.adapter

    const res = await apiClient.get('/api/historico')

    expect(res.status).toBe(200)
    expect(server.calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      'GET /api/historico',
      `POST ${REFRESH_URL}`,
      'GET /api/historico',
    ])
  })

  it('manda ao refresh o CSRF do cookie de refresh, não o de acesso', async () => {
    let renewed = false
    const server = fakeServer((config) => {
      if (config.url === REFRESH_URL) {
        renewed = true
        return 200
      }
      return renewed ? 200 : 401
    })
    apiClient.defaults.adapter = server.adapter

    await apiClient.post('/api/sumarizar', { url: 'https://example.com' })

    expect(server.calls.map((c) => c.csrf)).toEqual(['csrf-acesso', 'csrf-refresh', 'csrf-acesso'])
  })

  it('faz um refresh só para vários pedidos que vencem juntos', async () => {
    let renewed = false
    const server = fakeServer((config) => {
      if (config.url === REFRESH_URL) {
        renewed = true
        return 200
      }
      return renewed ? 200 : 401
    })
    apiClient.defaults.adapter = server.adapter

    await Promise.all([apiClient.get('/api/historico'), apiClient.get('/api/estatisticas')])

    expect(server.calls.filter((c) => c.url === REFRESH_URL)).toHaveLength(1)
  })

  it('devolve o 401 original quando não há refresh válido (visitante)', async () => {
    const server = fakeServer(() => 401)
    apiClient.defaults.adapter = server.adapter

    await expect(apiClient.get('/api/historico')).rejects.toMatchObject({
      response: { status: 401 },
      config: { url: '/api/historico' },
    })
    expect(server.calls.map((c) => c.url)).toEqual(['/api/historico', REFRESH_URL])
  })

  it('não tenta renovar quando o login responde 401 (senha errada)', async () => {
    const server = fakeServer(() => 401)
    apiClient.defaults.adapter = server.adapter

    await expect(apiClient.post('/api/auth/login', {})).rejects.toBeTruthy()
    expect(server.calls.map((c) => c.url)).toEqual(['/api/auth/login'])
  })

  it('repete o pedido uma vez só, mesmo que o 401 continue', async () => {
    const server = fakeServer((config) => (config.url === REFRESH_URL ? 200 : 401))
    apiClient.defaults.adapter = server.adapter

    await expect(apiClient.get('/api/historico')).rejects.toBeTruthy()
    expect(server.calls.map((c) => c.url)).toEqual(['/api/historico', REFRESH_URL, '/api/historico'])
  })
})
