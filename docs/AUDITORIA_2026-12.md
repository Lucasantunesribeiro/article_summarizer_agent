# Auditoria — Sumarizador.ai (dezembro de 2026)

Fase 1 da modernização, feita sem mudar código. Data: 15/12/2026. Branch de trabalho: `feat/modernizacao-2026-12`, criada a partir de `origin/main` (`fde138c`).

Demo auditada: https://article-summarizer-agent.onrender.com/ (Render, plano free).

Cada item abaixo foi **reproduzido** (em produção, nos testes ou lendo o código, com arquivo e linha). Quando algo não pôde ser provado, está marcado como "não verificado".

---

## 1. Resumo executivo

| Área | Estado | Prova |
|---|---|---|
| Resumo extrativo por URL | ✅ funciona | Wikipedia "Automatic summarization": 9 s, 9.218 → 143 palavras |
| Resumo generativo (Gemini) | ❌ cai calado no extrativo | Pedido `method=generative` voltou com `method_used=extractive`, sem aviso na UI |
| PDF/DOCX | ⚠️ só por URL | Não existe endpoint nem tela de upload |
| Tamanho do resumo | ✅ short/medium/long | — |
| Estilo e idioma (PT/EN) | ❌ não existem | Prompt pede "same language as the article" (`modules/prompt_safety.py:117`) |
| Download txt/md/json | ✅ funciona | 200, `Content-Disposition: attachment` nos três formatos |
| Cadastro, login, logout | ✅ funcionam | 201 / 200 / 200, `/me` 401 depois do logout |
| Renovação de sessão (refresh) | ⚠️ existe no backend, o frontend nunca chama | `refreshToken()` sem uso em `frontend/src/api/auth.ts` |
| Histórico e estatísticas | ⚠️ funcionam, mas são **globais** | Usuário novo vê as tarefas de todo mundo (`api.py:138-157`) |
| Admin: configurações e limpar cache | ✅ protegidos (viewer recebe 403) | `PUT /api/settings` 403, `POST /api/limpar-cache` 403 |
| Persistência | ❌ SQLite efêmero | Depois de um reinício, a tarefa criada minutos antes deu 404 |
| Estabilidade | ❌ o serviço caiu sob carga leve | 9 tarefas em ~1 min → 502/503 por ~2 min, dados zerados |
| Erros claros | ⚠️ parcial | URL inválida e IP privado são aceitos (200) e só falham depois, na tarefa |
| Tela branca | ⚠️ risco | `#root` vazio até o JS carregar; sem ErrorBoundary |
| Console limpo | ❌ | `401 /api/auth/me` em toda visita anônima |
| Lighthouse mobile | 78 / 95 / 96 / 82 | Meta: ≥90 nas quatro categorias |
| Testes backend | ✅ 245 passaram, 3 pulados | `pytest`, 79 s, Windows |
| Testes frontend | ❌ não existem | Sem Vitest nem Testing Library |

---

## 2. O que funciona (provado em produção)

Testes feitos com Playwright em 1366×850 e 360×780, no dia 15/12/2026, com o serviço já aquecido.

1. **Home** carrega em 0,6 s (HTML de 980 B), em tema escuro. Prints: `auditoria-2026-12/prints/01-home-desktop.png`, `04-home-mobile-360.png`.
2. **Resumo extrativo**: `POST /api/sumarizar` → 200 → polling em `/api/tarefa/<id>` → `done` em 9,0 s. O resultado mostra o resumo, os pontos-chave, o tempo de leitura e as palavras. Print: `03-resultado-extrativo.png`.
3. **Downloads** `.txt`, `.md` e `.json`: 200, com o MIME correto.
4. **Proteção SSRF**: `http://169.254.169.254/latest/meta-data` foi bloqueado, com a mensagem "Blocked: '169.254.169.254' resolves to … private range".
5. **Site que bloqueia robôs** (nytimes.com, 403): falha com mensagem em português, que também tenta o Wayback Machine.
6. **Rate limit**: a 6ª submissão em 60 s retorna `429 Rate limit exceeded`.
7. **Autenticação**: cadastro 201, login 200, `/api/auth/me` 200 (role `viewer`), logout 200, e depois `/me` 401.
8. **RBAC**: um viewer recebe 403 ao editar configurações e ao limpar o cache.
9. **Cabeçalhos**: CSP (`script-src 'self'`), `X-Frame-Options: DENY`, `nosniff`, Referrer-Policy.
10. **Mobile 360 px**: sem rolagem horizontal e sem alvo de toque menor que 24 px.

## 3. O que quebra ou engana

