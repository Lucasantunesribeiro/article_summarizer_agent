import { describe, expect, it } from 'vitest'
import { AxiosError, AxiosHeaders } from 'axios'
import { apiErrorMessage } from '../api/client'
import { checkUploadFile, describeSource, formatFileSize } from './source'

function fakeFile(name: string, size: number): File {
  return new File([new Uint8Array(size)], name)
}

describe('describeSource', () => {
  it('mostra o nome do arquivo no lugar do prefixo interno', () => {
    expect(describeSource('arquivo://relatorio.pdf')).toBe('Arquivo: relatorio.pdf')
  })
  it('deixa URLs como estão', () => {
    expect(describeSource('https://exemplo.com/a')).toBe('https://exemplo.com/a')
  })
})

describe('checkUploadFile', () => {
  it('aceita PDF, DOCX, TXT e MD', () => {
    for (const name of ['a.pdf', 'b.DOCX', 'c.txt', 'd.md']) {
      expect(checkUploadFile(fakeFile(name, 10))).toBeNull()
    }
  })
  it('recusa formato desconhecido, arquivo vazio e acima de 10 MB', () => {
    expect(checkUploadFile(fakeFile('foto.png', 10))).toMatch(/Formato/)
    expect(checkUploadFile(fakeFile('vazio.txt', 0))).toMatch(/vazio/)
    expect(checkUploadFile(fakeFile('grande.pdf', 10 * 1024 * 1024 + 1))).toMatch(/10 MB/)
  })
})

describe('apiErrorMessage', () => {
  const config = { headers: new AxiosHeaders() }

  it('usa a mensagem que o servidor mandou', () => {
    const err = new AxiosError('Request failed with status code 400', '400', config, null, {
      status: 400,
      statusText: 'Bad Request',
      headers: {},
      config,
      data: { success: false, error: 'O arquivo tem pouco texto para resumir.' },
    })
    expect(apiErrorMessage(err, 'padrão')).toBe('O arquivo tem pouco texto para resumir.')
  })
  it('explica quando não houve resposta do servidor', () => {
    const err = new AxiosError('Network Error', 'ERR_NETWORK', config)
    expect(apiErrorMessage(err, 'padrão')).toMatch(/Sem conexão/)
  })
  it('cai no texto padrão para outros erros', () => {
    expect(apiErrorMessage(new Error('x'), 'padrão')).toBe('padrão')
  })
})

describe('formatFileSize', () => {
  it('usa KB abaixo de 1 MB e MB com vírgula acima', () => {
    expect(formatFileSize(40)).toBe('1 KB')
    expect(formatFileSize(820 * 1024)).toBe('820 KB')
    expect(formatFileSize(2.4 * 1024 * 1024)).toBe('2,4 MB')
  })
})
