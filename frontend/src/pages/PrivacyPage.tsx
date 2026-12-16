import { useEffect, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'

const REPO_ISSUES = 'https://github.com/Lucasantunesribeiro/article_summarizer_agent/issues'

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-titulo`} className="scroll-mt-24">
      <h2 id={`${id}-titulo`} className="text-xl font-black text-slate-900 dark:text-white mb-4">
        {title}
      </h2>
      <div className="space-y-4 text-sm leading-relaxed text-slate-700 dark:text-slate-300">{children}</div>
    </section>
  )
}

function Topic({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <h3 className="font-bold text-slate-900 dark:text-white mb-1">{title}</h3>
      {children}
    </div>
  )
}

/**
 * Termos de uso e política de privacidade. Cada frase aqui descreve o que o
 * código faz hoje: ao mudar o que é gravado, enviado ou registrado, mude
 * este texto junto.
 */
export default function PrivacyPage() {
  const { hash } = useLocation()

  // O React Router não rola até a âncora sozinho (links /privacidade#termos).
  useEffect(() => {
    if (!hash) return
    document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView()
  }, [hash])

  return (
    <div className="max-w-[760px] mx-auto px-6 py-10 space-y-12">
      <header>
        <h1 className="text-3xl font-black text-slate-900 dark:text-white mb-2">Termos de uso e privacidade</h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          O Sumarizador.ai é um projeto de portfólio, de código aberto, rodando em planos gratuitos. Esta
          página diz o que o sistema faz com o que você envia. Atualizada em dezembro de 2026.
        </p>
      </header>

      <Section id="termos" title="Termos de uso">
        <Topic title="É uma demonstração">
          <p>
            Não há garantia de que o serviço esteja no ar. O servidor gratuito dorme depois de um tempo sem
            uso, e o primeiro acesso pode levar cerca de um minuto. Os dados podem ser apagados a qualquer
            momento, por exemplo ao trocar ou limpar o banco de dados.
          </p>
        </Topic>
        <Topic title="Confira o resumo">
          <p>
            Resumos feitos por IA podem trazer erros, omissões ou frases que o texto original não diz.
            Antes de usar um resumo para decidir algo, leia a fonte.
          </p>
        </Topic>
        <Topic title="Envie só o que você pode enviar">
          <p>
            Resuma textos que você tem direito de ler e de processar. Não envie documentos sigilosos nem
            dados pessoais de outras pessoas.
          </p>
        </Topic>
        <Topic title="Limites">
          <p>
            Há um número máximo de pedidos por endereço a cada poucos minutos, e cada arquivo pode ter até 10 MB.
            Tentar burlar esses limites, sobrecarregar o serviço ou usá-lo para atacar outros sites leva
            ao bloqueio.
          </p>
        </Topic>
      </Section>

      <Section id="privacidade" title="Privacidade">
        <Topic title="O que fica guardado">
          <ul className="list-disc pl-5 space-y-1">
            <li>
              <strong>Conta:</strong> nome de usuário, perfil de acesso, data de criação e do último login.
              A senha é guardada só como hash, nunca o texto dela. Não pedimos e-mail.
            </li>
            <li>
              <strong>Resumos:</strong> o link (ou o nome do arquivo), o resumo, o título, o idioma, o
              modelo usado e números como palavras, frases e tempo de processamento.
            </li>
            <li>
              <strong>Registro de auditoria:</strong> entradas na conta (nome de usuário e perfil), resumos
              concluídos ou com erro (link ou nome do arquivo e a mensagem de erro) e ações de
              administração.
            </li>
          </ul>
        </Topic>
        <Topic title="O que não fica guardado">
          <ul className="list-disc pl-5 space-y-1">
            <li>
              O texto completo do artigo ou do arquivo enviado. Ele é lido durante o processamento e
              descartado; ficam só o resumo e os números acima. O arquivo em si não é gravado.
            </li>
            <li>
              Seu endereço IP no banco de dados. Ele é usado só para contar pedidos contra abuso e some
              sozinho em até 10 minutos. O log de acesso do servidor registra hora, rota, resposta e
              duração, sem IP e sem navegador.
            </li>
          </ul>
        </Topic>
        <Topic title="Entrar como visitante">
          <p>
            Nenhuma conta é criada. Seus resumos ficam ligados a um identificador aleatório, sem nome, e a
            sessão vale por 24 horas.
          </p>
        </Topic>
        <Topic title="Cookies">
          <p>
            Só os da sessão: um de acesso (24 horas), um de renovação (30 dias, só para quem tem conta) e
            um de proteção contra envio forjado (CSRF). Não há análise de tráfego, anúncios nem
            rastreamento.
          </p>
        </Topic>
        <Topic title="Para onde o texto vai">
          <ul className="list-disc pl-5 space-y-1">
            <li>
              <strong>Resumo extrativo:</strong> roda inteiro no nosso servidor. O texto não sai dele.
            </li>
            <li>
              <strong>Resumo generativo (IA):</strong> o texto é enviado ao Google Gemini. Se ele estiver
              fora do ar ou sem cota, vai para o Groq ou o OpenRouter. Nos planos gratuitos, esses
              serviços podem usar o que recebem para melhorar os modelos deles. Para um texto que não
              deve sair daqui, use o modo extrativo.
            </li>
            <li>
              <strong>Fontes e ícones da página:</strong> ficam no nosso servidor. Abrir o site não
              conecta seu navegador a nenhum outro serviço.
            </li>
          </ul>
        </Topic>
        <Topic title="Apagar seus dados">
          <p>
            Ainda não há botão para isso. Peça abrindo uma issue no{' '}
            <a
              href={REPO_ISSUES}
              target="_blank"
              rel="noopener noreferrer"
              className="text-primary font-medium underline underline-offset-2"
            >
              repositório do projeto
            </a>{' '}
            com o seu nome de usuário. Nunca coloque sua senha na issue.
          </p>
        </Topic>
      </Section>
    </div>
  )
}
