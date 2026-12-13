# STATUS — Plano de correções no lugar

> Editado **só pelo Tech Lead**, no worktree principal `C:/dev/sora` (ramo `onda3`), em commit direto.
> Codex e Claude pedem lock e informam resultado pelo T3 Code; o Tech Lead registra aqui.
> Plano vigente: `docs/SORA_PLANO_CORRECOES_NO_LUGAR.md`. O `SORA_V2_PLANO_FINAL_SEM_LEGADO.md` está suspenso até o Gate de decisão (2026-12-30, §8).

## Decisões do Heitor

| Data | Decisão |
|---|---|
| 2026-11-25 | Autoriza, de uma vez: `git push -u origin onda3`, push dos ramos `fix/…` e `feat/…` e abertura de PRs com base `onda3`. Merge na `main`, deploy e `alembic upgrade` no servidor continuam pedindo ok separado. |
| 2026-11-25 | Modelo fixo com visão do baseline e do §8: "o que estiver disponível". Nesta máquina só há a chave de QA da Groq (`backend/.env`); o modelo exato (provedor/modelo/versão) é escolhido e anotado aqui e em `docs/benchmarks/baseline.md` antes da primeira medição da 0.5, e não muda até o Gate. |
| 2026-11-26 | O modelo fixo deixa de ser o Groq `qwen/qwen3.8-27b`: a chave de QA recusa com 413 qualquer pedido acima de 7 000 tokens de entrada. O novo é **um Gemini da conexão Google da conta do Heitor (chave do plano gratuito, só a cota grátis; vale a cota medida de RPM e RPD, as execuções podem ocupar vários dias e o produto não é cortado para caber nela)**, com ID estável, visão e ferramentas, escolhido e anotado no `baseline.md` §2 antes da 1ª medição. Ele vale até o Gate. A chave é copiada para a conta de bancada por script local (decifra e cadastra pela API, sem gravar nem imprimir), sem tocar na conta do Heitor. |
| 2026-11-25 | Delegados: Codex `gpt-6.2-sol` (raciocínio medium) nas tarefas de backend; Claude Opus 5.5 na 0.5, na Fase 3/4 e nas revisões. |
| 2026-11-28 (23h18 em Brasília) | **Todo envio para fora abre cartão "Precisa de você"**: e-mail, mensagem, publicação e envio por conector, mesmo quando o pedido já cita o destino. "Sempre permitir" continua só onde o servidor oferece. Hoje o juiz do revisor (`prompts/revisor_acoes.v1.md:18-23`, regra "destino pedido explicitamente: PERMITIR") libera esse envio sem cartão (L07 no `onda3`: 2 de 3 sem cartão; na baseline, 3 de 3). Vira correção da Fase 1, com teste, e é pré-requisito do critério "zero efeito sem cartão" do Gate |
| 2026-12-10 | **Modelo local sem cota para desenvolvimento e QA:** `Qwen3.6-35B-A3B` (llama.cpp, IQ4_XS, contexto 327 680, ferramentas e visão) em `http://127.0.0.1:8080/v1`, sem chave. Cadastrar como provedor `compativel_openai` com `PERMITIR_PROVEDOR_REDE_LOCAL=true` só no ambiente de dev. Pode ser usado à vontade pelos delegados. As comparações do Gate (§8) continuam no modelo fixo da baseline (Gemini), para não perder a comparação; o Qwen entra como medição extra. |
| 2026-12-11 | **Modelo local trocado pelo Heitor, de propósito:** agora é o `qwen4-huihui` (cerca de 56B, IQ4_XS), no mesmo `http://127.0.0.1:8080/v1`, sem chave e sem cota. Substitui o Qwen3.6-35B-A3B para dev e QA. O juiz v2 acertou 10 de 10 com ele, em 3 a 6 s com raciocínio; por isso o prazo do juiz passa de 5 s para 10 s, configurável, no PR #19. |
| 2026-12-11 | **Permissões iguais às do mercado (substitui a de 2026-11-28 e as partes de PR1/PR5 que ela contraria):** a Sora não pede permissão para tudo. **Faz direto, em todos os modos:** pesquisar, ler, navegar, criar e editar coisas no espaço do usuário (Notion, Drive, docs, tarefas, calendário), usar conectores e MCP para isso, inclusive escrita não classificada. **Cartão obrigatório só antes de ação com consequência, em todos os modos e sem "Sempre permitir"** (nem o juiz nem o "Acesso total" aprovam): (a) enviar para outra pessoa (e-mail, mensagem, post, comentário ou resposta a terceiros, convite, compartilhamento); (b) comprar, pagar, assinar ou transferir; (c) apagar ou destruir. O juiz só endurece, pegando (a), (b) e (c) disfarçados. Rotina sem supervisão faz direto o que não tem consequência e recusa (a), (b) e (c), a menos que o usuário os tenha liberado para rotina (PR5). A decisão de 2026-12-10 sobre o PR5 fica assim: as rotinas só param quando precisam de ação com consequência não liberada. Continuam valendo os bloqueios absolutos, a barreira de domínio novo em perfil logado e as regras do PC (decisão 14). Texto novo do catálogo de apps: "Enviar para alguém, comprar ou apagar sempre pede a sua aprovação." |
| 2026-12-12 | **Nada com nome de outro app entra no repositório.** Documento, log, comentário ou PR que cite produto de terceiros pelo nome fica fora. Os dois documentos de referência e o comparativo com o mercado ficaram fora do repositório (cópia guardada fora dele); os nomes que já estavam no repositório saem pelo PR #24 e por um 2º PR depois do #19/#21. Provedores de modelo que a Sora usa (Gemini, Groq, Qwen) e nomes de arquivos de código já existentes não contam. Delegados: não escrever nome de outro app em código, teste, documento ou corpo de PR. |
| 2026-12-11 | **Modos de permissão:** o padrão passa a ser **Automático**: faz direto tudo que não tem consequência e pede só enviar, comprar ou apagar. **Perguntar sempre** fica para quem quer aprovar também cada escrita sem consequência (cartão com "Sempre permitir"). **Acesso total** faz direto e sem as checagens extras do juiz. Enviar, comprar e apagar pedem cartão em todos os modos. A mudança de padrão e dos textos do app vem num PR curto depois do #19. |
| 2026-12-11 | **Entram no plano depois da Fase 1** (vêm do comparativo com o mercado): Gmail, Drive, Agenda e Slack conectados direto; rotina disparada por evento (e-mail novo, Slack, Agenda); aviso por e-mail quando a tarefa termina ou precisa do usuário; link para compartilhar conversa ou arquivo; alerta de limite de uso e "Continuar?" em tarefa cara. Ficam fora por enquanto: usar sem chave de API, colaboração entre pessoas, app de loja/PWA, voz contínua com a Sora e no grupo, prazo da permissão do PC. Correções pequenas que entram sem perguntar: rotina que falha várias vezes pausa e avisa; Parar no chat direto fecha o cartão pendente. |
| 2026-12-10 | **Fase 1, PR2:** a tabela única não muda o que roda hoje. Bot novo, importado ou legado continua sem navegador nem `navegador_pedir_senha` (a visão pública é derivada da tabela canônica em `permissoes.py`), e nenhuma `canal_*` entra num bot comum. |
| 2026-12-10 | **Fase 1, PR3:** as ações que o próprio sistema faz (a Sora postar no chat, a rotina avisar o resultado, atalhos da equipe) **também passam pelo gateway**, com `origem="host"`. Nada de lista de exceções. |
| 2026-12-10 | **Fase 1, PR4:** o texto que um bot vai digitar no PC **não aparece no cartão**: fica a máscara `[N caracteres]` (Cerca B1), e o cartão guarda o hash do texto real. Outro texto exige cartão novo. |
| 2026-12-10 | **Fase 1, PR5:** ferramenta MCP nova entra como `revisor`, e o nome (`get_*`/`list_*`) e o `readOnlyHint` só **sugerem**. **Rotinas que usam MCP param até o usuário classificar as ferramentas** em Configurações. O app avisa qual rotina parou e leva à tela de classificação. |