### 3.1 Generativo nunca roda na demo (crítico)
- `/health` informa `"gemini_model":"gemini-2.5-flash-preview-05-20"` e `"summarization_method":"extractive"`.
- Um pedido explícito `method=generative` terminou com `method_used=extractive` e `error=null`.
- A UI não avisa que o modelo trocou. O usuário pensa que leu um resumo de IA.
- **Causa raiz (verificada na documentação oficial de modelos do Gemini, dez/2026):** o default `gemini-2.5-flash-preview-05-20` (`config.py:162-164`) foi **desligado pelo Google em 18/11/2025**. Mesmo com `GEMINI_API_KEY` definida, a chamada falha e o resumo cai no extrativo sem aviso. Não dá para saber pelo `/health` se a chave existe no Render, porque o endpoint não informa isso.
- Não há segundo provedor de IA. O fallback vai direto para o extrativo (`modules/summarizer.py:89-107`).

### 3.2 Dados somem a cada reinício (crítico)
- Sem `DATABASE_URL`, o app usa `sqlite:///./dev.db` (`database.py:15`), no disco efêmero do Render.
- Reproduzido: depois da queda da seção 3.3, a tarefa `f10bf9e4-…` passou a devolver 404, e o usuário cadastrado também sumiu.

### 3.3 O serviço caiu com 9 tarefas (crítico)
- Sequência: 1 generativo, 1 nytimes e 6 example.com em ~1 minuto, mais as tarefas anteriores.
- Resultado: 502 por ~1 min, depois 503 por ~50 s, e então voltou.
- **Causa provável:** falta de memória (512 MB no free, com scikit-learn, NLTK, newspaper4k e OpenTelemetry carregados). Cada tarefa roda numa thread sem limite de concorrência.
- Não verificado nos logs do Render, que precisam de login no painel.

### 3.4 Tarefa presa para sempre
- Se o processo reinicia no meio de uma tarefa, a thread morre e o status fica `pending`/`running` para sempre.
- Não existe reaper nem requeue: o grep por `stale|recover|reap|requeue` não acha nada.
- O polling do frontend (`usePolling.ts`) não tem limite de tentativas: fica pedindo a cada 2 s indefinidamente.

### 3.5 Validação de entrada
- `{"url":"isso-nao-e-url"}` → 200 e tarefa criada. Só falha depois, com "Cannot resolve hostname". Deveria ser um 400 imediato.
- `{"url":"https://example.com","method":null}` → **500 Internal server error**. Causa: `data.get(...).lower()` com `None` (`presentation/blueprints/api.py:61-71`).
- `POST /api/admin/rotate-secret` com `grace_period` inválido → 500 (`int()` sem try, `api.py:192`).

### 3.6 Privacidade do histórico
- `/api/historico` e `/api/estatisticas` devolvem as tarefas de todos os usuários.
- `/api/tarefa/<id>` e `/api/download/<id>/<fmt>` são anônimos: basta o UUID.
- As tarefas não guardam o dono (`task_handlers.py:221-235`).

### 3.7 Frontend
- Sem ErrorBoundary: qualquer exceção de render vira tela branca.
- `index.html` com `#root` vazio: durante o cold start (~50 s) o usuário vê uma página em branco.
- `401 /api/auth/me` aparece no console em toda visita anônima.
- Sem interceptor de 401 e sem refresh automático: quando o access token expira (24 h), o usuário é jogado para fora.
- Sem timeout no axios.
- Sem i18n (só PT) e sem tema claro (fixo em `class="dark"`).
- Sem upload de arquivo, sem escolha de estilo ou idioma.
- Histórico sem busca nem filtros (só paginação).
- `HomePage.tsx` tem 752 linhas.
- Componentes mortos: `SubmitForm.tsx`, `TaskCard.tsx`.
- Bundle único de ~304 KB, sem code splitting. O Lighthouse aponta 149 KiB de JS não usado.
- Sem `aria-live` para anunciar o progresso.
- "Logs de Auditoria" em `SettingsPage.tsx:214` aponta para a própria página.
- O select "Extrativo (TF-IDF)" aparece cortado em 360 px.
- `npm run lint` falha: `HomePage.tsx:407 '_filesCreated' is defined but never used`.

### 3.8 SEO e arquivos públicos
- `/robots.txt` e `/manifest.webmanifest` devolvem o HTML da SPA. O Lighthouse conta 24 erros no robots.txt.
- Sem `meta description`, Open Graph nem manifest.
- `/api/health` dá 404 (só `/health` existe). Não é bug, mas é inconsistente.
- `/apidocs/` responde 200, mas a CSP `script-src 'self'` bloqueia os scripts inline do Swagger: a página fica em branco.

