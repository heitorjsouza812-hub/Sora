# DeepSeek Harness × Sora: o que pegar das configs dele sem migrar

> Análise de 2026-12-11 (Hermes, para Heitor). Fontes: README e docs oficiais do
> [deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness)
> (MIT, developer preview), quickstart/plugins da documentação oficial, e o plano
> `SORA_PLANO_CORRECOES_NO_LUGAR.md` (§8 Gate, §8.2 tabela de troca por classe de
> falha, §8.3 checklist DSH de 2026-11-25). Cruzado com a análise do Grok Bot
> ([grok-bot.md](grok-bot.md)) e com o estado do backend em `onda3`.
>
> **Perga que este documento responde:** "estamos com problema de arquitetura e
> modelagem; estávamos pensando em mudar para o DeepSeek Harness; o que pegar das
> configs dele para colocar na Sora agora, sem migrar?"

## 1. O que o dsh é (fatos, não propaganda)

- **MIT, developer preview, com aviso deles próprios**: "THERE WILL BE
  COMPATIBILITY-BREAKING CHANGES" (README) e só tags alpha/rc até agora. O plano da
  Sora já registra isso no §8.3 item 4.
- Arquitetura **"everything is a plugin"** sobre o **Cordis** (paper
  arXiv 2608.25512). Plugin = módulo TypeScript que exporta `apply(ctx)`; registra
  capacidades via `ctx`; **cleanup automático ao descarregar** (listeners, tools,
  timers); `ctx.effect()` para disposal explícito; `inject: ['tools','llm']` declara
  dependências e o framework espera os serviços antes de carregar o plugin.
- Configuração por **perfis + overlays**: `cordis.yml` e `--patch <arquivo>`; o
  perfil `sdk-minimal` traz shell persistente (bash/pwsh) e `danger-full-access` —
  por isso o §8.3 item 1 manda criar perfil próprio **sem shell, sem filesystem
  nativo, sem instalação de plugin**, com aprovação ligada, e **provar que as
  ferramentas nativas saíram**.
- Plugins oficiais (site): **Agent teams** (experimental), **Auto approval review**
  (experimental), **Scheduled tasks** (experimental), **Voice input** (experimental),
  Terminal, Agent loop, Subagents. Ecossistema com topic `dsh-plugin` no GitHub.
- **Creator mode**: criar plugin pelo chat ("Write a Pomodoro timer plugin for me" →
  escreve `package.json` + `client.js`, instala via `plugin_manager.install_bundle`
  e **verifica o estado ao vivo** antes de dizer que funcionou).
- **Vista de trajetória** (developer tools): timeline por turno com hierarquia
  SYSTEM/USER/CONTEXT/ASSISTANT/TOOL, por chamada: Summary, Payload, Result, Schema,
  Timing; filtro por Duration/Turns/Calls. O bloco **CONTEXT** mostra por turno:
  "workspace policy, available skills, and this turn's environment snapshot".
- Ferramenta `schedule_create` com schema estruturado:
  `{prompt, title, weekly: {time, time_zone, weekdays}}`.
- Settings → Models: chave salva, **rota de modelo utilizável na hora, sem
  restart**; outros provedores e endpoints OpenAI-compatíveis. Política de
  permissão ativa: "asks before operations that require approval under the active
  permission policy".
- Runtime **Node/TS** (`npx @deepseek-ai/dsh web`, porta 3080; desktop também), com
  **Python SDK** separado (`deepseek-harness-sdk` — não confundir com o
  `deepseek-harness` de terceiros no PyPI, §8.3 item 3). Sessões endereçáveis
  (mensagens entre sessões, importação de chats do DeepSeek).

## 2. O problema real da Sora, honestamente

O §8.2 do plano já nomeia as classes de falha que justificariam a troca:
**`modelo`/`contexto`/`schema` no loop** (planejamento ruim, loop de ferramenta,
perda de instrução) → DSH no lugar do LangGraph; `executor` na tela → Cua;
`prazo`/`estado`/`transporte` → Hatchet.

Análise honesta: **o DSH é um loop diferente, não uma classe de problema
diferente.** Ele não conserta "planejamento ruim" por decreto — qualquer harness
sofre dos mesmos três males. O que torna esses males *manuseáveis* no dsh é outra
coisa, e é isso que se copia:

1. **Observabilidade do loop** (trajetória + snapshot de contexto por turno);
2. **Disciplina de perfil/plugin** (a superfície de ferramentas de cada modo é
   explícita e provável por teste; auditoria de egresso embutida).

Ou seja: pegar essas duas coisas **agora** serve aos dois cenários do Gate —
aumenta a chance de o Gate passar com LangGraph **e** deixa a migração futura
barata, porque os testes de paridade do §8.3 (13 testes + fixtures) só viram
gate de verdade se a execução for inspecionável.

## 3. O que pegar (ordenado por valor contra as 3 falhas do loop)

Cada item: evidência no dsh → ação concreta na Sora → onde cai no repo.

