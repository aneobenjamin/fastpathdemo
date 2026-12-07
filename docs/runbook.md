# Runbook do dia da demo

Uma página para quem apresenta. Serviço: `fastpath-music` no Cloud Run (projeto `media-501921`, região `southamerica-east1`). Os comandos `gcloud` rodam no Cloud Shell ou num notebook com `gcloud` logado; nenhum deles mostra segredo.

## Na véspera (congelamento)

1. Tag da versão: `git tag demo-AAAA-MM-DD && git push origin demo-AAAA-MM-DD`.
2. Deploy: `scripts/deploy.sh demo-AAAA-MM-DD`. Ele imprime a revisão que estava no ar e o comando de rollback: **anote os dois**. No fim, `health: ... OK`.
3. Teste de fumaça no celular: crie um Event em `<URL do serviço>/#/novo`, abra o palco, escaneie o QR, toque uma melodia, rode o FastPath e veja a Tribe chegar no celular.
4. **Event de reserva:** num Event separado, crie os ecos, rode o FastPath uma vez e guarde o código e o Presenter code. Os resultados ficam no grafo; se o FastPath falhar ao vivo, o palco abre esse Event e a galáxia, o duelo, compor e pergunte funcionam com ele.

## Uma hora antes

1. `doctor` contra a produção, do notebook (abre uma AGA session de teste por ~2 minutos; `--skip-fastpath` pula essa parte):
   `uv run --project server python scripts/with_credentials.py credentials/<arquivo>.txt scripts/doctor.py`
   Atrás de VPN que intercepta TLS, antes: `export SSL_CERT_FILE=$(server/.venv/bin/python -c "import certifi;print(certifi.where())")`.
2. `<URL do serviço>/api/health` com `"llm": true`, `"backend": "aga"` e o modelo do Gemini.
3. Crie o Event da apresentação, abra o palco (`#/palco/<código>`) e clique em **Aquecer sessão AGA** na engrenagem (leva de 1 a 3 minutos).
4. QR testado num celular fora da rede do escritório (4G).

## Durante: se X, faça Y

| Sintoma | O que fazer |
|---|---|
| Resposta de IA demora ou vem o aviso de texto de reserva | Siga: depois de 20 s o palco usa os textos de reserva sozinho. Fala: "o modelo atrasou; o resultado é o mesmo, só a frase é a de reserva". |
| A sessão AGA não sobe ou a rodada dá erro | Engrenagem → **Aquecer sessão AGA** de novo. Se não resolver em 2 minutos, abra o Event de reserva. |
| Celulares não entram | Confira o QR e a URL no Lobby; peça para abrir no 4G. Com muita gente na mesma rede, espere 1 minuto (limite por IP). |
| O serviço inteiro caiu ou a revisão nova quebrou | Rollback para a revisão anotada: `gcloud run services update-traffic fastpath-music --region southamerica-east1 --to-revisions=<revisão>=100` (troca na hora, sem build). |
| O Gemini caiu de vez | A demo segue com os textos de reserva. Não troque configuração no meio da apresentação. |

## Depois

1. Engrenagem → **Encerrar sessão AGA**, e encerre o Event (o encerramento também apaga a sessão). A sessão é cobrada enquanto existir.
2. No [Aura Console](https://console.neo4j.io), em Graph Analytics, confira que não sobrou sessão `fastpath-music-*`.
3. Gasto: [Billing do GCP](https://console.cloud.google.com/billing) e a fatura da Aura. O Cloud Run mantém uma instância ligada (CPU sempre alocada); para parar esse custo depois da demo: `gcloud run services update fastpath-music --region southamerica-east1 --min-instances 0`.