---

## 4. Lighthouse (produção, 15/12/2026, serviço aquecido)

| Perfil | Desempenho | Acessibilidade | Boas práticas | SEO | LCP | FCP | TBT | CLS |
|---|---|---|---|---|---|---|---|---|
| Mobile | **78** | **95** | **96** | **82** | 4,0 s | 4,0 s | 0 ms | 0 |
| Desktop | 78 | 95 | 96 | 82 | 2,1 s | 2,1 s | 0 ms | 0 |

Principais falhas:
- **Recursos que bloqueiam a renderização** (−1,3 s): o CSS do app, o Google Fonts Inter com 6 pesos e o Material Symbols inteiro (fonte variável).
- **JS não usado:** 149 KiB, por causa do bundle único.
- **Contraste:** texto `#64748b` sobre `#131022`, razão 3,92 (o mínimo é 4,5). É o aviso "Suporta Medium, Substack…" abaixo do formulário.
- **Erro no console:** o 401 de `/api/auth/me`.
- **SEO:** sem `meta description`, e o `robots.txt` é na verdade HTML.

A acessibilidade do Lighthouse roda o motor axe-core. As regras que falharam foram só `color-contrast`. A CSP da demo bloqueia injetar o axe pela página, por isso usei o do Lighthouse.

---

## 5. Testes e build local

| Verificação | Resultado |
|---|---|
| `pytest` (Windows, venv) | **245 passaram, 3 pulados**, 79,5 s |
| `npm run lint` | ❌ 1 erro (`HomePage.tsx:407`) |
| `tsc --noEmit` | ✅ sem erros |
| `npm run build` | ✅ 305 kB de JS (92 kB gzip), chunk único |
| Sem Docker (venv) | ✅ resumo em 3,0 s (seção 5.2) |
| `docker compose up` | ❌ api, worker e beat em loop de restart: falta o driver `psycopg` (seção 5.3) |

Observação: os 245 incluem o trabalho não commitado de inicialização lazy (seção 8). O pacote `pytest-timeout` não está instalado, então `--timeout` não funciona.

### 5.1 Typecheck e build do frontend
- `tsc --noEmit`: sem erros.
- `npm run build` (Vite): ok em 64 s.
  - JS: `index-*.js` com 305,35 kB (92,10 kB gzip), num chunk único.
  - CSS: 32,23 kB (6,28 kB gzip).
  - O build vai para `static/dist/`, que não é versionado. Quem gera é o `render-build.sh`.
- Aviso: o `browserslist` (caniuse-lite) está desatualizado.

### 5.2 Sem Docker (venv, SQLite)
- O Flask subiu na porta 5055 com `DATABASE_URL` de SQLite temporário. As migrations rodaram no startup.
- Levou cerca de 2,5 min para abrir a porta, com a máquina dividida com o build do Docker. Sem concorrência, o startup lazy fica na casa dos segundos (`tests/test_startup_runtime.py`).
- `/health` → 200 (`db: true`, `redis: null`); `/` → 200 com o SPA buildado.
- Resumo extrativo da mesma página da Wikipedia: `done` em **3,0 s** (9.218 → 143 palavras, 5 frases). O resultado é idêntico ao de produção.

### 5.3 Docker compose
- Rodado com `docker compose -p sumarizador-audit up -d --build api worker beat postgres redis rabbitmq`, com segredos locais só para a auditoria.
- Postgres, Redis, RabbitMQ e Jaeger sobem. **api, worker e beat entram em loop de restart**: `ModuleNotFoundError: No module named 'psycopg'`.
- **Causa:** o `requirements.txt` pede `sqlalchemy>=2.0`, e a imagem limpa instala o **SQLAlchemy 2.1.10**, que usa o `psycopg` 3 como driver padrão de `postgresql://`. O pacote instalado é o `psycopg2-binary`. O venv local tem o SQLAlchemy 2.0.48, então o erro só aparece no Docker. Este mesmo problema quebraria a migração para o Neon.
- Aviso adicional no log: a instrumentação OTel do SQLAlchemy falha porque o módulo asyncio do SQLAlchemy 2.1 exige `greenlet`, que deixou de ser dependência obrigatória. O app sobe, mas sem traces de banco.
- **Depois da correção** (Fase 2: `psycopg[binary]` e URL normalizada para `postgresql+psycopg://`), o compose sobe inteiro. As migrations Alembic rodam no Postgres. `/health` → 200 (`db`, `redis` ok). O resumo extrativo pela fila Celery termina em **1,2 s**. O generativo sem chave cai no extrativo com o motivo `"nenhum provedor de IA configurado; resumo extrativo usado"`.

