import { describe, expect, it } from 'vitest'
import { ICONES } from './icones'
import manifesto from '../assets/fonts/material-symbols-outlined.json'

describe('fonte de ícones', () => {
  it('foi baixada com exatamente os ícones da lista', () => {
    // Falhou? Rode `npm run fontes:icones` e faça commit da fonte e do .json.
    expect([...ICONES].sort()).toEqual(manifesto.icones)
  })

  it('não tem nomes repetidos', () => {
    expect(new Set(ICONES).size).toBe(ICONES.length)
  })
})
