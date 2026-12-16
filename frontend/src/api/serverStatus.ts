/**
 * Estado "servidor acordando".
 *
 * No plano gratuito do Render o serviço dorme após 15 min sem tráfego e leva
 * ~50 s para voltar. Enquanto isso o proxy do Render responde 502/503/504 ou
 * a conexão cai. Quando isso acontece, marcamos o estado como "acordando" e
 * consultamos /health até o servidor responder; a UI mostra um aviso em vez
 * de erros soltos.
 */

type Listener = () => void

const PROBE_INTERVAL_MS = 4000
const PROBE_TIMEOUT_MS = 8000
const GIVE_UP_AFTER_MS = 3 * 60 * 1000

let waking = false
let probing = false
const listeners = new Set<Listener>()

function emit() {
  listeners.forEach((listener) => listener())
}

export function subscribeServerWaking(listener: Listener): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function isServerWaking(): boolean {
  return waking
}

async function healthOk(): Promise<boolean> {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS)
  try {
    const response = await fetch('/health', { cache: 'no-store', signal: controller.signal })
    return response.ok
  } catch {
    return false
  } finally {
    window.clearTimeout(timer)
  }
}

async function probeUntilAwake() {
  if (probing) return
  probing = true
  const startedAt = Date.now()
  try {
    while (Date.now() - startedAt < GIVE_UP_AFTER_MS) {
      if (await healthOk()) break
      await new Promise((resolve) => window.setTimeout(resolve, PROBE_INTERVAL_MS))
    }
  } finally {
    probing = false
    waking = false
    emit()
  }
}

/** Chamado quando uma requisição falha de um jeito típico de servidor dormindo. */
export function reportServerUnavailable() {
  if (!waking) {
    waking = true
    emit()
  }
  void probeUntilAwake()
}

/**
 * Decide se um erro HTTP indica servidor dormindo/reiniciando.
 * O 503 da própria API (fila cheia) vem em JSON e não conta.
 */
export function looksLikeSleepingServer(status: number | undefined, contentType: string | undefined): boolean {
  if (status === undefined) return true // sem resposta: rede caiu ou proxy fechou a conexão
  if (status === 502 || status === 504) return true
  if (status === 503) return !(contentType ?? '').includes('application/json')
  return false
}