---

## 6. Dívida técnica

| Item | Onde | Ação proposta |
|---|---|---|
| `selenium_scraper.py` sem nenhum import | `modules/selenium_scraper.py` | Remover |
| Pydantic citado, zero uso | — | Retirar da documentação, ou usar na validação de entrada (resolve a seção 3.5) |
| Outbox sem consumidor | `tasks/outbox_relay.py` publica num exchange sem fila | Remover o relay e o outbox, ou criar um consumidor real |
| Celery Beat é o único relay | `celery_app.py:52` | Sem worker no Render, o outbox nunca é drenado |
| Dependências sem uso | `tqdm`, `flower` (em `requirements.txt`); `colorama` só no CLI | Remover ou mover para extras |
| Arquivos soltos | `start_app.py`, `setup.py`, `example_usage.py` | Avaliar e remover |
| `runtime.txt` diz `python-3.10`, `render.yaml` diz 3.13.0 | raiz | Unificar |
| Dockerfile não baixa `punkt_tab` | `Dockerfile` | Alinhar com `render-build.sh` |
| `/health` chama `init_db()` a cada probe | `api.py:284` | Com o Neon, isso acorda o banco sem necessidade |
| Pool de 15 conexões | `database.py:20-22` | Grande demais para o Neon free; usar 3 + 2 |
| Senha com `%` quebra o Alembic | `alembic/env.py:30` (`set_main_option`) | Escapar `%` → `%%` |
| Nome "Agent" | repo, textos | Ou vira agente de verdade (fase 3), ou ajusta os textos |
| ESLint 8 legacy, sem scripts `test`/`typecheck` | `frontend/package.json` | Atualizar |

## 7. Riscos de segurança

Varredura de segredos: **nenhuma credencial real** no repositório nem no histórico. Procurei `AKIA`, `AIza`, `gsk_`, `sk-or-v1` e chave privada. Os dois acertos em `tests/test_runtime_services.py` são valores de teste.

| Severidade | Risco | Onde | Correção |
|---|---|---|---|
| Alta | axios e form-data vulneráveis (injeção de header e CRLF); `npm audit`: 3 altas e 3 moderadas | `frontend/package.json` | `npm audit fix` |
| Alta | Dependências Python com CVE: pypdf e nltk (processam entrada externa), pyjwt, werkzeug | `requirements.txt` | Subir os pisos (seção 7.1) |
| Média | Histórico e estatísticas globais; tarefa e download só pelo UUID | `api.py`, `task_handlers.py` | Guardar o dono e filtrar por usuário |
| Média | DNS rebinding (TOCTOU entre a validação e a conexão) | `modules/web_scraper.py:95`, `:363` | Conectar no IP já validado |
| Média | Zip bomb em DOCX (sem limite descompactado) | `modules/web_scraper.py:545` | Somar `ZipInfo.file_size` antes de abrir |
| Média | Access token de 24 h e refresh de 30 dias, sem revogação | `config.py:252`, `app_factory.py:51` | Access de 15–60 min e blocklist por `jti` |
| Média | 500 com entrada `null` | `api.py:61-71`, `:192` | Validar o schema na entrada |
| Média | Sem HSTS | `app_factory.py:~135` | Adicionar o header |
| Baixa | `/metrics` público quando `METRICS_TOKEN` está vazio (confirmado: 200 na demo) | `api.py:252` | Exigir o token em produção e usar `hmac.compare_digest` |
| Baixa | `/apidocs/` exposto em produção | `app_factory.py:64-67` | Desligar em produção |
| Baixa | Uma única chave para sessão e JWT | `app_factory.py:48` | `JWT_SECRET_KEY` separada |
| Baixa | `ensure_admin` redefine a senha do admin a cada boot | `auth.py:33` | Só criar se não existir |
| Baixa | CSP com `style-src 'unsafe-inline'` | `app_factory.py:~139` | Usar o nonce que já existe |

### 7.1 `pip-audit` (venv local, 15/12/2026)

A primeira tentativa, com `-r requirements.txt`, falhou: `IncompleteRead` de rede e `PermissionError` no cache. A segunda auditou o venv instalado (`-l`) com cache próprio e concluiu: **27 pacotes com CVE conhecida**.

Os requirements pedem estes cinco pacotes diretamente:

