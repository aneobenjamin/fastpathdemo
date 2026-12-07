# Limites de custo e de abuso

Todos os limites que protegem a conta do dono ficam aqui, num lugar só. São variáveis de ambiente do serviço, **lidas uma vez na partida do servidor**. Para mudar um valor: altere a variável e publique uma nova revisão (no Cloud Run, `gcloud run services update fastpath-music --update-env-vars NOME=valor`, que cria uma revisão nova; no seu computador, reinicie o `uvicorn`). Um teste (`tests/test_limits.py`) confere que esta tabela e os padrões do código dizem a mesma coisa.

| Variável | Padrão | O que limita | O que o usuário vê quando bate |
| --- | --- | --- | --- |
| `MAX_AGA_SESSIONS` | `3` | AGA sessions vivas ao mesmo tempo, somando todos os Events (conta também as que já existem na Aura com o nosso prefixo) | Presenter: a rodada recusa com "sessões AGA demais ativas" |
| `MAX_EVENTS_PER_DAY` | `10` | Events criados em qualquer janela de 24 h, todos os Presenters juntos | Quem cria: "limite de Events por dia atingido" (429) |
| `MAX_PERFORMANCES_PER_EVENT` | `300` | Performances (melodias) de um Event: das pessoas no envio, e de todos os tipos (pessoas, Ecos e composições da IA) ao compor | Participant: "este Event está lotado" (409). Presenter ao compor: o mesmo aviso |
| `GDS_SESSION_TTL_MIN` | `30` | Tempo **ocioso** de uma AGA session (a Aura apaga, e o servidor também) | A sessão some; a próxima rodada cria outra |
| `AGA_MAX_TOTAL_MINUTES` | `240` | Tempo **total** de vida de uma AGA session (4 h), mesmo em uso | A sessão é encerrada (depois de uma rodada em andamento) |
| `MAX_LLM_CALLS_PER_EVENT` | `200` | Chamadas ao modelo de linguagem por Event, para sempre (rodadas, perguntas, explicações e composições gastam do mesmo saldo) | Presenter: aviso no Stage, e os textos passam a ser os de reserva |
| `AI_TIMEOUT_SECONDS` | `20` | Tempo máximo de uma chamada ao modelo | Os textos de reserva aparecem no lugar da resposta que não veio |
| `AGA_SWEEP_SECONDS` | `60` | De quanto em quanto tempo o servidor procura sessões vencidas | nada (só a precisão dos tempos acima) |
| `EVENT_RETENTION_DAYS` | `90` | Dias sem uso até um Event ser apagado | Event expirado responde como inexistente |
| `RATE_LIMIT_WRITES_PER_MIN` | `300` | Escritas por minuto, por endereço IP | "Muitas tentativas" (429) |
| `RATE_LIMIT_READS_PER_MIN` | `3000` | Leituras por minuto, por endereço IP | "Muitas tentativas" (429) |

No Cloud Run, o "endereço IP" é o último do cabeçalho `X-Forwarded-For`, o único que quem chama não escreve (`TRUST_FORWARDED_FOR=true`, ligado pelo `scripts/deploy.sh`). Sem isso, todo mundo dividiria um só limite.

Uma chamada ao modelo é uma conversa com ele: uma rodada gasta uma por modo para nomear tribos e uma por grupo de até 8 pessoas para os perfis, então 200 chamadas cobrem várias rodadas de um Event cheio.

## Pior caso estimado

Os limites acima impedem que o gasto passe de um teto, mesmo que alguém abuse:

- AGA: no máximo `MAX_EVENTS_PER_DAY` × `AGA_MAX_TOTAL_MINUTES` = 10 × 4 h = **40 horas de sessão por dia** (2 GB cada, 80 GB-hora). O teto de 3 sessões simultâneas não muda esse total; só impede que passe de 3 ao mesmo tempo. O preço por GB-hora vem do Aura Console (não está medido aqui).
- Modelo de linguagem: no máximo 200 chamadas × 10 Events = 2000 por dia.
- Estimativa do dono para o dia pior: **cerca de US$ 30**. É uma estimativa, **sem medição**; confirme com os alertas de gasto (ticket 15).

A Aura Pro em si (a instância) e o Cloud Run não entram nessa conta: são custo fixo do serviço.