### 3.1 Snapshot de contexto por turno no ledger — **mata "perda de instrução"**
- **dsh**: a vista de trajetória mostra o bloco CONTEXT de cada turno (policy +
  skills + snapshot do ambiente) como objeto inspecionável.
- **Sora**: gravar no ledger (Fase 1) o **snapshot explícito do que o modelo viu**
  por turno: versão do prompt de sistema, habilidades injetadas, fragmentos de
  memória recuperados, estado do ambiente. Barato em cima do ledger + SSE que já
  existem.
- **Por que**: hoje "perdi a instrução" é não-determinismo misterioso; com o
  snapshot vira pergunta respondível — a instrução estava no snapshot? foi
  perdida no resume/sumarização? foi sobrescrita por outro bloco?
- **Onde**: `backend/app/orquestrador` + ledger do gateway; expor no SSE.

### 3.2 Vista de trajetória ("Ver execução") — **mata "loop de ferramenta" no olho**
- **dsh**: timeline turno → chamadas → payload/result/schema/timing, com filtro e
  duração por passo.
- **Sora**: tela "Ver execução" (ou painel devtools no desktop) construída sobre o
  ledger existente: cada turno, cada `gateway.executar`, payload, resultado,
  timing, aprovação. Também é **feature de produto** (confiança: "me mostra o que
  você fez"), não só dev tool.
- **Por que**: as três falhas do §8.2 viram visíveis; o Gate deixa de ser
  contagem de acertos cega e passa a ter prova por execução.
- **Onde**: `app/src` (nova view) consumindo os eventos do gateway.

### 3.3 Perfil de permissão nomeado + teste que prova a superfície — **mata "roda demais"**
- **dsh**: perfis (`sdk-minimal` com shell + `danger-full-access`); o checklist do
  §8.3 exige perfil próprio **sem** shell/filesystem/plugin e **prova** de que as
  ferramentas nativas saíram.
- **Sora**: modelar Perguntar/Automático/Acesso total como **perfil versionado**
  `{ferramentas, shell, filesystem, plugins, aprovações, limites}` — não como
  flags espalhadas — e escrever **um teste por modo asserindo o catálogo que o
  modelo vê**. O Grok Bot corrobora: lá, política por equipe e "always allow" são
  artefatos explícitos, com diff de regra (`sand-rule-text-diff`).
- **Onde**: `backend/app/ferramentas` + testes do gateway (Fase 1).

### 3.4 Marcar contexto de encanamento (reminder blocks) — **attribui "perda de instrução"**
- **dsh/litellm**: o harness injeta contexto como texto de mensagem; o
  `complexity_router` do **litellm (já é dependência do backend,
  `langchain-litellm==0.11.1`)** remove "reminder blocks" com delimitadores padrão
  (`reminder_markers`) antes de classificar/cobrar — "plumbing, not something a
  human asked for".
- **Sora**: delimitador padrão para todo contexto de encanamento (injeções de
  sistema, lembretes de habilidade, snapshot de ambiente). Efeito: router/juiz/
  contabilidade de custo removem o plumbing; e quando o modelo ignora uma
  instrução, dá para dizer se ela era do usuário ou do encanamento.
- **Onde**: `backend/app/llm` (`mensagens.py`, `custo.py`) — o padrão já está no
  litellm instalado.

### 3.5 Auditoria de egresso como teste — **BYOK/LGPD provado, não prometido**
- **dsh**: envio do log de sessão para a DeepSeek vem **ligado por padrão**; o
  §8.3 item 2 manda desligar e **provar com teste de saída de rede**.
- **Sora**: teste de egresso por modo no gateway: em modo local/BYOK, as únicas
  saídas são os provedores do usuário; toda telemetria (logs de sessão, flags,
  analytics) é opt-in e provada. Extensão natural do proxy de egresso que já
  recusa IP privado.
- **Onde**: `backend/tests` + proxy de egresso.

### 3.6 Manifesto de plugin + health-check no registro — **conectores de confiança**
- **dsh**: plugin declara `name`, `inject` (dependências), e o framework só carrega
  com os serviços prontos; cleanup automático ao descarregar.
- **Grok Bot** (reforço): conector "inicia em até um minuto e escreve **apenas**
  mensagens MCP no stdout; outros logs vão para o stderr"; credenciais no ambiente
  quando roda fora do app; política por equipe (obrigatório/bloqueado).
- **Sora**: registro de conector/ferramenta com **manifesto**
  `{nome, versão, classe de permissão, schema de config, health-check, local de
  execução}` e health-check no registro (handshake + timeout), não no primeiro
  uso. É a espinha do Tool Gateway da Fase 1 e do item 7 do doc de mercado
  (Google/Slack chegam como plugins, não como código novo no loop).
- **Onde**: `backend/app/conectores` + `ferramentas` (Fase 1).

### 3.7 Revisor como interceptor atrás do gateway — **confirma a arquitetura**
- **dsh**: "Auto approval review" é **plugin experimental no caminho** da execução,
  não código dentro do loop.
- **Sora**: o revisor/juíz (que é mais profundo que o do dsh — ledger, juízes,
  bloqueios absolutos) fica **atrás de `gateway.executar`** como estágio
  inspecionável e testável isoladamente; regra "juiz só endurece" preservada. A
  Fase 1 já cria essa costura; este item só a confirma contra a prática do dsh.
- **Onde**: PRs 1–5 da Fase 1 (`STATUS.md`).

### 3.8 Schema estruturado para agendar — **mata "schema ruim no loop"**
- **dsh**: `schedule_create` com `{prompt, title, weekly:{time, time_zone,
  weekdays}}` — o modelo preenche um objeto, não escreve texto livre.
- **Sora**: criação/edição de rotina como ferramenta estrita com **timezone**
  (`America/Sao_Paulo`) e dias da semana; o parsing de "toda sexta às 17" sai do
  caminho do modelo.
- **Onde**: `backend/app/rotinas` + catálogo de ferramentas.

### 3.9 `HarnessBridge` + teste de contrato de pausa/retomada — **a apólice do Gate**
- **plano §8.3 items 4–5**: DSH tem de provar pausa/retomada como o "Precisa de
  você" faz com `interrupt()` + checkpointer; entrar atrás de uma interface
  `HarnessBridge`, LangGraph como reserva; trocar **um motor por vez**.
- **Sora, agora**: (a) definir a interface `HarnessBridge` **hoje**, com só o
  LangGraph implementando; (b) escrever o **teste de contrato de
  pausa/retomada/carimbo de retomada** contra a stack atual — ele passa hoje e
  vira a régua que o DSH (ou qualquer motor) terá de passar depois. Contrato
  sobrevive ao motor.
- **Onde**: `backend/app/orquestrador` + `backend/tests/contrato`.

### 3.10 Creator mode com verificação ao vivo — **habilidades que nascem provadas**
- **dsh**: cria o plugin pelo chat, instala (`plugin_manager.install_bundle`) e
  **verifica o estado ao vivo** antes de afirmar sucesso.
- **Grok Bot** (variante de UX): "ensinar gravando" (`teach-recording-controls`).
- **Sora**: rascunho de habilidade/ferramenta criado pelo bot na conversa →
  instalado → **verificado ao vivo** (estado real, não declaração) antes de
  aparecer como "habilidade aprovada". Encaixa na decisão de 2026-12-11
  (criar/editar direto no espaço do usuário).
- **Onde**: `backend/app/habilidades` + fluxo de aprovação.

### Bônus (já quase existe)
- **Hot-swap de modelo sem restart** (dsh: Settings → Models vale na hora):
  confirmar que `backend/app/llm/troca.py` troca o modelo **no meio da sessão**
  sem reiniciar worker; se não troca, é um P para alinhar com o "aviso de troca de
  modelo" que já está no `STATUS.md`.

## 4. O que NÃO pegar

1. **Migrar agora.** O Gate (2026-12-30, §8) decide; dsh é pre-1.0 com breaking
   changes declarados; Node/TS contra backend Python = segundo runtime + ponte.
   Os itens 3.1–3.5 e 3.9 atacam exatamente as três classes do §8.2 sem trocar
   motor nenhum.
2. **O Cordis em si** (biblioteca de DI/eventos). Copiar a **disciplina**
   (manifesto, `inject`, cleanup automático, perfil provável por teste), não a
   dependência.
3. **Perfil `sdk-minimal` como está** — o §8.3 item 1 já diz: traz shell e
   `danger-full-access`; se o DSH vier, perfil próprio sem shell/fs/plugins.
4. **Log de sessão para a DeepSeek** (vem ligado) — desligar + teste de egresso
   (item 3.5) antes de qualquer código do DSH.
5. **O Web UI do dsh como UI da Sora** — a Sora tem Tauri + PT-BR + produto; o UI
   do dsh é referência de desenvolvedor, não de produto.
6. **Pacote `deepseek-harness` do PyPI** — colisão de nome com o SDK oficial
   (`deepseek-harness-sdk`), já anotado no §8.3.

## 5. Veredito

**Não migrar; transplantar.** O valor do dsh para a Sora hoje não é o motor, é o
**instrumento**: snapshot de contexto por turno (3.1), trajetória (3.2), perfil de
permissão provável (3.3), plumbing marcado (3.4), egresso auditado (3.5) e
contrato de HarnessBridge (3.9). Com esses seis, o Gate de 2026-12-30 passa a ter
prova por execução em vez de contagem cega — e se reprovar na classe
`modelo/contexto/schema`, o DSH entra pela `HarnessBridge` já com perfil, testes
de paridade e auditoria de egresso prontos, como o §8.3 sempre exigiu.

Ordem sugerida dentro da Fase 1 (sem mudar o plano vigente):
3.9 (contrato + bridge) → 3.3 (perfis + testes de superfície) → 3.1 (snapshot no
ledger) → 3.5 (teste de egresso) → 3.2 (tela Ver execução) → 3.4 (reminder blocks)
→ 3.6/3.8 (manifestos + schema de rotina) → 3.10 (creator mode).