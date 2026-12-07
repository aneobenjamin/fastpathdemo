# FastPath Music

Demo interativa do **FastPath** (Neo4j Graph Data Science, Aura Graph Analytics). A plateia escaneia um QR code, toca uma melodia num piano colorido no celular, e cada tecla vira um evento no grafo:

```
(:Performance)-[:FIRST_EVENT]->(:NoteEvent {t, noteCode})-[:NEXT_EVENT]->(:NoteEvent)-[:NEXT_EVENT]->...
```

O FastPath transforma cada sequência de eventos no tempo em um embedding. Com ele a demo encontra quem tocou parecido (cosseno + euclidiana), agrupa a plateia em tribos e desenha uma galáxia de melodias. Uma camada de IA generativa narra os resultados: perfis, nomes de tribos, explicação de pares, composição de um "hino" por tribo e perguntas em linguagem natural respondidas com Cypher.

- **O FastPath é IA?** Sim: é aprendizado de máquina não supervisionado (graph embeddings). A IA generativa vem por cima e só narra fatos calculados, nunca inventa similaridade.
- **Aplicações reais e datasets públicos:** [docs/aplicacoes.md](docs/aplicacoes.md)

## Arquitetura

| Peça | Onde roda | O que faz |
|---|---|---|
| `web/` (React + Vite) | GitHub Pages | Celular: grava as notas direto no AuraDB via WebSocket seguro. Palco (`#/palco`): os 7 atos da apresentação |
| `server/` (FastAPI) | Notebook do apresentador | Sessão Aura Graph Analytics, FastPath, KNN, tribos, layout e LLM |
| AuraDB | Neo4j Aura | Fonte única: melodias, embeddings, tribos, `SIMILAR_TO` |

O FastPath roda numa sessão do **Aura Graph Analytics** (`gds.fast_path.mutate`, preview). Sem chaves de API, use `FASTPATH_BACKEND=local` para ensaiar com uma reimplementação local em NumPy; o palco mostra o selo "Simulação NumPy, não é o FastPath da Neo4j". Se a sessão AGA falhar, o servidor mostra o erro real e **nunca** troca para o NumPy em silêncio.

## Como rodar no dia a dia

