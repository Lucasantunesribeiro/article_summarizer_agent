import { apiClient } from './client'

export interface SubmitTaskParams {
  url: string
  method?: 'extractive' | 'generative'
  length?: 'short' | 'medium' | 'long'
  idempotencyKey?: string
}

export interface Task {
  id: string
  status: string
  progress: number
  message: string | null
  url: string
  method: string
  length: string
  created_at: string
  finished_at: string | null
  summary: string | null
  error: string | null
  /** Resumo de exemplo carregado pelo servidor, mostrado ao visitante. */
  is_example?: boolean
  result?: {
    summary: string
    method_used: string
    execution_time: number
    statistics: Record<string, unknown>
  }
}

export async function submitTask(params: SubmitTaskParams): Promise<{ task_id: string }> {
  const headers: Record<string, string> = {}
  if (params.idempotencyKey) {
    headers['X-Idempotency-Key'] = params.idempotencyKey
  }
  const { data } = await apiClient.post(
    '/api/sumarizar',
    {
      url: params.url,
      method: params.method ?? 'extractive',
      length: params.length ?? 'medium',
    },
    { headers }
  )
  return data
}

export interface SubmitFileParams {
  file: File
  method?: 'extractive' | 'generative'
  length?: 'short' | 'medium' | 'long'
}

export async function submitFile(params: SubmitFileParams): Promise<{ task_id: string }> {
  const form = new FormData()
  form.append('arquivo', params.file)
  form.append('method', params.method ?? 'extractive')
  form.append('length', params.length ?? 'medium')
  // Sem este cabeçalho o axios converteria o FormData em JSON (o padrão do
  // cliente é application/json); com ele, o navegador põe o boundary.
  const { data } = await apiClient.post('/api/sumarizar-arquivo', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

export async function pollTask(taskId: string): Promise<{ task: Task }> {
  const { data } = await apiClient.get(`/api/tarefa/${taskId}`)
  return data
}

export async function downloadFile(taskId: string, fmt: string): Promise<Blob> {
  const { data } = await apiClient.get(`/api/download/${taskId}/${fmt}`, {
    responseType: 'blob',
  })
  return data
}
