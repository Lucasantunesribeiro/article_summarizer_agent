// Baixa a fonte Material Symbols Outlined só com os ícones de src/components/icones.ts.
//
// Roda na máquina de quem desenvolve (npm run fontes:icones), nunca no build nem
// no navegador de quem usa o app: o .woff2 gerado vai para o repositório e é
// servido pelo próprio servidor. Fonte: Google Fonts, licença Apache-2.0.
//
// Eixos fixos (opsz 24, wght 400, FILL 0, GRAD 0): são os valores que o CSS usa,
// e fixá-los deixa o arquivo com poucos KB em vez de ~3 MB da fonte variável.
import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const raiz = new URL('..', import.meta.url)
const lista = fileURLToPath(new URL('src/components/icones.ts', raiz))
const destino = fileURLToPath(new URL('src/assets/fonts/material-symbols-outlined.woff2', raiz))
const manifesto = fileURLToPath(new URL('src/assets/fonts/material-symbols-outlined.json', raiz))

const EIXOS = 'opsz,wght,FILL,GRAD@24,400,0,0'
// O Google Fonts só devolve woff2 para navegadores modernos.
const USER_AGENT =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'

export function lerIcones(fonte) {
  const bloco = fonte.split('ICONES = [')[1]?.split('] as const')[0]
  if (!bloco) throw new Error('ICONES não encontrado em icones.ts')
  // O Google Fonts exige icon_names em ordem alfabética.
  return [...bloco.matchAll(/'([a-z0-9_]+)'/g)].map((m) => m[1]).sort()
}

async function main() {
  const icones = lerIcones(await readFile(lista, 'utf8'))
  const cssUrl =
    'https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:' +
    `${EIXOS}&icon_names=${icones.join(',')}&display=block`

  const css = await fetch(cssUrl, { headers: { 'User-Agent': USER_AGENT } })
  if (!css.ok) throw new Error(`Google Fonts respondeu ${css.status} para o CSS`)
  const woff2Url = (await css.text()).match(/url\((https:[^)]+)\)\s*format\('woff2'\)/)?.[1]
  if (!woff2Url) throw new Error('URL do woff2 não encontrada no CSS do Google Fonts')

  const fonte = await fetch(woff2Url)
  if (!fonte.ok) throw new Error(`Google Fonts respondeu ${fonte.status} para o woff2`)
  const bytes = Buffer.from(await fonte.arrayBuffer())

  await writeFile(destino, bytes)
  await writeFile(
    manifesto,
    JSON.stringify(
      { origem: 'Google Fonts, Material Symbols Outlined (Apache-2.0)', eixos: EIXOS, icones },
      null,
      2,
    ) + '\n',
  )
  console.log(`${icones.length} ícones, ${(bytes.length / 1024).toFixed(1)} KB -> ${destino}`)
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  main().catch((erro) => {
    console.error(erro.message)
    process.exit(1)
  })
}