Com o [Setup](#setup) feito uma vez, a apresentação se resume a:

1. **Suba o backend** no notebook:

   ```bash
   cd server && .venv/bin/uvicorn app.main:create_app --factory --port 8000 --reload
   ```

2. **Crie um Event** em `#/novo` (guarde o Presenter code) e **abra o palco** do Event em `#/palco/<EVENT CODE>`, que pede o Presenter code se este navegador não o conhece. Antes, o palco abria sem código; hoje cada Event tem o seu. Endereço antigo para referência: [aesbenjamin.github.io/fastpathdemo/?api=http://localhost:8000#/palco](https://aesbenjamin.github.io/fastpathdemo/?api=http://localhost:8000#/palco). Para rodar o site localmente, use `cd web && npm run dev` e abra `http://127.0.0.1:5173/#/palco`.
3. **Prepare na engrenagem** (canto do palco):
   - *Aquecer sessão AGA*: cria a sessão AGA **deste Event**, cerca de 1 a 2 minutos. Se a anterior expirou, o servidor percebe e cria outra.
   - *Criar ecos robôs (36)*, se a galáxia estiver vazia. Faz o mesmo que o `scripts/seed.py`.
   - *Limpar pessoas (mantém ecos)*, para começar do zero sem as melodias de uma demo anterior.
4. **Escolha o idioma** com o botão PT/EN no topo ou a tecla `l`. O QR code leva o idioma junto.
5. **Apresente** seguindo o [roteiro](#roteiro-da-apresentação-15-min). No ato 2, *Rodar FastPath* leva cerca de 1,5 minuto com ~80 melodias.
6. **Encerrar e reabrir:** *Encerrar o Event* na engrenagem recusa novas melodias e encerra a sessão AGA do Event; os Participants ainda veem o próprio resultado e tudo fica guardado. Para voltar, abra `#/palco/<EVENT CODE>` com os dois códigos (este navegador preenche o Presenter code) e use *Reabrir*: dá para acrescentar gente e rodar o FastPath de novo. Um Event sem nenhum uso por 90 dias (`EVENT_RETENTION_DAYS`) é apagado quando alguém cria outro Event. Enviar melodia, rodar, abrir o Stage e reabrir contam como uso.
7. **Depois do evento:** *Encerrar sessão AGA* na engrenagem, porque a sessão é cobrada enquanto existir. Se esquecer, a Aura apaga a sessão sozinha depois de 30 minutos sem uso (`GDS_SESSION_TTL_MIN`, padrão 30).

O selo "Simulação NumPy, não é o FastPath da Neo4j" no palco indica que a rodada usa a reimplementação em NumPy (`FASTPATH_BACKEND=local`). Com `FASTPATH_BACKEND=aga` cada Event usa a sua própria sessão AGA. Se ela falhar, a rodada mostra o motivo real no palco, em vez de cair no NumPy.

Os limites que protegem a conta (Events por dia, melodias por Event, sessões AGA, tempo ocioso e total, chamadas de IA) ficam todos em [docs/limits.md](docs/limits.md), com o pior caso estimado.

## Setup

### 1. Aura

1. AuraDB já provisionado (instância `FastPath`). As credenciais ficam em `credentials.txt`, que está no `.gitignore`.
2. **Aura Graph Analytics:** no Aura Console, habilite Graph Analytics no projeto e crie uma API key em *Account > API keys*. Anote client id, client secret e project id.
3. O FastPath é feature em preview: confirme que está liberado para a sua organização/projeto.

### 2. Servidor

```bash
cd server
uv venv --python 3.12 && uv pip install -e .    # ou: python3.12 -m venv .venv && .venv/bin/pip install -e .
cp .env.example .env                              # preencha Aura, AGA e (opcional) OpenAI
.venv/bin/uvicorn app.main:create_app --factory --port 8000 --reload
```

**Antes de um Event, rode o `doctor`.** Ele diz em português claro se a demo está pronta e, para cada problema, o que fazer. Confere o pacote de certificados, as credenciais da API da Aura, a conexão com o banco (usuário e database), o TTL e o teto de sessões AGA, e faz **uma chamada mínima de FastPath de verdade** (só ela revela `FeatureNotEnabledError`) numa sessão AGA real, que ele encerra logo depois. Se a camada de IA estiver ligada, testa o provedor com timeout curto. Se o certificado do sistema não confiar na Aura (comum no Python do macOS), ele avisa e diz o `SSL_CERT_FILE` a usar. Nunca imprime senha, segredo, chave nem o endereço da instância, e sai com código diferente de zero se algo falhar. É manual (o CI não o roda) e a sonda custa um pouco: a Aura cobra no mínimo 10 minutos de sessão.

```bash
server/.venv/bin/python scripts/doctor.py                    # tudo, com a sonda de FastPath
server/.venv/bin/python scripts/doctor.py --skip-fastpath    # sem abrir sessão AGA (de graça)
# com o arquivo de credenciais da Aura, sem copiá-lo para lugar nenhum:
server/.venv/bin/python scripts/with_credentials.py credentials/ARQUIVO.txt scripts/doctor.py
```

Para usar o AGA, troque `FASTPATH_BACKEND=aga` e preencha `AURA_CLIENT_ID`, `AURA_CLIENT_SECRET` e `AURA_PROJECT_ID`. O project id é obrigatório quando a conta tem vários projetos. Para conferir tudo antes do evento (sessão, projeção, FastPath e KNN), rode (gasta dinheiro: a sessão é cobrada por minuto, com mínimo de 10; o script encerra o que criou):

```bash
server/.venv/bin/python scripts/check_aga.py CODIGO_DO_EVENT [OUTRO_CODIGO]
```

Com dois códigos, os dois Events rodam ao mesmo tempo, cada um na sua sessão.

Tempos medidos: abrir a sessão leva cerca de 55 a 80 s. Uma rodada do pipeline leva cerca de 40 s com 38 melodias e cerca de 90 s com 78 (as duas chamadas do FastPath rodam em paralelo). Sem `OPENAI_API_KEY` a demo funciona com textos de reserva baseados em regras.

A camada de IA (perguntar ao grafo, explicar um par, compor para uma tribo) é do Event e só o Presenter a usa (`POST /api/events/{code}/ask`, `/explain`, `/compose`, com o Presenter code no cabeçalho). Cada pergunta roda uma das 12 consultas fixas do catálogo (`server/app/ask.py`), todas filtradas pelo Event; o modelo só escolhe a consulta e redige a resposta, e nunca recebe dados de outro Event nem credenciais. O provedor de modelo é um ponto único de troca (`server/app/ai.py`), escolhido por `AI_PROVIDER`: `openai` (compatível com a OpenAI, usa `OPENAI_API_KEY`), `gemini` (Gemini no Vertex AI, entra com a conta de serviço de onde o servidor roda, sem chave: precisa de `GOOGLE_CLOUD_PROJECT`, e `GEMINI_LOCATION`/`GEMINI_MODEL` se quiser trocar o padrão; se `GOOGLE_API_KEY` ou `GEMINI_API_KEY` existirem no ambiente, o Gemini se desliga de propósito) ou `none`. Há também um adaptador falso para os testes. No notebook, o Gemini usa `gcloud auth application-default login`. Sem modelo, com a chamada passando de `AI_TIMEOUT_SECONDS` ou com o Event acima de `MAX_LLM_CALLS_PER_EVENT`, a resposta usa os textos de reserva (e o palco avisa quando é o limite).

Cada Event tem uma sessão AGA chamada `<GDS_SESSION_NAME>-<codigo do Event>` (padrão `fastpath-music-…`) e a Aura a apaga depois de `GDS_SESSION_TTL_MIN` minutos sem uso (padrão 30). No máximo `MAX_AGA_SESSIONS` (padrão 3) existem ao mesmo tempo, somando todos os Events; passando disso a rodada diz que o limite foi atingido. O servidor confere com a API da Aura se a sessão ainda existe: ao aquecer, a cada 30 s no status do palco e quando uma rodada falha. Se ela sumiu ou falhou, o servidor apaga, espera a Aura terminar de apagar, cria outra e repete a rodada uma vez.

Popular os "ecos" de **um Event** (36 bots em 6 arquétipos, para a galáxia não começar vazia). O botão *Criar ecos robôs* na engrenagem do palco faz o mesmo, pedindo o Presenter code:

```bash
server/.venv/bin/python scripts/seed.py CODIGO_DO_EVENT --per-archetype 6
```

#### Testes do servidor

Os testes chamam a API por HTTP contra um Neo4j local descartável. Eles nunca leem o seu `.env`, nunca falam com o Aura e **apagam todo o banco** em que rodam (por isso só aceitam `localhost`).

```bash
docker run -d --rm --name fp-test-neo4j -p 127.0.0.1:7687:7687 -e NEO4J_AUTH=neo4j/testpassword neo4j:5.26-community
cd server && uv sync --group dev
uv run ruff check .
uv run pytest                  # sem o banco no ar, os testes que precisam dele são pulados
REQUIRE_NEO4J=1 uv run pytest  # com esta variável, banco fora do ar falha em vez de pular (é o que o CI usa)
```

Para usar outra porta ou outra senha, defina `NEO4J_TEST_URI`, `NEO4J_TEST_USER` e `NEO4J_TEST_PASSWORD`. O CI (`.github/workflows/ci.yml`) roda `ruff`, `pytest`, o build da web com checagem de tipos e o `gitleaks`, sem nenhum segredo.

### 3. Site

```bash
cd web
cp .env.example .env.local     # só o endereço da API; o site não guarda credencial nenhuma
npm install && npm run dev     # http://127.0.0.1:5173  |  palco: http://127.0.0.1:5173/#/palco
```

### 4. GitHub Pages

1. Crie o repositório e faça push na `main`.
2. Em *Settings > Pages*, escolha **GitHub Actions** como fonte.
3. Em *Settings > Secrets and variables > Actions > Variables*, defina `VITE_API_URL` com o endereço da API.
4. O workflow `.github/workflows/deploy.yml` (manual) publica `web/dist`. O site não leva senha: quem fala com o banco é só a API.

O palco pode rodar direto do Pages, falando com a API local: `https://<usuario>.github.io/<repo>/?api=http://localhost:8000#/palco` (neste repositório, `https://aesbenjamin.github.io/fastpathdemo/?api=http://localhost:8000#/palco`). O Chrome permite chamar `localhost` a partir de uma página https. Se preferir rodar o palco em `localhost`, defina `VITE_PUBLIC_URL` com a URL do Pages para o QR code apontar para o lugar certo.

> O navegador só fala com a API. Nenhuma credencial do banco entra no JavaScript público, e o CI falha se o driver do banco ou variáveis de credencial voltarem ao site.

## Roteiro da apresentação (~15 min)

Atalhos do palco: `←` `→` ou `1`–`7` trocam de ato, `m` alterna o modo "notas + tempo" / "só notas", `l` alterna o idioma, `f` entra em tela cheia, e a engrenagem no canto abre os controles (aquecer sessão AGA, criar ecos robôs, limpar pessoas, encerrar sessão).

**Idioma (PT / EN):** o botão PT/EN no topo do palco e no celular troca toda a interface. O QR do Lobby leva o idioma atual do palco (`?lang=en`), então quem escaneia já abre no mesmo idioma, e cada pessoa ainda pode trocar no próprio celular. Os textos da IA (nomes e descrições das tribos, perfis, composições) são gerados nos dois idiomas a cada rodada do FastPath; a explicação do Duelo e as respostas do Pergunte são geradas no idioma escolhido. Resultados de rodadas anteriores a essa versão aparecem em português até o FastPath rodar de novo.

**Antes de começar:** abra o palco e clique em *Aquecer sessão AGA* na engrenagem. A sessão leva alguns minutos para subir na primeira vez e cerca de 1 a 2 minutos depois; se ela expirou, o servidor cria outra. Para uma plateia nova, use *Limpar pessoas (mantém ecos)*. **Depois do evento:** clique em *Encerrar sessão AGA*, porque a sessão é cobrada enquanto existir (sem isso, a Aura a apaga após 3 horas sem uso).

| Ato | Tempo | O que fazer | O que dizer |
|---|---|---|---|
| 1. Lobby | 3 min | QR code na tela; o contador sobe ao vivo | "Toquem o que quiserem por até 20 segundos. Cada tecla vira um nó no grafo." |
| 2. Algoritmo | 2 min | Clique em **Rodar FastPath** e acompanhe as etapas | Sequência, depois vetor, depois tribo. O FastPath olha *quais* eventos e *quando* aconteceram. Cosseno compara o padrão; euclidiana, a intensidade. |
| 3. Galáxia | 3 min | Clique nos pontos para tocar; aperte `m` | Pontos próximos tocaram parecido. Em "só notas", a tribo *Silêncio e Explosão* se desfaz: sem o tempo, ela some. Esse é o valor do FastPath. |
| 4. Duelo | 2 min | Escolha duas pessoas e toque **Juntos** | Mostre o score e o texto da IA explicando *por que* são parecidos, sempre a partir dos números. |
| 5. Compor | 2 min | Escolha uma tribo e clique em **Compor para…** | A IA compõe uma melodia no estilo da tribo; o FastPath a coloca na galáxia e confirma se ela caiu na tribo certa. |
| 6. Pergunte | 2 min | Use as sugestões ou digite | A IA escolhe uma consulta Cypher de um catálogo fixo, o Neo4j responde e a IA narra. Mostre o Cypher na tela. |
| 7. Aplicações | 1 min | | Troque a nota pelo seu evento: jornada do cliente, fraude, saúde, manutenção, processos, streaming. |

Os celulares recebem o resultado sozinhos (tribo, perfil e alma gêmea musical) assim que o FastPath termina.

## Parâmetros do FastPath

Ajustados com `scripts/tune.py` sobre os 6 arquétipos de bots e confirmados no AGA. Com o FastPath real, o modo "notas + tempo" chega a ARI 0.59 contra 0.46 do "só notas", e o vizinho mais próximo é do mesmo arquétipo em 81% dos casos, contra 72%.

| Parâmetro | Valor | Por quê |
|---|---|---|
| `embedding_dimension` | 64 | Suficiente para ~100 melodias |
| `num_time_anchors` | 20 | Uma âncora por segundo da gravação de 20 s |
| `lookback_horizon` / `obsTime` | 20001 ms | Melodias alinhadas pelo início |
| `smoothing_window` / `smoothing_rate` | 1 / 1÷espaçamento | Um evento "vaza" para a âncora vizinha |
| modo "só notas" | 1 âncora, 20001 ms, sem suavização | Com uma âncora só, o momento de cada nota não conta, como diz a documentação do GDS. O AGA não aceita `smoothing_rate` sem janela, por isso janela 0 e taxa 0.0 |
| `decay_rate` | 0 | Começo e fim da melodia pesam igual |

### Veredito do Duelo

O score de um par é `0.6·cosseno + 0.4·euclidiana` (0 a 1). O Duelo classifica o par por cortes calibrados na saída do KNN da rodada atual, por modo, e a IA é obrigada a concordar com o veredito e a adotar um tom condizente (sóbrio para "parecidas", enfatizando diferenças para "levemente"):

| Veredito | Corte |
|---|---|
| muito parecidas | ≥ mediana do score do *melhor* vizinho de cada melodia (~0.77 no modo notas + tempo) |
| parecidas | ≥ mediana do score entre todos os pares vizinhos do KNN (~0.68) |
| levemente parecidas | ≥ corte de "parecidas" − 0.15 |
| diferentes | abaixo disso |

Ou seja: só é "parecido" quem está no nível dos vizinhos que o FastPath de fato encontrou. Para fixar valores, use `SCORE_VERY_SIMILAR`, `SCORE_SIMILAR`, `SCORE_WEAK` (e `SCORE_WEAK_BAND`) no `server/.env`.

## Estrutura

```
server/app/   main (API), runs (uma rodada por vez em cada Event), embeddings (escolhe o motor), pipeline (explicar e compor), fastpath_aga, fastpath_local, analytics, llm, ask (catálogo Cypher), facts, bots, graph (único módulo que fala com o Neo4j), events, stage, performances, ratelimit, policy, routes_events, routes_performances, routes_presenter
scripts/      seed.py, tune.py
web/src/      pages/Participant.tsx, pages/stage/ (atos), components/, lib/ (audio, neo4j, api)
docs/         aplicacoes.md
```