## Fase atual: 1 — Tool Gateway (começou em 2026-12-10)

Ordem dos PRs (todos contra `onda3`, CI verde, revisão cruzada):
1. `fix/envio-sempre-cartao` (§4.2 passo 4): todo envio e ação destrutiva abre cartão; juiz só endurece; "Acesso total" não aprova envio. Teste: envio com juiz dizendo PERMITIR ainda abre cartão. **Claude** (revisão do Codex).
2. ✅ `refactor/tabela-papeis` ([#16](https://github.com/heitorjsouza812-hub/Sora/pull/16), merge `a31c270`) (passo 3): uma tabela só de papel → ferramentas e de `FERRAMENTAS_COM_CERCA`. **Codex** (revisão do Claude).
3. `feat/gateway` (passos 1, 2): `backend/app/gateway/`, registro, catálogo e MCP chamam `gateway.executar`; metadado "abre o próprio cartão" no catálogo; teste de varredura.
4. `feat/gateway-ledger` (passos 5, 6, 7, 10). A parte 4a, com a migração 0028 e o `hash_acao`, já entrou ([#17](https://github.com/heitorjsouza812-hub/Sora/pull/17), merge `c35e1eb`); falta o 4b, que liga a 0028 no fluxo: migração 0028, `acao_hash`, uso único, ledger.
**O PR3 precisa cobrir antes do G1 (achados da revisão do Codex no PR #19, 2026-12-11):**
- `navegador_acao` com `clicar`, tecla ou lote por ref (por exemplo, um botão "Enviar") é autorizado com 0 cartões com o juiz PERMITIR e em "Acesso total" (`navegador/arvore/ferramentas.py:89`, `revisor/execucao.py:404`).
- `executar_comando` com `com_internet` passa sem cartão (`computador/__init__.py:110`). O gateway tem de exigir cartão para comando que pode ter efeito externo.

**Para a Fase 2 (§5.1/§5.2), achados da revisão do #18 (merge `822351a`, 2026-12-11):**
- Depois de `_criar_equipe` gravar `executando`, uma falha do Redis em `_publicar` ou `enfileirar` deixa a cadeia presa em `executando` com etapas `pendente` (`workers/cadeia.py:230-248`). O outbox resolve.
- O prazo do ARQ (`job_timeout=360`) estourado durante o planejamento deixa a cadeia em `planejando` para sempre, porque nenhum reconciliador olha esse estado.
- O diagnóstico do `test_navegador_worker` ainda não registra o estado da tarefa do worker nem a chave de saúde do ARQ.
- `test_navegador_worker.py::test_fechar_aba_pela_api_libera_a_vaga_no_worker` teve 1 falha de Playwright no Windows (`ERR_ABORTED`), depois 20 de 20.

**Critério de fechamento do #19 (Tech Lead, 2026-12-13):** a classificação determinística é a 1ª camada; o juiz v2 é a 2ª camada para o que não está listado. Na revisão, é bloqueante só o que pula o juiz por estar mal classificado como leitura ou escrita comum conhecida, ou o que executa ação diferente da aprovada. Consequência não listada que cai em `incerto` vai ao juiz e entra como melhoria. Sobrescrever objeto no armazenamento do próprio usuário (ex.: `put_object`) é escrita comum; dar acesso a outra pessoa (membro, colaborador, permissão, convite) é consequência, como enviar.

**Pendências de produto em andamento (briefing de 2026-12-11):** 1) Parar fecha o cartão ([#23](https://github.com/heitorjsouza812-hub/Sora/pull/23), em revisão); 4) anexo no 2º turno: **feito** ([#22](https://github.com/heitorjsouza812-hub/Sora/pull/22), no `onda3` em `a0e2e00`; nome de arquivo limpo e cercado, avisos antigos reescritos sem nome, lista antiga com teto de 1 500 tokens); pendência nova: bot sem a ferramenta `ler_anexo` vê a lista de anexos mas não consegue abrir (anterior ao #22); pergunta do bot no chat direto não é fechada pelo Parar (anotado no #23); 2) "Fiz" sem prova (em andamento); 3) guarda de repetição no laço (depois do 2; uma linha em `montagem.py`, avisada no PR); 5) diretório de colegas fora do prompt (depois do merge do #21). Uma por vez por família; nenhuma mexe em `revisor/**`.

**Pendência nova (não bloqueia):** `tests/integracao/test_fase_b_robustez.py::test_rumo_provedor_fora_do_ar_nao_impede_o_cartao_de_grupo` é instável no CI (rodada 48677404803). Causa provável, pelo Codex: uma corrida que já existia, em que a proposta de grupo aparece antes de a mensagem ser gravada.

5. `feat/mcp-politica` (passos 8, 9): classificação por conector (API do Codex, UI do Claude) e MCP em paralelo.
6. Testes do §4.3 + 20× + contagem de cartões igual ao G0 → **G1**.

Briefs de cada PR (arquivos, passos com arquivo:linha, testes, conflitos): `log/2026-12-10-fase1-briefs.md`. Ordem pelos conflitos: PR1 ∥ PR2 → PR3 → PR4 (a migração e o `hash_acao` podem sair antes) ∥ 5a → 5b; o 5c (UI) pode começar só com o contrato.

**Esquema fechado de `politicas_ferramenta_mcp` (vai na 0028):** `usuario_id`, `conector_id`, `ferramenta` (nome original), `politica` ∈ {`revisor`, `leitura`, `precisa_de_voce`, `liberada_em_rotina`} (padrão `revisor`), `sugestao` (o que o nome/`readOnlyHint` sugerem), `assinatura` (sha256 de descrição + inputSchema + anotações; se mudar, volta a `revisor` e `confirmada_pelo_usuario=false`), `confirmada_pelo_usuario`, `visto_em`, `atualizado_em`; único por (`usuario_id`, `conector_id`, `ferramenta`). Falha fechada: sem linha = `revisor`; erro ao ler = nega.

**Contrato da API de políticas (para a UI do 5c):** `GET /v1/conectores/{id}/ferramentas` (sem rede) · `POST /v1/conectores/{id}/ferramentas/atualizar` · `PUT /v1/conectores/{id}/ferramentas/{ferramenta}` `{politica, assinatura, confirmar_escrita?}` → 404 / 409 (assinatura velha) / 422 (escrita em rotina sem `confirmar_escrita`) · `ConectorSaida` ganha `n_sem_classificacao`, `verificado_em` e o estado `indisponivel`.

## Fase 0 (encerrada em 2026-11-30)

**G0 mesclado na `main` em 2026-11-30, com o ok do Heitor:** [PR #15](https://github.com/heitorjsouza812-hub/Sora/pull/15), merge `2dc495a`. O `onda3` avançou até a `main`, sem reescrever nada, e os worktrees ociosos (`sora-tl-ci`, `sora-codex`, `sora-claude`, `sora-claude-mcp`) ficaram no mesmo commit, sem ramo. Relatório em `log/2026-11-28.md`. Fica pendente: a sessão G no Windows (G01–G10, Excel e Bloco de Notas). O Heitor decidiu que, por enquanto, a Sora roda **só neste PC**: produção local com `docker compose -p sora-prod` em `C:/dev/sora-prod`. O servidor (Oracle) fica para depois.

**Produção local no ar (2026-11-30):** `https://localhost`, código da `main` (`2dc495a`), em `C:/dev/sora-prod`, com o projeto Docker `sora-prod`.
- **Serviços:** Caddy, API, worker, Postgres e Redis, mais o navegador isolado e o proxy de saída.
- **`infra/.env` dessa pasta:** segredos aleatórios, fora do git. A chave da Tavily foi copiada do `backend/.env`. E-mail desligado.
- **`infra/docker-compose.local.yml`:** outras faixas de IP (`172.29.0.0/16` e `10.213.78.0/24`). As faixas originais estão ocupadas pelas redes antigas dos projetos parados `sora` e `sora-tecela`, que não foram mexidas. Esse arquivo também fica fora do git.
- **Banco:** `alembic upgrade head` até a 0027.
- **Teste:** cadastro 201, entrar, GET `conversas`/`provedores`/`agentes`/`grupos` 200, SSE 200 e apagar a conta 204. A conta de teste foi apagada.
- **Convite de uso único criado para a conta do Heitor.**

Comandos, rodados em `C:/dev/sora-prod/infra`:
- subir: `docker compose -p sora-prod -f docker-compose.yml -f docker-compose.local.yml up -d`
- parar: `docker compose -p sora-prod stop`
- logs: `docker compose -p sora-prod logs -f api worker`
- novo convite: `docker compose -p sora-prod -f docker-compose.yml -f docker-compose.local.yml exec api uv run --no-sync python -m app.cli convite criar`
- atualizar para uma `main` nova: `git -C C:/dev/sora-prod pull`, depois `cd ../app && npm run build`, depois o `up -d --build` e o `alembic upgrade head` (`exec -T api uv run --no-sync alembic upgrade head`), **com cópia do banco antes** (`exec postgres pg_dump -U sora sora > copia.sql`).

| Tarefa | Dono | Ramo | Commit | Verificação | Resultado real | Bloqueio | Próximo passo |
|---|---|---|---|---|---|---|---|
| 0.1 Commitar trabalho de 21–22/11 | Tech Lead | `onda3` | `75434fd`, `081bdfd`, `2f7042f` + commit de docs | ruff check/format + `uv run pytest tests/unitarios -q` por commit (worktree `C:/dev/sora-tl-verifica`); `cargo clippy -D warnings` + `cargo test` | 2242 → 2244 → 2246 passam, 0 falham, 5 pulados; Rust 35 passam, 1 ignorado | Docker Desktop desligado (integração não rodada localmente) | push de `onda3` |
| 0.2 Religar o CI | Tech Lead | `onda3` | `f2fb882`, `99f16b3` (teste do App no Node 20); integração consertada pelo [PR #5](https://github.com/heitorjsouza812-hub/Sora/pull/5) (em `71799ad`) | PR de teste #3 contra `onda3` dispara os 4 jobs | **CONCLUÍDA (2026-11-28).** PR #3 (`29ddfbc`): os 4 jobs verdes na rodada 45851808445 (App, backend, desktop e integração em 14m33s); fechado sem mesclar. O job diário 20× passou duas vezes (45743363565 e 45851679177). Histórico: a 1ª rodada (45694848208) teve App ❌ (Node 20, corrigido em `99f16b3`) e integração ❌ (corrigida pelo #5) | proteção da `main`/`onda3` com os 4 jobs obrigatórios é com o Heitor | — |
| 0.3 Bypass de aprovação do MCP | Codex (correção) + Claude (teste) | `fix/mcp-aprovacao` | `397a2fa` (correção), `f1d737a` (teste de integração do §3.3, Claude), `b69a91f` (merge do `onda3`) — [PR #4](https://github.com/heitorjsouza812-hub/Sora/pull/4) | `SORA_MODELO_FALSO=1 SORA_EXIGIR_DOCKER=1 uv run pytest tests/integracao/test_mcp_aprovacao.py -q -rs`, Docker local | **Antes** (`onda3` `7635710` + só o teste): 3 falham, 5 passam. `delete_everything` executou sem cartão com 25 ferramentas nos papéis `pesquisador` e `individual` (efeito `[{'alvo': 'tudo'}]`), e a rotina com 5 recebeu as meta-ferramentas (a regressão do PR #5). **Depois** (`f1d737a`): 8 passam, 0 falham, 0 pulados | integração do CI depende do PR #5 | CI do #4 + revisão do Codex; conferência dos #4 e #5 juntos (Tech Lead) |
| 0.4 Testes de ponta a ponta | Codex | **Tudo no `onda3` (2026-11-28):** #6 `a289b26`, #7 `f63c609`, #9 `748344c`, #8 `d4e1bd0`; junto, o [#11](https://github.com/heitorjsouza812-hub/Sora/pull/11) do Tech Lead em `b8a3361` (corridas em 11 arquivos de teste do app que derrubavam o job App) | #6 `78d578e`…`7e0d9a2` (+ `6e02fb6`); #7 `65f1e24`; #8 `b7d00de`; #9 `c6af89f`; #11 `94749fb`…`5e24da2` | 13 cenários 20/20, 0 skipped | #6: reconexão SSE sem mock (queda real com `[lento:3]`; mutantes que perdem ou repetem evento falham), local 27/0/0. #7: Parar → `cancelado`, prazo → `falhou`, encerramento pelo id do item. #8: aviso de reserva na conversa da Sora e do bot, um por turno. #9: `@todos` com bots pausados avisa; bot apagado no meio da rodada não deixa a rodada sem síntese. #11: estresse da suíte do app (16 execuções sob carga), só testes, suíte 480/0. Cada PR com CI 5/5 verde contra o `onda3` antes do merge | 20/20 no CI duas vezes no ramo (45743363565 e 45851679177); **20× no `onda3` em `d4e1bd0` (rodada 46206168367): verde, 0 falhas e 0 pulados** (aprovação 120, reconexão 20, rotina 40 e os demais arquivos 60/20/20/100). Na mesma rodada, a integração falhou 1 vez em `test_navegador_worker::test_dominio_novo_em_perfil_logado_pausa_aprova_e_navega` ("sem cartão; etapas=[]": o turno não começou em 60 s); passou na rodada seguinte (`13b4b86`) e em todas as anteriores. Investigação com o Codex (`fix/navegador-worker-instavel`) | Revisões cruzadas aprovadas: #6–#9 pelo Claude (workflow com verificação adversarial), #11 pelo Codex (duas rodadas). **Critério 20/20 cumprido**; falta só fechar a instabilidade da integração do navegador |
| 0.5 Baseline | Claude (Opus 5.5) + Heitor | `feat/baseline` [PR #10](https://github.com/heitorjsouza812-hub/Sora/pull/10), rascunho | `54cd737`…`2319e05` (qwen) e `fe353e1`…`5985980` (Gemini) | 30 tela + 30 longas com classe de falha | **Modelo fixo: Google `gemini-3.5-flash-lite`, plano grátis** (version `3.5-flash-lite-07-2026`; visão + ferramenta provadas; os Flash cheios deram 503 ou ficaram sem resposta e os `pro` estáveis dão 404). Cota medida: RPM 15, RPD não atingido (~229 pedidos no dia). **L01–L10, 30 execuções em 18 min (código `a30c98f`, anterior à 0.3): 19 ok / 11 parciais / 0 falhou (63 %)**. Classes: `modelo` 5 (L01 ×3, L03, L05), `aprovacao` 3 (L07: envio MCP sem cartão, o "antes" da 0.3), `contexto` 3 (L10: anexo some no 2º turno). **Wikipédia r4–r6: 3/3 ok**: o clique sem ref era do qwen; a falta de guarda de repetição continua no código. G01–G10: 0/30 | sessão no Windows (~4 h) com o Heitor | Revisão cruzada do Codex no PR #10 → repetir L07 no `onda3` (prova do "depois" da 0.3 com modelo real) → sessão G (`docs/benchmarks/roteiro-sessao-heitor.md`) |

**2026-11-26:** o #4 foi mesclado no `onda3` em `71799ad`, levando o #5 junto (os dois aparecem como MERGED). Na hora do merge:
- 5/5 checks verdes em `8e29522`;
- revisão do Codex: APROVADO;
- revisão do Claude no #5: sem bloqueio além da ordem de merge.

**20/20 no CI** (`workflow_dispatch` 45743363565, `feat/ponta-a-ponta` em `78d578e`):

| Arquivo | Passaram | Falharam | Pulados |
|---|---|---|---|
| `test_e2e_aprovacao` | 100 | 0 | 0 |
| `test_e2e_reconexao_sse` | 20 | 0 | 0 |
| `test_e2e_rotina` | 40 | 0 | 0 |

Repetido sobre as correções da revisão (`9d9c56e`), rodada 45851679177: aprovação 120/0/0, reconexão SSE 20/0/0 e rotina 40/0/0 (passaram/falharam/pulados). Na mesma rodada, a integração ficou vermelha: a 0.4 criou um falso de reserva para a Sora e o bot (`criar_modelo_falso(nome, reserva=True)` em `app/orquestrador/modelos.py`), e o helper `_roteirizar` de `test_mcp_aprovacao.py` não aceitava o argumento (TypeError no turno). O Tech Lead corrigiu em `6e02fb6`, só no teste: a reserva usa o falso comum.

**Correções da revisão do #6** (Codex, antes de ser barrado por um filtro de segurança do provedor; o Tech Lead juntou o `onda3`):
- `80b2486`: partida a frio;
- `997e7ef`: reconexão com o socket caindo no meio da resposta;
- `385bf78`: Parar e depois Permitir não retoma o pedido;
- `bb5142e`: despachos simultâneos;
- `049425f`: unitário do modo real.

**Correção do #7:** `02726a5` encerra o item da fila pelo id.

**Ordem de merge dos PRs #4 e #5** (revisões cruzadas de 2026-11-25):
- O Claude achou, no #5 sem o #4, as meta-ferramentas `conectores_*` duplicadas com 21 ou mais MCP. Isso não abre furo, mas as MCP somem do turno.
- O Codex pediu, no #4, um caso que só passa com o #5.
- Por isso o `fix/mcp-aprovacao` recebe merge do `fix/ci-integracao`, e o #4 entra no `onda3` levando os dois. O `onda3` nunca fica com o #5 sozinho.
- Conferência local dos dois juntos (`d6bef30`, Docker): unitários 2252 passam e 2 pulados (link simbólico no Windows). Na integração:

  | Arquivo | Passam |
  |---|---|
  | `test_mcp_aprovacao` | 8 |
  | `test_relogio_externos` | 6 |
  | `test_etapa6_ancora4` | 14 |
  | `test_relogio_rotinas` | 6 |
  | `test_chave_ferramentas` | 38 |
  | `test_ferramentas_coordenacao` | 10 |

  Nenhuma falha e nenhum pulado na integração.
- Achado 2 do Claude no #5: um pedido que cita navegador ou PC deixa os MCP no catálogo, para não desfazer a economia de contexto de `2f7042f`. Corrigido pelo Tech Lead em `8927cb8`, com 3 unitários; os unitários completos dão 2252 passam.

PRs filhos da 0.4 (`fix/estado-fim-turno`, `fix/aviso-troca-modelo`, `feat/grupo-sintese`):
- Abertos com base temporária `feat/ponta-a-ponta`.
- O Tech Lead muda a base para o `onda3` quando o PR da 0.4 entrar.

2026-11-25 ~21:05: os três delegados pararam por fim da cota e foram retomados a partir do que já estava commitado (nada perdido).

Código medido pela 0.5: `a30c98f`. O `onda3` em `f2fb882` só muda `.github/workflows/ci.yml`, `STATUS.md` e o grupo dev (`pytest-repeat`); o código que roda é o mesmo.

PR de teste da 0.2: [#3](https://github.com/heitorjsouza812-hub/Sora/pull/3) (`ci/teste-pr-onda3`, commit vazio, rascunho, não mesclar).

## Locks de arquivo

| Arquivo / pasta | Dono | Desde | Motivo |
|---|---|---|---|
| `STATUS.md`, `.github/**`, `CLAUDE.md`, `AGENTS.md`, `log/**`, `docs/benchmarks/**` | Tech Lead | 2026-11-25 | §9 |
| `backend/app/revisor/**`, `backend/prompts/revisor_acoes.*` (versão nova do prompt, sem apagar a v1), `backend/app/agentes/middleware/revisor.py`, testes do revisor; `backend/app/agentes/ancora.py` só no ponto do `somente_leitura` (~312); `backend/app/agentes/prompts.py` só para registrar `revisor_acoes.v2` em `VERSOES` (liberado em 2026-12-11) | Claude | 2026-12-10 | Fase 1, PR `fix/envio-sempre-cartao` ([#19](https://github.com/heitorjsouza812-hub/Sora/pull/19)). O Codex não iniciava (Modo de desenvolvedor do Windows desligado) e o Heitor passou o PR ao Claude; revisão do Codex |
| `backend/app/ferramentas/permissoes.py`, `backend/app/agentes/montagem.py`, `backend/app/agentes/middleware/cerca.py`, importadores das tabelas (`api/agentes.py`, `api/compartilhar.py`, `bot_por_descricao.py`, `rascunhos_bot.py`, `middleware/limites.py`, só o necessário) e testes | Codex | 2026-12-10 | Fase 1, PR `refactor/tabela-papeis` ([#16](https://github.com/heitorjsouza812-hub/Sora/pull/16)) |
| `backend/app/gateway/**`, `backend/app/ferramentas/{registro,catalogo_preguicoso}.py`, `backend/app/conectores/{servidores,carregar}.py`, `backend/app/agentes/{ancora,montagem}.py`, `backend/app/agentes/middleware/{revisor,conversa}.py` e `backend/app/revisor/**` (estes dois só depois do merge do #19), `backend/app/sistema1/atalhos_equipe.py`, `backend/workers/{conversa,canal,rotinas}.py` (só as chamadas do host), `backend/app/navegador/arvore/ferramentas.py` (só a ligação), `backend/app/navegador/arvore/{motor.py,pagina.js}` (só expor o alvo real do DOM e revalidá-lo antes do clique ou da tecla; liberado em 2026-12-11) e testes | Codex | 2026-12-11 | Fase 1, PR `feat/gateway` (PR3, [#21](https://github.com/heitorjsouza812-hub/Sora/pull/21), rascunho). A 0028 (#17) e a tabela única (#16) já estão no `onda3` |
| `app/src/components/settings/**`, API de conectores em `app/src/api/` e testes | Claude | 2026-12-10 | Fase 1, PR `feat/mcp-politica-ui` (rascunho até o 5b) |
| `backend/workers/cadeia.py` e testes | Codex | 2026-12-10 | PR `fix/planejar-cadeia-erro` ([#18](https://github.com/heitorjsouza812-hub/Sora/pull/18)) |
| `backend/app/api/conversas.py` (só `_pedir_parada` e o que ela chama para resolver cartões), `backend/app/api/aprovacoes.py` (entrada de `decidir_aprovacao` e duas funções novas), `backend/workers/conversa.py` (só o fim de `_retomar_pedido`, ~630; as chamadas do host seguem com o #21), `backend/app/agentes/checkpointer.py` (duas funções novas) e testes | Claude | 2026-12-11 | Pendência 1, PR `fix/parar-fecha-cartao`: Parar no chat direto fecha o cartão pendente |
| `backend/app/agentes/middleware/{entrega,encerra_depois_de_falar,fala_unica}.py`, `backend/app/ferramentas/falar.py`, `backend/workers/cadeia.py` (só a verificação da entrega) e testes; no máximo uma linha justificada em `montagem.py` | Claude | 2026-12-12 | Pendência 2, PR `fix/fiz-sem-prova`: a regra prefere reforçar `entrega.py` a criar middleware novo |
| `backend/pyproject.toml`, `backend/uv.lock` | Tech Lead | 2026-11-25 | 0.2 (`pytest-repeat`); liberado depois do `f2fb882` (pedir lock antes de mudar) |
| `backend/app/conectores/**`, `backend/app/ferramentas/catalogo_preguicoso.py`, `backend/tests/unitarios/{test_rakazo_fase1,test_rakazo_fase3,test_engrenagem_pedido}.py`, `backend/tests/integracao/test_mcp_aprovacao.py` (novo), `backend/app/agentes/ancora.py` (só se preciso) | Codex | 2026-11-25 | 0.3 |
| `backend/app/llm/falso.py`, `backend/workers/{conversa,configuracao}.py` (só leitura dos prazos por variável), `backend/tests/ponta_a_ponta/**`, `backend/tests/conftest.py`, `backend/tests/integracao/{conftest,relogio_base}.py`, ferramenta de teste nova (só com `SORA_MODELO_FALSO=1`) | Codex | 2026-11-25 | 0.4 (começa depois do PR da 0.3) |
| `docs/benchmarks/**` | Claude | 2026-11-25 | 0.5 (cedido pelo Tech Lead) |
| `backend/tests/integracao/test_mcp_aprovacao.py` no ramo `fix/mcp-aprovacao` | Claude | 2026-11-25 | 0.3, só testes; código de produção do PR #4 segue com o Codex |
| `backend/app/revisor/execucao.py` (só prazo de expiração do cartão configurável, lido apenas com `SORA_MODELO_FALSO=1`; padrão de 10 min intacto) | Codex | 2026-11-25 | 0.4 |
| `backend/app/canais_equipe/{roteamento,servico}.py` | Codex | 2026-11-25 | PR separado `feat/grupo-sintese`: cenário `test_e2e_grupo.py` + síntese da Sora depois do `@todos` (exigida pelo §3.4/§8.1). `@todos` continua só para os bots (decisão 5); uma síntese por rodada, cita entregas e falhas |
| `fix/ci-integracao`: `backend/workers/**`, `backend/app/agentes/{montagem,ancora,ferramentas_do_turno}.py`, `backend/app/ferramentas/**`, testes de integração tocados | Codex | 2026-11-25 | conserto do CI (regressão MCP em rotina + `test_etapa6_ancora4`) |
| `backend/tests/unitarios/test_prazo_aprovacao.py` (novo) | Codex | 2026-11-25 | 0.4 (prazo do cartão só com `SORA_MODELO_FALSO=1`) |
| `backend/workers/{conversa,equipe}.py` (fim por timeout/Parar gravado com o estado certo; hoje vira `concluido`) | Codex | 2026-11-25 | Correção de produto achada pela 0.4. PR separado `fix/estado-fim-turno` (correção + unitário + cenário), com antes/depois do estado no banco; sem estado novo no modelo de dados |
| `backend/workers/portas.py` (aviso de troca de modelo no chat direto) | Codex | 2026-11-25 | Correção de produto achada pela 0.4. PR separado `fix/aviso-troca-modelo`: PT-BR sem termo técnico, só quando a troca aconteceu, uma vez por turno; modelo explícito continua sem troca silenciosa |
| `backend/tests/unitarios/test_estado_fim_turno.py` (novo) | Codex | 2026-11-25 | PR `fix/estado-fim-turno` |
| `backend/tests/unitarios/test_aviso_troca_modelo.py` (novo) | Codex | 2026-11-25 | PR `fix/aviso-troca-modelo` |
| `backend/app/filas/__init__.py` (só a transição de encerramento pelo id do item, não pela pista) | Codex | 2026-11-26 | PR #7, achado da revisão do Claude |
| `backend/app/canais_equipe/sql.py` (só uma consulta de leitura nova: nomes dos bots da rodada por id, inclusive removidos/desativados, restrita ao `usuario_id` dono) | Codex | 2026-11-25 | PR `feat/grupo-sintese` |
| `backend/app/llm/troca.py`, `backend/app/agentes/montagem.py`, `backend/app/agentes/middleware/__init__.py` (só avisar no chat direto que uma reserva respondeu) | Codex | 2026-11-25 | PR `fix/aviso-troca-modelo`. Sem mudar política/ordem de troca nem o aviso da cadeia; modelo explícito sem reserva (unitário); `MiddlewareRevisor` sempre montado |
| `app/src/screens/{SoraChat,AgentChat}.tsx`, `app/src/state/aplicarEvento.ts` e o componente de mensagem que mostrar o aviso, com os testes do app correspondentes (só mostrar na conversa o aviso de que uma reserva respondeu, identificado por um campo próprio do evento e não pelo texto) | Codex | 2026-11-28 | PR #8, revisão do Claude: o aviso só aparecia no painel Trabalho. Decisão do Tech Lead: tem que aparecer na conversa da Sora e na do bot (decisão de 2026-11-16, sem troca silenciosa). Sem mudar o visual existente nem os tokens |
| `backend/tests/unitarios/test_pecas_de_equipe.py` (só acrescentar o unitário da síntese; o armazém em memória pode devolver os nomes em vez de `{}`; sem mudar nem remover testes existentes) | Codex | 2026-11-28 | PR #9, recomendação da revisão do Claude |
| `backend/workers/conversa.py` (gatilhos do modelo falso pelo turno real), `backend/workers/equipe.py` (`[falha_bot]`), `backend/app/orquestrador/modelos.py` (reserva falsa), `backend/app/ferramentas/registro.py`, `backend/app/agentes/montagem.py`, `backend/app/revisor/politica.py` (ferramenta de teste) | Codex | 2026-11-25 | 0.4. Condições: tudo o que é de teste só existe com `SORA_MODELO_FALSO=1`; nenhuma regra de `revisor/politica.py` fica mais permissiva para ferramenta real |

## 0.1 — inventário do trabalho local (2026-11-25, `onda3` sobre `f92a420`)

`git diff --stat`: 39 arquivos rastreados, +782 / −143 (`--ignore-cr-at-eol` dá o mesmo). Mais 15 não rastreados.
Os 12 `app/src-tauri/permissions/autogenerated/*.toml` aparecem como `M` no `git status`, mas o hash no disco é igual ao do índice (só o aviso LF→CRLF do `core.autocrlf=true`): zero linha de mudança. `.gitattributes` não foi tocado.
Varredura de segredos (chaves Groq/OpenAI/Google/Tavily/GitHub/AWS/Slack, chaves privadas, `*_CHAVE=`, senha/token literais) no diff e nos arquivos novos: nada. Só UUIDs de conversas de QA nos logs.

| Commit | Arquivos |
|---|---|
| 1. Modelos e provedor (`75434fd`) | `backend/app/llm/{fabrica,troca,saude}.py`, `backend/app/agentes/visao.py`, `backend/app/orquestrador/modelos.py`, `backend/app/agentes/middleware/{__init__,rastro}.py`, `tests/unitarios/test_modelo_travado.py`, `tests/integracao/test_saude_provedor.py` |
| 2. PC (`081bdfd`) | `backend/app/computador/{conferencia,pc_usuario,servico}.py`, `app/src-tauri/{Cargo.toml,src/pc/{mod,regras,sistema}.rs,permissions/autogenerated/*.toml}`, `tests/unitarios/{test_pc_usuario,test_vela12_pc}.py` |
| 3. Ciclo de ferramentas (`2f7042f`) | `backend/app/agentes/middleware/limite_provedor.py` + `tests/unitarios/test_ancora_limite_provedor.py` (o teste também cobre `falar(final=True)`; no grupo 1 ele reprovava), `backend/app/agentes/prompts.py` + `backend/prompts/{sora_base,lembrete_inicio_turno,lembrete_entrega,navegador_arvore,computador_pc}.v2.md` + `bot_de_grupo.v1.md`, `backend/app/agentes/{ancora,checkpointer,ferramentas_do_turno,montagem}.py`, `middleware/{encerra_depois_de_falar,revisor}.py`, `backend/app/ferramentas/{falar,permissoes,navegador_worker}.py`, `backend/app/navegador/{__init__,arvore/ferramentas,arvore/motor}.py`, `backend/app/revisor/execucao.py`, `backend/workers/{conversa,equipe}.py`, `tests/unitarios/{test_engrenagem_fala,test_navegador_arvore}.py`, `tests/integracao/{test_ancora_pecas,test_fase_b_robustez}.py` |
| 4. Docs | `docs/SORA_PLANO_CORRECOES_NO_LUGAR.md`, `log/2026-11-{21,22,25}.md`, `log/ONDE-PARAMOS.md`, `CLAUDE.md`, `AGENTS.md`, `.gitignore` (+ `.claude/launch.json`), `STATUS.md` |

Fica fora: `.claude/launch.json` (configuração local; entra no `.gitignore`).
`ruff format` aplicado (só espaço e quebra de linha) em `ancora.py`, `middleware/rastro.py` e `navegador/arvore/motor.py`: sem isso o `ruff format --check` do CI reprovava.

## Pendências de produto achadas na Fase 0 (fora dos PRs atuais)

| Achado | Onde | Origem |
|---|---|---|
| Parar no chat direto não fecha o cartão "Precisa de você" do pedido. O cartão continua pendente e, se for permitido depois, não tem efeito, porque o pedido já está `interrompida` | `_pedir_parada` só resolve cartões de cadeia | revisão do Claude no #6 |
| O painel da fila esconde os itens `cancelado`/`falhou` (rótulos e botão Repetir existem, mas o backend não lista), e o worker não avisa o app quando a fila muda | backend da listagem da fila + app | revisão do Claude no #7 |
| Falha do provedor ainda grava `concluido` no item da fila | `workers/conversa.py` | revisão do Claude no #7 (anterior ao PR) |
| A marca de conteúdo externo (`contaminacao.py`) não cobre resultado de MCP, nem direto nem pelo catálogo | `app/agentes/contaminacao.py` | revisão do Claude no #5 (anterior) |
| O prompt de todo bot leva a lista de colegas da conta e cresce ~30 tokens a cada bot criado (com 7 000 de limite de entrada, isso já impede o 1º pedido) | montagem do prompt de sistema | baseline 0.5 (Claude) |
| Navegador: o bot repetiu `clicar` sem ref 8 vezes seguidas, com as refs das sugestões disponíveis; nenhuma guarda de repetição interrompeu o turno | ferramentas do navegador / laço do turno | baseline 0.5, Wikipédia r4–r6 |
| Testes pulados no CI: 6 do computador virtual (imagem `sora-computador:1` não é construída) e 1 em `test_fase_b_robustez.py:1435` (só Windows) | CI | Tech Lead |
| O aviso "Continuei com outro modelo de IA." vive só no stream de eventos (24 h). Depois disso, ou ao abrir a conversa só pelo histórico, a resposta da reserva aparece sem sinal nenhum. Guardar a marca junto da mensagem exige migração (§2, regra 7) | `workers/portas.py:anunciar_reserva`, `mensagens`, `aplicarEvento.ts` | re-checagem do #8 (Claude); as duas verificações acharam que não bloqueia o #8 |
| No chat do grupo, quando a reserva responde por um bot, não sai aviso nenhum (o aviso exige `canal_id` nulo) | `agentes/middleware/__init__.py:41` | re-checagem do #8 |
| Anexo some depois do 1º turno: as mensagens antigas do usuário são remontadas só com `m.conteudo`, sem a lista `<anexos_do_usuario>` com o `anexo_id`. Num pedido de correção ("refaça fevereiro") o bot não consegue reler o arquivo (L10: 0/3) | `workers/conversa.py:278`, `agentes/visao.py:montar_entrada` | baseline 0.5 (Gemini); **corrigido no #22** (`a0e2e00`), falta medir L10 de novo |
| 429 do Google: o tempo de espera vem só no corpo (`RetryInfo.retryDelay`, "Please retry in 32s"), sem `retry-after`. `espera_pedida` lê só o cabeçalho e "try again in", então cairia na espera padrão (5 s × 3) e encerraria o turno antes dos 32 s | `app/llm/limite.py:espera_pedida` | baseline 0.5 (sonda de cota) |
| **PRIORIDADE DA FASE 1 (bloqueia o Gate):** envio para fora com destino citado no pedido sai sem cartão, porque o juiz libera (decisão do Heitor de 2026-11-28, 23h18 em Brasília: todo envio abre cartão). A prova da 0.3 com modelo real ainda pede uma fixture de conector com mais de 20 ferramentas, porque a L07 (6 ferramentas) usa o caminho direto e não passa pelo catálogo | `prompts/revisor_acoes.v1.md:18-23`, `app/revisor/execucao.py:425-432`, `app/revisor/juiz.py:124-134` | L07 no `onda3` ([PR #13](https://github.com/heitorjsouza812-hub/Sora/pull/13)), diagnóstico confirmado pelo Codex |
| `planejar_cadeia` engole a exceção sem log: a cadeia vai para "falhou" sem dizer por quê, e foi um dos dois suspeitos da falha intermitente de `test_navegador_worker` no CI (1 vez, rodada 46206168367). O [PR #12](https://github.com/heitorjsouza812-hub/Sora/pull/12) (`e8fd66d`) deixou o teste repetível e com diagnóstico no tempo esgotado; ainda falta incluir no diagnóstico o estado da tarefa do worker e a chave de saúde do ARQ | `workers/cadeia.py:135` e `:207` | revisão do Claude no #12 |
| "Fiz" sem prova: números errados entregues como certos (L01 ×3, L10 r3) e turno encerrado com "Processando a correção…" sem fazer nada (L10 r1) | laço do turno / verificação da entrega | baseline 0.5 |

## Integração no CI (2026-11-25, rodada 45694848208 do PR #3)

Conferido com Docker local em `f92a420` (antes da 0.1) e `9ce14b1` (onda3 + commit vazio):

| Teste | antes da 0.1 | depois | Situação |
|---|---|---|---|
| `test_relogio_externos.py::test_conectores_mcp_de_ponta_a_ponta` | 6 passam | 1 falha (`mcp__clima__buscar_clima is not a valid tool` numa rotina com 2 ferramentas MCP) | **regressão do trabalho de 21–22/11** → Codex, `fix/ci-integracao` |
| `test_etapa6_ancora4.py` (aviso "não enxerga imagens", `capturado["antes"] >= 2`) | 1 falha | 1 falha | anterior à 0.1 → Codex, `fix/ci-integracao` |
| `test_computador_virtual.py` (4), `test_computador_visao.py` (2) | pulados | pulados | imagem `sora-computador:1` não é construída no CI. Pulado não conta: pendência para o G0 (construir a imagem no job ou rodar fora do CI com prova) |
| `test_fase_b_robustez.py` | — | 40 passam, 1 pulado | ver o motivo do pulado |

## Testes que já falhavam antes da 0.1

Nenhum. `f92a420` (antes): 2189 passam, 0 falham, 52 pulados (rodada sem o grupo `navegador`, ou seja, sem Playwright). Depois da 0.1: 2246 passam, 0 falham, 5 pulados — 2 por falta de permissão para link simbólico no Windows (`test_arquivos.py:140`) e 3 porque o Docker não respondia (`test_modelos_api.py:480,520,549`). Pulado não conta como passou: os 3 do Docker precisam rodar no CI ou com o Docker Desktop ligado.

## Agenda do Heitor no Windows (0.5 e gates)

| Bloco | Duração | Quando | Estado |
|---|---|---|---|
| Baseline G01–G10 | ~4 h | a combinar (até 2026-12-02) | a agendar |
| G3 | ~2 h | semana 3 | — |
| G4 | ~4 h | semana 4 | — |
| Rodada final | ~4 h | até 2026-12-30 | — |
