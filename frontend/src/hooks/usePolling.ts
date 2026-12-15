import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import { pollTask } from '../api/tasks'

const POLL_INTERVAL_MS = 2000
// O backend marca tarefas órfãs como falhas em 10 min; o frontend desiste antes.
export const MAX_POLL_MS = 6 * 60 * 1000
const TERMINAL_STATUSES = new Set(['done', 'failed', 'error'])

function isNotFound(error: unknown): boolean {
  return isAxiosError(error) && error.response?.status === 404
}

/**
 * Consulta o status de uma tarefa a cada 2 s até ela terminar.
 *
 * Para de consultar quando a tarefa termina, quando o servidor responde 404
 * (tarefa perdida num reinício) ou depois de MAX_POLL_MS. Nos dois últimos
 * casos `pollError` traz uma mensagem pronta para a tela, em vez de deixar o
 * usuário olhando um carregamento infinito.
 */
export function usePolling(taskId: string | null, enabled: boolean) {
  const [timedOutTaskId, setTimedOutTaskId] = useState<string | null>(null)
  const active = enabled && taskId !== null

  const query = useQuery({
    queryKey: ['task', taskId],
    queryFn: () => pollTask(taskId!),
    enabled: active && timedOutTaskId !== taskId,
    retry: (failureCount, error) => !isNotFound(error) && failureCount < 3,
    refetchInterval: (q) => {
      const status = q.state.data?.task?.status
      if (status && TERMINAL_STATUSES.has(status)) return false
      if (isNotFound(q.state.error)) return false
      return POLL_INTERVAL_MS
    },
  })

  const status = query.data?.task?.status
  const finished = status !== undefined && TERMINAL_STATUSES.has(status)

  useEffect(() => {
    if (!active || finished) return
    const timer = window.setTimeout(() => setTimedOutTaskId(taskId), MAX_POLL_MS)
    return () => window.clearTimeout(timer)
  }, [active, finished, taskId])

  let pollError: string | null = null
  if (!finished && active) {
    if (isNotFound(query.error)) {
      pollError =
        'Não encontramos esta tarefa. O servidor pode ter reiniciado; envie o artigo de novo.'
    } else if (timedOutTaskId === taskId) {
      pollError = 'O resumo está demorando demais. Tente de novo em alguns instantes.'
    } else if (query.isError) {
      pollError = 'Perdemos a conexão com o servidor. Verifique sua internet e tente de novo.'
    }
  }

  return { ...query, pollError }
}