| Pacote | Instalado | Vulnerabilidades | Versão que corrige tudo |
|---|---|---|---|
| nltk | 3.9.1 | 64 | 3.9.4 |
| pypdf | 6.9.1 | 51 | 6.9.2 (parser de PDF, entrada não confiável) |
| flask | 3.1.1 | 1 | 3.1.3 |
| requests | 2.32.4 | 1 | 2.33.0 |
| (via flask-jwt-extended) pyjwt | 2.11.0 | 17 | 2.15.0 |

Transitivos relevantes:
- werkzeug 3.1.3 → 3.1.9
- urllib3 2.4.0 → 2.8.0
- cryptography 46.0.5 → 50.0.0
- lxml 6.0.0 → 6.1.0
- lxml-html-clean 0.4.2 → 0.4.7
- pillow 11.2.1 → 13.0.0
- soupsieve, idna, certifi, mako, python-dotenv, anyio, setuptools, pip

`torch` 2.7.1 e `transformers` 4.53.0 aparecem no venv, mas **nenhum requirement os pede** (`pip show torch` → `Required-by:` vazio). São resto de instalação manual e não vão para a imagem. Recriar o venv elimina esse ruído.

Ação para a fase 4:
- Subir os pisos em `requirements.txt` (`nltk>=3.9.4`, `pypdf>=6.9.2`, `flask>=3.1.3`, `requests>=2.33`, `flask-jwt-extended` com `pyjwt>=2.15`).
- Recriar o venv.
- Rodar `pip-audit -r requirements.txt` no CI.

Controles que estão bons:
- SSRF com revalidação a cada redirect e IPv6 embutido.
- CSRF double-submit.
- Rate limit que só confia no `X-Forwarded-For` atrás do número configurado de proxies.
- CORS sem curinga.
- Prompt com delimitador por nonce.
- `SECRET_KEY` obrigatória em produção.

## 8. Trabalho em andamento encontrado

Estava fora do git: alterações de uma sessão anterior, não commitadas. Foram preservadas em stash e reaplicadas na branch nova.
- `LazyPipelineRunner` (`infrastructure/pipeline.py`): só carrega o NLP no primeiro resumo, o que encurta o boot.
- `AsyncTaskDispatcher`: sem broker configurado, vai direto para a thread, sem tentar conectar.
- `render-build.sh`: baixa os dados do NLTK no build para `.nltk_data`.
- `render-start.sh`: exporta `NLTK_DATA`.
- `tests/test_startup_runtime.py`: 4 testes novos, passando.

Decisão: commitar isso como primeiro passo da fase 2, porque ataca o cold start e o consumo de memória (seção 3.3).

---

## 9. Plano priorizado

**P0: a demo precisa funcionar de verdade (fase 2)**
1. Postgres no Neon via `DATABASE_URL`, com migrations no build e pool pequeno. *Depende do Lucas criar a conta e colar a URL no painel do Render.*
2. Cadeia de IA:
   - Gemini estável (`gemini-2.5-flash`) → Groq (free) → extrativo.
   - Mostrar na UI qual modelo gerou o resumo.
   - Testes com o `FakeLLMClient`.
   - *Depende do Lucas gerar as chaves no AI Studio e no Groq.*
3. Estabilidade:
   - Limite de concorrência das threads (semáforo e fila).
   - Reaper de tarefas órfãs no boot.
   - Limite de tentativas no polling.
   - Inicialização lazy (seção 8).
4. Validar a entrada no endpoint (400 síncrono para URL inválida e campos `null`).
5. Cold start:
   - Tela leve "acordando o servidor…" no `index.html`, antes do JS.
   - Cron de keep-alive no GitHub Actions em horário comercial (BR), dentro das 750 h/mês.
6. Histórico por usuário, e visitante com dados de exemplo ("Entrar como visitante").
7. Remover código morto e dependências sem uso.

**P1: produto e design (fase 3)**
- Tema claro e escuro, PT/EN, landing com artigos de exemplo e upload de PDF/DOCX.
- Estilo e idioma do resumo, frases destacadas e tempo economizado.
- Busca e filtros no histórico.
- "Pergunte ao artigo", tradução e comparação extrativo × generativo.
- Fontes self-hosted e subset de ícones, code splitting, `meta description`, `robots.txt` real e contraste corrigido. Meta: Lighthouse ≥90.

**P2: qualidade (fase 4)**
- Vitest com Testing Library e Playwright E2E, incluindo um smoke em produção.
- CI com eslint, typecheck e build.
- `npm audit fix` e `pip-audit`.
- HSTS, token de métricas, apidocs desligado em produção, tokens mais curtos e mitigação de zip bomb e DNS rebinding.

**P3: entrega (fase 5)**
- README PT/EN com números reais, ADRs e `RELATORIO_2026-12.md`.
