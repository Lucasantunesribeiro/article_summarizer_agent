/** Prefixo que o servidor grava no lugar da URL quando o texto veio de um upload. */
export const FILE_PREFIX = 'arquivo://'

/** Texto para mostrar a origem de um resumo: a URL, ou "Arquivo: nome.pdf". */
export function describeSource(url: string | null | undefined): string {
  if (!url) return ''
  if (url.startsWith(FILE_PREFIX)) return `Arquivo: ${url.slice(FILE_PREFIX.length)}`
  return url
}

export const ACCEPTED_EXTENSIONS = ['.pdf', '.docx', '.txt', '.md']
export const MAX_UPLOAD_MB = 10

/** Erro em português para um arquivo que o servidor recusaria, ou null se está ok. */
export function checkUploadFile(file: File): string | null {
  const name = file.name.toLowerCase()
  if (!ACCEPTED_EXTENSIONS.some((ext) => name.endsWith(ext))) {
    return 'Formato não suportado. Envie PDF, DOCX ou TXT.'
  }
  if (file.size === 0) return 'O arquivo está vazio.'
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
    return `Arquivo grande demais: o limite é ${MAX_UPLOAD_MB} MB.`
  }
  return null
}

/** "820 KB" ou "2,4 MB". */
export function formatFileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / 1024 / 1024).toFixed(1).replace('.', ',')} MB`
}
