# Fase 1 (Tool Gateway): briefs para o Codex, PR2 a PR5

Conferi tudo em `C:/dev/sora`, ramo `onda3`, commit `93bf076`, só lendo. As linhas abaixo são as do código atual.

Antes dos briefs, o que achei ao conferir os mapas:
- **O PR1 ainda não existe no disco.** Não há ramo `fix/envio-sempre-cartao` local, e os worktrees `sora-codex`, `sora-claude` e `sora-claude-mcp` estão sem ramo (HEAD solto), parados em `2dc495a` e sem mudanças. Por isso, o conflito com o PR1 abaixo é deduzido pelo escopo dele, não por um diff.
- **Há uma 5ª fonte de "papel → ferramentas" que nenhum mapa citou:** `FERRAMENTAS_DA_ANCORA`, em `backend/app/agentes/ancora.py:60-73`. `montagem.nomes_das_ferramentas` soma essa tabela em `montagem.py:140`. Ela não duplica `FERRAMENTAS_POR_PAPEL`: é um acréscimo de memória e pendências. Mas o teste de "tabela única" precisa saber que ela existe e foi deixada de fora de propósito.
- **Os mapas 3 e 4 dão esquemas diferentes para `politicas_ferramenta_mcp`.** O mapa 3 usa `livre|revisor|cartao_fixo`. O mapa 4 usa `revisor|leitura|precisa_de_voce|liberada_em_rotina`, mais `sugestao`, `assinatura` e `visto_em`. Como a 0028 é uma só (regra 7, passo 10), **o esquema do mapa 4 precisa estar fechado no `STATUS.md` antes de o PR4 abrir.** Senão o PR5 precisaria de outra migração.
- **O papel `individual_minimo`** (`permissoes.py:78`) não está na tabela. Ele devolve `[]` de propósito, por `.get` em `permissoes.py:83`. Precisa continuar assim.

---

## PR2 — `refactor/tabela-papeis` (§4.2 passo 3)

**Objetivo:** uma tabela só de papel → ferramentas e uma só `FERRAMENTAS_COM_CERCA`, as duas em `backend/app/ferramentas/permissoes.py`. Mais um teste que falha se alguma delas for definida em outro módulo.

**Decisão do Heitor antes de começar (bloqueia o PR):**
- **Opção A**, como o plano manda: adotar a tabela de `montagem.py`. Com isso, todo bot `individual` novo, promovido, importado, de rascunho ou do fallback ganha 14 ferramentas de navegador, inclusive `navegador_pedir_senha`. Bots antigos gravados com `{}` também ganham, por `permissoes.py:76-77`. E o limite sobe para 40/64 (`middleware/limites.py:57`), o contrário do §7.3.
- **Opção B**, a que recomendo: tabela única igual à de `montagem.py`, mais uma constante derivada `FERRAMENTAS_PADRAO_DO_BOT`, sem as ferramentas `navegador_*`. O comportamento atual dos bots não muda.
- Por que isso importa: o plano diz que a tabela de `montagem` "é a que roda". Para o bot 1:1 isso é falso. `workers/conversa.py:241,627` sempre passa `ferramentas_do_bot` e nunca `None`, então quem vale ali é `permissoes`.

**Arquivos permitidos (lock):**
- `backend/app/ferramentas/permissoes.py`
- `backend/app/agentes/montagem.py`, só a linha 21 e as linhas 36-70
- `backend/app/agentes/middleware/cerca.py`
- `backend/app/api/agentes.py`
- `backend/app/bot_por_descricao.py`
- só na opção B: `backend/app/api/compartilhar.py` e `backend/app/rascunhos_bot.py`
- opcional (trocar o import para `permissoes`): `backend/workers/cadeia.py`, `backend/app/ferramentas/pecas.py`, `backend/app/agentes/ferramentas_do_turno.py`
- testes: `backend/tests/unitarios/test_tabela_unica_ferramentas.py` (novo), `test_chave_consistencia.py`, `test_ferramentas_do_bot.py`

**Passos:**
1. **`permissoes.py:23-52`:** trocar pelo conteúdo de `montagem.py:36-70`, com tuplas e com o papel `canal`. Tipo: `dict[str, tuple[str, ...]]`. Em `permissoes.py:83`, trocar o `.get(papel, [])` por `.get(papel, ())`.
2. **`permissoes.py:58`:** `FERRAMENTAS_COM_CERCA` passa a ser a versão de `cerca.py:19`, que inclui `chamar_conector`. Apagar `FERRAMENTAS_COM_REVISOR` (`permissoes.py:54`), que ninguém importa.
3. **`montagem.py:21`:** importar `FERRAMENTAS_NAVEGADOR, FERRAMENTAS_POR_PAPEL` de `permissoes` (reexportação, com `# noqa: F401`). Apagar as linhas 36-70. `PapelAgente` (32-34) fica.
4. **`cerca.py:19`:** `from app.ferramentas.permissoes import FERRAMENTAS_COM_CERCA`. Não cria ciclo, porque `permissoes` não importa nada do app.
5. **`api/agentes.py:42-57`:** tirar o papel `canal` da união: `... for papel, lista in FERRAMENTAS_POR_PAPEL.items() if papel != "canal" ...`. A lista de navegador escrita à mão (43-57) passa a derivar de `FERRAMENTAS_NAVEGADOR` + `"navegador_pedir_senha"`. **Sem isso há regressão de segurança:** a API e a sugestão do Novo bot (`bot_por_descricao.py:74`) passariam a aceitar `canal_delegar` e `canal_transferir` num bot comum.
6. **`bot_por_descricao.py:14-23`:** a lista `NAVEGADOR` passa a derivar de `FERRAMENTAS_NAVEGADOR`, para não sobrar uma 4ª cópia parcial.
7. **Só na opção B:** criar `FERRAMENTAS_PADRAO_DO_BOT` em `permissoes.py` e usar em:
   - `api/agentes.py:279`, `:296`, `:314` e `:349`
   - `compartilhar.py:375`
   - `bot_por_descricao.py:45`
   - `rascunhos_bot.py:84`
   - `permissoes.ferramentas_do_bot` (linha 77)

**Testes obrigatórios:**
- **Novo `test_tabela_unica_ferramentas.py`.** Varre `app/**` e `workers/**` pela árvore sintática (AST). Cada uma de `FERRAMENTAS_POR_PAPEL`, `FERRAMENTAS_COM_CERCA` e `FERRAMENTAS_NAVEGADOR` só pode ter `Assign` ou `AnnAssign` em `app/ferramentas/permissoes.py`. Confere também que `montagem.FERRAMENTAS_POR_PAPEL is permissoes.FERRAMENTAS_POR_PAPEL` e `cerca.FERRAMENTAS_COM_CERCA is permissoes...`, e que `"chamar_conector"` está na cerca. `FERRAMENTAS_DA_ANCORA` fica fora da varredura, com um comentário dizendo por quê.
- **`test_chave_consistencia.py:178`:** acrescentar `assert not {n for n in FERRAMENTAS_CONHECIDAS if n.startswith("canal_")}`.
- **`test_ferramentas_do_bot.py`:** fixar o que `ferramentas_do_bot([])` e `ferramentas_do_bot(None)` devolvem quanto ao navegador. Na opção A, contém `navegador_observar`. Na B, não contém.
- **Do §4.3, nenhum cabe aqui.** É pré-requisito do teste de varredura e do `test_gateway_sem_cartao_extra`.
- **Rodar:** `uv run ruff check . && uv run ruff format --check . && uv run pytest tests/unitarios -q`, com atenção a `test_chave_consistencia`, `test_ferramentas_coordenacao`, `test_ferramentas_do_bot`, `test_engrenagem_navegador_catalogo`, `test_ancora_limite_provedor` (20/30 contra 40/64) e `test_motor2`. Rodar também `SORA_MODELO_FALSO=1 uv run pytest tests/integracao/test_mcp_aprovacao.py -q -rs` e `app/qa/e2e.mjs` (cria um bot e confere os chips do rascunho).

**Como provar antes e depois:**
- O teste novo **falha em `93bf076`**: há duas definições de `FERRAMENTAS_POR_PAPEL` (`montagem.py:36` e `permissoes.py:23`) e duas de `FERRAMENTAS_COM_CERCA` (`cerca.py:19` e `permissoes.py:58`). Depois do PR, passa.
- O assert de `canal_*` passa antes e depois. Ele existe para pegar quem fizer o passo 5 sem o filtro.
- Na opção B, um diff de `ferramentas_do_bot([])` e de `POST /v1/agentes` (as ferramentas gravadas) antes e depois tem de sair idêntico.

**Riscos:**
- A mudança de produto escondida da opção A, descrita acima.
- A troca de lista para tupla. O grep não achou nenhuma mutação, mas vale conferir.
- `nomes_das_ferramentas` (`montagem.py:131`) indexa com `[contexto.papel]`. Se o papel não estiver na tabela, levanta `KeyError`, como já acontece hoje.

**Conflito com o PR1:** nenhum arquivo em comum. **Pode rodar em paralelo ao PR1.**

---

## PR3 — `feat/gateway` (§4.2 passos 1 e 2)

**Objetivo:** criar `backend/app/gateway/`, que passa a ser o único lugar que monta `StructuredTool` e o único que chama `conferir_acao`. Os caminhos A a G passam a chamar `gateway.executar`. O `MiddlewareRevisor` fica só com a interface e o rastro. Saem as listas por nome e entra o metadado `cartao_proprio` e `meta_catalogo`. Entra também o teste de varredura.

**Arquivos permitidos (lock):**
- `backend/app/gateway/**` (novo)
- `backend/app/ferramentas/registro.py` e `backend/app/ferramentas/catalogo_preguicoso.py`
- `backend/app/conectores/servidores.py` e `backend/app/conectores/carregar.py`
- `backend/app/agentes/ancora.py` e `backend/app/agentes/montagem.py`
- `backend/app/agentes/middleware/revisor.py` e `backend/app/agentes/middleware/__init__.py`
- `backend/app/revisor/execucao.py`, só as linhas 46-72 e 356-359
- `backend/app/revisor/politica.py`, só as linhas 64-67 e 130-137
- `backend/app/sistema1/atalhos_equipe.py`
- `backend/workers/{conversa,canal,rotinas}.py`, só nas chamadas a `falar` do host
- testes: `tests/unitarios/test_gateway.py`, `tests/unitarios/test_gateway_varredura.py`, `tests/integracao/test_gateway.py` (novos), `test_rakazo_fase1.py`, `test_engrenagem_pedido.py`
- **Proibido:** `backend/app/computador/**`. O metadado de `computador_*` fica em `app/gateway/metadados.py`, e o Claude confirma num PR curto.

**Passos:**
1. **Criar o `gateway/`:**
   - `tipos.py`: `CartaoProprio(StrEnum)` com `NENHUM`, `SUBSTITUI` e `CONDICIONAL`; `MetaFerramenta` (frozen, slots) com `politica`, `cartao_proprio`, `meta_catalogo`, `somente_leitura` e `encerra`; `Chamada` com `chamada_id`, `origem`, `chamada_legada` e `cartoes_retomados`; `ResultadoFerramenta`, como no §4.1.
   - `catalogo.py`: `EntradaFerramenta`.
   - `metadados.py`: a tabela `METADADOS`.
   - `executar.py` e `ferramenta_langchain.py` (`montar_ferramenta`).
   - **Não criar outra `ContextoFerramenta`.** Usar a de `app/ferramentas/base.py:19`.
2. **Ordem dentro de `executar`:**
   1. Nome desconhecido devolve `negado`, sem exceção.
   2. Validar o esquema.
   3. Escopo: vazio por enquanto.
   4. Se a ferramenta é `meta_catalogo`, pular a política.
   5. Se é `sem_supervisao` e não `pode_sem_supervisao`, devolver `SEM_SUPERVISAO`.
   6. Se é `SUBSTITUI`, não abrir `Aprovacao`.
   7. Senão, chamar `conferir_acao(...)`.
   8. Executar e normalizar o resultado.
   9. Chamar `marcar_se_externo`.
   - `GraphBubbleUp`, `GraphInterrupt`, `CadeiaCancelada` e `CancelledError` **sobem sem conversão**. Nada de `except Exception` genérico. Não criar task nova, para não perder as ContextVar (`teclado_local.py:51,83`, `chamada_do_catalogo`).
3. **Caminho A:** `registro.py:184-239` passa a ser `[montar_ferramenta(entrada(n), ctx) ...]`. Saem o closure `executar` (219-229) e os dois `StructuredTool.from_function` (207 e 231). `registrar_efeito_de_teste` (199-205, `montagem.py:321-324`) vira uma entrada com política `CARTAO_FIXO` quando o modelo falso está ativo.
4. **Caminho B:** `catalogo_preguicoso.py:266-278` chama `gateway.executar(..., Chamada(origem="catalogo", chamada_id=<o sha1 de ancora.py:292-295>, chamada_legada=..., cartoes_retomados=...))` no lugar de `antes_de_executar` + `ainvoke`.
   - O gancho `antes` (`ancora.py:288-315`) some, e com ele a ContextoFerramenta de `ancora.py:268-286`.
   - `montar_catalogo` (367) recebe `ctx`, obrigatório. Os 3 `StructuredTool.from_function` de 424/431/438 passam a ser montados pelo gateway, com `meta_catalogo=True`. Buscar e carregar ganham também `somente_leitura=True`.
5. **Caminho C:** `embrulhar` (`servidores.py:160-193`) devolve uma `EntradaFerramenta`. A função interna mantém o `wait_for`, a limpeza de segredos e a cerca de 169-185, e é a **única** exceção da varredura para `.ainvoke`.
   - `ferramentas_dos_conectores(ctx, ...)` → `carregar_ferramentas(..., ctx)` → `embrulhar(..., ctx)`, com o `ctx` único de `montagem.py:306`.
   - Por enquanto, manter a heurística do nome (`politica.py:285-288`) e **não** passar a usar `readOnlyHint`.
6. **Caminhos D e E:** pelo caminho A.
   - `METADADOS`: `navegador_abrir`, `navegador_agir`, `navegador_acao`, `navegador_lote` e `navegador_pedir_senha` como `CONDICIONAL`. `computador_abrir_programa` e `computador_agir` como `CONDICIONAL`, em `gateway/metadados.py`.
   - `CONDICIONAL` **nunca** abre `Aprovacao` a mais.
   - A validação especial de `computador_agir` (`middleware/revisor.py:34-48`) sai, porque o gateway valida o esquema antes da política.
7. **Caminho F:** uma ContextoFerramenta do turno, montada uma vez em `montar_agente`, com uma fábrica em `montagem.py` que calcula `etapa_painel` como `middleware/__init__.py:45,159` faz. Usada em A, B, C e no middleware (hoje há 4 diferentes: `montagem.py:286`, `montagem.py:323`, `middleware/__init__.py:180` e `ancora.py:268`). `cartoes_retomados` chega pela `Chamada`.
8. **`MiddlewareRevisor`** (`middleware/revisor.py:26-65`) deixa de chamar `conferir_acao`. Só define `chamada_atual` (a ContextVar, movida de `revisor.py:19` para o gateway) a partir de `tool_call["id"]` e chama o handler.
9. **Passo 2:**
   - Apagar `CUIDAM_DO_PROPRIO_CARTAO`, `PREFIXOS_PROPRIOS` e `cuida_do_proprio_cartao` (`execucao.py:46-72`) e as linhas 356-357.
   - `criar_agente` e `propor_grupo` ficam como `SUBSTITUI`. As 6 meta-ferramentas `conectores_*` e `navegador_*_ferramenta(s)` ficam como `meta_catalogo`.
   - Tirar `conectores_executar_ferramenta` de `REVISADAS` (`politica.py:130-137`) e corrigir o comentário de `politica.py:64-67`.
   - `atencao.py:50-52` fica como está.
10. **Caminho G** (as chamadas do host): decisão abaixo. O que recomendo: `gateway.executar(..., Chamada(origem="host", chamada_id=f"host:..."))` em `sistema1/atalhos_equipe.py:96-102` e nos 6 `falar` (`middleware/conversa.py:140-158`; `workers/conversa.py:163`, `:414`, `:595`; `workers/canal.py:75`; `workers/rotinas.py:169`). Atenção: os dois middlewares são de dono Codex, mas `middleware/conversa.py` não está no lock acima e precisa ser acrescentado.

**Testes obrigatórios (do §4.3, os que cabem aqui):**
- **Ferramenta desconhecida negada:** status `negado`, 0 linhas em `aprovacoes`.
- **Política indisponível = nega**, na parte que cabe aqui: entrada sem `METADADOS` nem política explícita é negada. Mais um teste de tabela: todo nome de `ESQUEMAS | esquemas_das_proximas_fases()` (`registro.py:86`) tem entrada.
- **Teste de varredura** (`test_gateway_varredura.py`, no estilo de `test_saida_estruturada_estrita.py`). Falha se aparecer fora de `app/gateway/`:
  - `StructuredTool`, `@tool` ou subclasse de `BaseTool`;
  - `conferir_acao` (fora de `gateway/` e de `revisor/`);
  - `.ainvoke`/`.arun` em ferramenta, salvo a exceção do MCP;
  - `import_module(`;
  - import direto da função de uma ferramenta.
- **Complemento dinâmico** em `tests/integracao/test_gateway.py`: contar as chamadas a `gateway.executar` por ferramenta entregue ao `create_agent`, com ferramentas diretas, catálogo do navegador, catálogo enxuto e MCP com 5 e com 25 ferramentas.
- **`test_gateway_sem_cartao_extra`:** `buscar_web`, `ler_pagina`, `navegador_observar`, `navegador_buscar_ferramentas`, `navegador_carregar_ferramenta`, `conectores_buscar_ferramentas`, `mcp__x__list_items` (com 5 e com 25), `computador_observar` e `computador_abrir_programa` no alvo virtual. Resultado esperado: 0 linhas em `aprovacoes` e 0 chamadas a `chamar_modelo_revisor`.
- **Unitários:**
  - `SUBSTITUI` com `sem_supervisao` devolve `SEM_SUPERVISAO`;
  - `SUBSTITUI` supervisionado cria só o rascunho;
  - `GraphInterrupt` atravessa o gateway;
  - `ErroFerramenta` continua virando `"Erro: ..."`;
  - `return_direct` se mantém em `entregar`, `veredito`, `canal_transferir` e `canal_resultado` (`registro.py:242`).
- **Regressão:**
  - integração: `test_mcp_aprovacao.py` (8 casos, inclusive a rotina em :636), `test_navegador_worker.py`, `test_senha_segura_navegador.py`, `test_computador_pc.py`, `test_vela12_retomar.py`, `test_vela8_aprovacoes.py` e `test_ganchos_rotina.py`;
  - unitários: `test_rakazo_fase1.py` e `test_engrenagem_pedido.py` (passam a montar o catálogo com `ctx`);
  - ponta a ponta: os 7 arquivos de `tests/ponta_a_ponta/` (13 cenários).
- **Retomada:** cartão de uma ferramenta direta e de uma via catálogo, Permitir, depois `Command(resume)`. Tem de reencontrar o mesmo `aprovacao_id` e executar uma vez só.

**Como provar antes e depois:**
- Em `93bf076` a varredura **falha**, e cada violação aparece com arquivo:linha:
  - `StructuredTool.from_function` em `registro.py:207,231`, `servidores.py:187` e `catalogo_preguicoso.py:424,431,438`;
  - `conferir_acao` em `middleware/revisor.py:50` e `ancora.py:305`;
  - `falar` e `propor_grupo` chamados direto pelo host.
- No mesmo commit, `test_gateway_sem_cartao_extra` e a contagem de `aprovacao.pedida` no ponta a ponta **passam**. Gravar os números no `STATUS.md`. Depois do PR, os números têm de ser iguais.
- Ferramenta desconhecida: antes, `ValueError` na montagem (`registro.py:214-215`). Depois, `negado`.

**Riscos:**
- **Cartão a mais em leitura:**
  - sem `meta_catalogo`, `navegador_buscar_ferramentas` e `navegador_carregar_ferramenta` caem em REVISOR (`politica.py:281`);
  - `conectores_executar_ferramenta` em `REVISADAS` daria juiz duplo;
  - `criar_agente` está em `CARTAO_FIXO` (`politica.py:114`) e, sem `SUBSTITUI`, ganharia cartão duplo.
- **Mudar a fórmula da `chamada_id`** faz `_cartao_existente` (`execucao.py:163-178`) não achar o cartão na retomada.
- **Unificar a ContextoFerramenta** pode mudar o `etapa_painel` do catálogo e perder o `canal_id` no grupo. Testar "Permitir" num bot de grupo.
- **Prazo duplo:** o `MiddlewarePrazoFerramenta` de 120 s mais o `wait_for` do MCP. Não acrescentar um terceiro.
- **Na rotina,** a meta-ferramenta não pode ser barrada antes de olhar `meta_catalogo`, senão a rotina perde o MCP de leitura.

**Decisões pendentes:**
1. **Chamadas do host:** passar pelo gateway com `origem="host"` (recomendo) ou ficar numa allowlist documentada no próprio teste.
2. **Metadado de `computador_*`:** o Claude confirma `CONDICIONAL` no PR curto.

**Conflito com o PR1:** **conflita.** Os dois mexem em `revisor/execucao.py` (o PR1 em `conferir_acao`, 388-436, e o PR3 em 46-72 e 356-359), em `agentes/middleware/revisor.py` (o PR1, se mexer no juiz e na revisão, e o PR3 reescreve o arquivo) e em `revisor/politica.py`. **O PR3 começa depois do merge do PR1**, refeito sobre o `onda3`. Também conflita com o PR2 em `montagem.py`, então vai depois do PR2 (o PR2 é pequeno).

---

## PR4 — `feat/gateway-ledger` (§4.2 passos 5, 6, 7 e 10; migração 0028)

**Objetivo:**
- Um `acao_hash` canônico, calculado com os argumentos verdadeiros e o turno.
- O cartão é procurado pelo hash, com um índice único parcial para os pendentes.
- Uso único para toda ferramenta que não é LIVRE.
- O texto digitado no PC fica vinculado pelo hash.
- O ledger `invocacoes_ferramenta`.
- A migração `0028_gateway_ferramentas`, que inclui `politicas_ferramenta_mcp` no esquema do PR5.

**Arquivos permitidos (lock):**
- migração: `backend/migrations/versions/0028_gateway_ferramentas.py` (novo); `backend/app/modelos/tabelas.py` (`Aprovacao`, 416-432, mais as classes novas); `backend/app/modelos/enumeracoes.py`
- gateway: `backend/app/gateway/{hash_acao,executar,ledger}.py`
- `backend/app/ferramentas/base.py` (`turno_id`; o arquivo não está na tabela de donos, então registrar no `STATUS.md`)
- `backend/app/revisor/execucao.py`: linhas 163-205, 341-375 e 449-479
- os hosts que preenchem o `turno_id`: `backend/app/agentes/montagem.py` e `workers/*`, só na criação do contexto
- testes:
  - `tests/unitarios/test_hash_acao.py` (novo)
  - `tests/integracao/test_gateway.py`
  - `test_migracao.py`
  - `test_ancora_pecas.py`
  - `test_vela8_seguranca.py`
  - `test_seletor_modelo_permissao.py`
- **Proibido:** `app/computador/**`. Só importar `parece_senha` de `interface.py:256`.

**Passos (um commit cada):**
1. **Migração 0028** (revision `"0028"`, down_revision `"0027"`):
   - `aprovacoes.acao_hash varchar(64) NULL`, sem backfill;
   - índice comum `ix_aprovacoes_acao_hash (usuario_id, acao_hash)`;
   - índice único parcial `ux_aprovacoes_acao_hash_pendente ... WHERE status='pendente' AND acao_hash IS NOT NULL`;
   - tabela `invocacoes_ferramenta` (ver o mapa 3, item F) com `ux_invocacoes_chamada (usuario_id, turno_id, chamada_id)`, `ux_invocacoes_aprovacao (aprovacao_id) WHERE aprovacao_id IS NOT NULL`, `ix_invocacoes_acao_hash` e `ix_invocacoes_incertas WHERE efeito='incerto'`;
   - o enum `efeito_ferramenta`;
   - a tabela `politicas_ferramenta_mcp` **com o esquema do mapa 4**;
   - `downgrade` completo, inclusive `DROP TYPE`;
   - espelhar tudo em `tabelas.py`, com `__table_args__` e os mesmos nomes de índice, e criar `EfeitoFerramenta` em `enumeracoes.py`. `test_migracao.py:27-58` exige isso.
   - Seguir o modelo de índice parcial de `0026_bots_compartilhados.py:38-48`.
2. **`gateway/hash_acao.py`:** o `canonico()` recursivo é estrito:
   - texto em NFC; `1.0` vira `1`; NaN e tipo desconhecido dão erro;
   - o material leva `v`, `usuario`, `agente`, `conversa`, `turno`, `chamada`, `ferramenta` (o nome real) e `argumentos`;
   - os argumentos já vêm validados pelo esquema (`model_dump(mode="json")`) e normalizados por `_preparar_acao`, **antes** de `_sem_texto_digitado` (`execucao.py:128-146`).
3. **`ContextoFerramenta.turno_id`** (`base.py:19`): o etapa_id na cadeia, `uuid5(thread_proprio)` na conversa e o id da execução na rotina. **Nunca** `id_do_turno` sem `thread_proprio` (`middleware/passos.py:45-52`, que devolve `uuid4`). Se faltar `turno_id`, o gateway nega.
4. **`_cartao_existente`** (`execucao.py:163-178`): procurar por `usuario_id`, `agente_id` e `acao_hash`, com `ORDER BY criado_em DESC`. Cartão pendente e vencido vira `expirada` por um `UPDATE` condicional e devolve `NEGADO`, sem `interrupt` (hoje `execucao.py:441-442` chama `interrupt` mesmo vencido).
   - O fallback legado (372-375) fica limitado a `acao_hash IS NULL` e `id IN cartoes_retomados`, com um `# TODO` para remover depois de um deploy.
   - `_abrir_cartao` (181-205) faz `INSERT ... ON CONFLICT DO NOTHING` no índice parcial. Se não voltar linha, relê o cartão e **não** emite um segundo `AprovacaoPedida`.
   - `conferir_acao` passa a devolver uma `Decisao` com estrutura (`pode`, `motivo`, `aprovacao_id`, `via`, `acao_hash`), e o gateway faz a adaptação.
5. **Reserva:** substitui o bloco `if e_envio(acao)` de `execucao.py:449-479` e vai para o gateway.
   - `SELECT ... FOR UPDATE` exige `permitida`, o mesmo hash, o mesmo usuário e o mesmo agente. Depois, `INSERT` no ledger com `efeito='incerto'` e commit **antes** de executar.
   - Conflito no `ux_invocacoes_aprovacao` com outra chamada devolve "Esta aprovação já foi usada…".
   - LIVRE não grava nada.
   - `registrar_acao` continua só como auditoria.
   - "Revogada" = `NEGADA` com `decidida_em`. Sem `ALTER TYPE`.
6. **Regra do ledger:**
   - `ok` vira `confirmado`, com `id_externo` e `resultado`;
   - erro comprovadamente anterior ao efeito vira `nenhum`;
   - prazo, cancelamento ou exceção depois de começar ficam `incerto`;
   - repetição de um `confirmado` devolve o resultado gravado e não executa;
   - repetição de um `incerto` usa `reconciliar` do metadado ou abre o cartão "Não sei se isto já foi feito. Repetir?" (hash novo com `reexecucao`); só `idempotente=True` repete sozinha;
   - repetição de um `nenhum` pode rodar de novo e soma `tentativas`.
7. **Texto do PC (passo 6):** basta o hash com o texto real, e a máscara `[N caracteres]` continua no cartão. Mostrar o texto no cartão (o D2 do mapa 3) **contraria a decisão Cerca B1** e só entra com decisão registrada.

**Testes obrigatórios (§4.3):**
- **Argumentos alterados depois da aprovação exigem cartão novo**, inclusive `computador_agir` com outro texto do mesmo tamanho e a mesma `chamada_id`.
- **Cartão de outro usuário ou conversa é rejeitado.**
- **Cartão expirado é rejeitado:** status `expirada`, sem `interrupt`.
- **Aprovação revogada no meio.**
- **Retry do job não repete efeito confirmado:** a ferramenta falsa conta 0 chamadas a mais.
- **Efeito incerto não é repetido às cegas.**
- **`test_gateway_sem_cartao_extra`**, agora também com 0 linhas em `invocacoes_ferramenta`.
- **Os 13 cenários de ponta a ponta 20/20**, com a mesma contagem de `aprovacao.pedida` do G0. O `ON CONFLICT` não pode emitir evento duplicado.
- **Novos:**
  - `test_hash_acao.py`: ordem das chaves, NFC, `1` contra `1.0`, valor padrão omitido contra explícito, NaN e tipo desconhecido, `chamada_id` e `turno_id` diferentes;
  - duas tasks concorrentes com o mesmo hash geram uma linha pendente só;
  - "Recusar e propor de novo" continua funcionando;
  - com Docker: `upgrade head`, `downgrade 0027`, `upgrade head`.
- **Ajustar, com a justificativa no PR:**
  - `test_ancora_pecas.py:185-235`: a trava passa para o ledger;
  - `test_vela8_seguranca.py:99-110`: a máscara fica e entra uma asserção de hash;
  - `test_seletor_modelo_permissao.py:351`: a assinatura de `_cartao_existente` muda.

**Como provar antes e depois** (rodar os mesmos testes em `onda3`, antes do PR, e no ramo):
- **`computador_agir` com outro texto do mesmo tamanho e a mesma `chamada_id`:** antes, casa com o cartão aprovado e executa. Esse teste **falha antes**. Depois, abre cartão novo.
- **Cartão pendente e vencido:** antes, `interrupt`. Depois, `NEGADO`.
- **Ferramenta REVISOR que não é envio, aprovada uma vez e chamada de novo por retry:** antes, executa duas vezes. Depois, uma.

**Riscos:**
- Um `turno_id` não determinístico gera um hash novo a cada retomada.
- O hash nunca pode ser recalculado a partir do `acao` gravado: `pc_usuario_cartoes.vincular` (`pc_usuario_cartoes.py:139`) muda o JSONB depois de criado.
- Cartões de tipo próprio, que ficam sem hash: `navegador_worker.py:139,262`, `pc_usuario_cartoes.py:94` e `canais_empresa/sugestoes.py:350`. Só passam pela reserva se o metadado declarar `CONDICIONAL` ou `SUBSTITUI`; sem isso, nega.
- O ledger acrescenta um commit por chamada que não é LIVRE.
- Uma linha `incerto` deixada por uma queda gera mais cartões "Repetir?". Medir contra o G0.

**Conflito com o PR1:** **conflita** em `execucao.py` (`conferir_acao` inteira e o bloco de envio 449-479, que o PR1 provavelmente também toca). Depende do PR3, porque o gateway precisa existir.
- **Pode adiantar em paralelo ao PR3:** só o commit 1 (migração, `tabelas.py`, `enumeracoes.py`) e o 2 (`hash_acao.py` com testes, num ramo que cria `gateway/hash_acao.py` sem `__init__`). Nada disso toca arquivos do PR1 nem do PR3.
- **A 0028 tem lock exclusivo.**

---

## PR5 — `feat/mcp-politica` (§4.2 passos 8 e 9)

Proposta de divisão em três: **5a** (confiabilidade, só backend), **5b** (política, API e backend do Codex) e **5c** (interface do Claude).

### 5a — Codex: carga MCP confiável (passo 9)

**Arquivos permitidos:**
- `backend/app/conectores/{servidores,carregar,ferramenta}.py`
- `backend/app/agentes/{montagem,ancora}.py`
- `backend/workers/ancora.py`
- `backend/app/ferramentas/catalogo_preguicoso.py` (só `texto_indice`)
- `backend/pyproject.toml` e `backend/uv.lock`

**Passos:**
1. **Versão fixa:** `pyproject.toml:19` passa a `"langchain-mcp-adapters==0.3.2"`, e entra `"mcp==1.30.0"`, os dois iguais ao `uv.lock:1030,1294`. `uv lock --check` não pode mudar mais nada.
2. **Carga paralela** em `servidores.py:214-221`: `asyncio.gather` com `wait_for` de 8 s por servidor e `return_exceptions`. Devolve `CargaMCP(ferramentas, status por conector_id)`, com log e `sanitizar_erro`. Sai o `wait_for` global de `carregar.py:34-37`, que hoje zera o turno inteiro.
3. **Login OAuth vencido** (`conectores/ferramenta.py:85-86`) aparece como `indisponivel` ("Precisa conectar de novo").
4. **Indisponível visível:**
   - para o modelo: uma linha cercada no índice e no prompt, via `catalogo_dos_conectores` e `catalogo_enxuto` (`ancora.py:198-245`);
   - para a tela: o worker grava `conector:estado:{id}`, que hoje só é gravado por `api/conectores.py:176-180`.
5. **Sessão por servidor por turno:** `SessoesMCP` (AsyncExitStack) em `montar_e_rodar_agente`, aberta e fechada na mesma task, com uma reconexão na hora em que for preciso.
6. **`ServidorMCP`** ganha `conector_id`. As conexões passam a ser indexadas pelo id, o que resolve a colisão de slug em `servidores.py:216`.
7. **`workers/ancora.py:64`** (a compactação) passa `conectores=None` e não abre nenhum servidor.

### 5b — Codex: política por conector, API e backend (passo 8)

**Arquivos permitidos:**
- `backend/app/revisor/{politica,decisoes,execucao}.py`
- `backend/app/conectores/{carregar,servidores}.py`
- `backend/app/api/conectores.py`
- `backend/app/gateway/**`
- `backend/app/agentes/{ancora.py, middleware/revisor.py}`, só para tirar as leituras mortas de `somente_leitura` em `ancora.py:312` e `middleware/revisor.py:55`, se ainda existirem depois do PR3

**Passos:**
1. **`politica_mcp(linha | None) -> (Politica, pode_em_rotina)`,** com falha fechada:
   - sem linha → `revisor`;
   - `leitura` → LIVRE;
   - `liberada_em_rotina` → LIVRE e pode rodar em rotina;
   - `precisa_de_voce` → `CARTAO_FIXO`.
2. **Tirar a heurística do nome nos caminhos `mcp__*`:**
   - `politica.py:285-288` e `politica.py:295-296`;
   - `carregar.py:41-42`;
   - `decisoes.py:289`, que oferece "Sempre permitir" pelo nome.
   - O nome e o `readOnlyHint` viram só `sugestao`.
   - A política é carregada uma vez por turno, pelo `(conector_id, nome_original)` do metadata.
   - Erro ao ler a política = **nega**. É o caso "política indisponível" do §4.3.
3. **`assinatura`:** sha256 da descrição, do inputSchema e das anotações. Se a assinatura mudar, a ferramenta volta a `revisor` com `confirmada_pelo_usuario=false`.
4. **API** (registrar o contrato no `STATUS.md` antes do 5c):
   - `GET /v1/conectores/{id}/ferramentas`: sem rede;
   - `POST /v1/conectores/{id}/ferramentas/atualizar`;
   - `PUT /v1/conectores/{id}/ferramentas/{ferramenta}` com `{politica, assinatura, confirmar_escrita?}`; responde 404, 409 se a assinatura estiver velha, 422 para escrita em rotina sem `confirmar_escrita`;
   - `POST /{id}/testar` (`api/conectores.py:154`) faz o upsert;
   - `ConectorSaida` (47-56) ganha `n_sem_classificacao`, `verificado_em` e o estado `indisponivel`.

### 5c — Claude: interface (dono `app/src/components/settings/**`)

**Arquivos permitidos:**
- `app/src/state/pecas.ts`: a interface `Conector` (linha 48) e as 3 funções novas
- `app/src/components/settings/SecoesPecas.tsx`: `SecaoConectores`, 125-160
- `app/src/components/settings/__tests__/pecas.test.tsx`

**O que fazer:**
- Botão "Ferramentas" em cada conector, abrindo uma lista inline com `<select>` no padrão de :104, e as opções Ainda não revisada / Leitura / Precisa de você / Liberada em rotina.
- Confirmação antes de liberar uma ferramenta de escrita em rotina.
- Um 409 recarrega a lista.
- O `<small>` de :152 ganha "Fora do ar agora" e "N ferramenta(s) sem revisão".
- Sem CSS novo. Textos sem "agente", "projeto", "canal" ou "publicar".

### Testes obrigatórios (§4.3 e os do próprio PR)

**5a:**
- Três servidores falsos: um lento (30 s), um quebrado e um ok. As ferramentas do ok chegam em menos de 9 s, e os outros dois aparecem como `indisponivel`, sem segredo no erro.
- Login OAuth vencido aparece como `indisponivel`.
- O índice e o prompt trazem a linha "fora do ar".
- O worker grava o estado no Redis.
- Com `tests/integracao/auxiliares/servidor_mcp.py` contando: 5 chamadas no mesmo turno dão 1 `initialize` por servidor (hoje dão 6).
- A compactação não abre conexão.

**5b:**
- **Política indisponível = nega** (§4.3).
- `mcp__x__get_and_wipe`, sem linha de política, não roda em rotina.
- `readOnlyHint=True` não libera nada.
- Uma assinatura mudada rebaixa a ferramenta.
- `precisa_de_voce` abre cartão mesmo com o juiz dizendo PERMITIR.
- Uma ferramenta confirmada como `leitura` dá 0 linhas em `aprovacoes`. É a parte "MCP já classificado como leitura" do `test_gateway_sem_cartao_extra`.
- API: GET sem rede; 409, 422 e 404; DELETE do conector em CASCADE.
- `test_mcp_aprovacao.py` ampliado.

**5c:** `pecas.test.tsx` (abrir a lista, trocar o select chama PUT com a assinatura, tratar o 409, mostrar "Fora do ar agora"); `npm run build && npx oxlint && npm test`; `npm run test:visual` sem diferença fora do bloco expandido.

### Como provar antes e depois

- **Rotina com `mcp__x__get_and_wipe`:** em `93bf076` entra pelo nome, por `carregar.py:41-42` e `politica.py:295-296`. Esse teste **falha antes** e passa depois.
- **Servidor lento junto com um ok:** antes, o turno recebe `[]` (`carregar.py:38-40`). Depois, recebe as ferramentas do ok.
- **Contagem de `initialize`:** 6 antes, 1 depois.

### Riscos

- **Regressão de uso (decisão do Heitor):** com o padrão `revisor`, os `get_*` e `list_*` do MCP passam pelo juiz na conversa, e **as rotinas com MCP param** até o usuário confirmar. A 0028 não deve deixar nada já confirmado. Avisar no app.
- **A sessão longa** precisa de reconexão. Abrir e fechar a sessão em tasks diferentes dá o erro de cancel scope do anyio.
- **Até 10 servidores em paralelo por worker.** Considerar um semáforo.
- **Fixar `mcp` e o adaptador** pode conflitar com `langchain-core`.
- **`test_rakazo_fase3.py` e `test_conectores_oauth.py`** mudam de comportamento.

### Conflitos e paralelismo

- **5b conflita com o PR1** em `decisoes.py` (o PR1 mexe em 301-320 e o 5b em 289) e em `politica.py`. Conflita também com o PR3 (`politica.py`, `carregar.py`, `servidores.py`, `ancora.py`) e depende do PR4 (a tabela vem da 0028). Vai por último.
- **5a não toca `revisor/**`,** então não conflita com o PR1. Mas conflita com o PR3 em `servidores.py`, `carregar.py`, `ancora.py` e `montagem.py`. Pode ir logo depois do PR3, em paralelo ao PR4, se o PR4 não mexer em `montagem.py` ao mesmo tempo. O `turno_id` do PR4 toca `montagem.py`: combinar o lock.
- **O pin de versão** (passo 1 do 5a) pode ir a qualquer momento, até num PR próprio e minúsculo.
- **5c não conflita com nada do backend.** Pode começar assim que o contrato da API estiver no `STATUS.md`, com o cliente simulado (mock) nos testes do app. A ligação real com a API depende do 5b.

---

## Conflitos de arquivo e ordem de execução

| Arquivo | PR1 | PR2 | PR3 | PR4 | PR5 |
|---|---|---|---|---|---|
| `revisor/execucao.py` | sim (`conferir_acao`, 388-436) | | sim (46-72, 356-359) | sim (163-205, 341-375, 449-479) | 5b |
| `revisor/decisoes.py` | sim (301-320) | | | | 5b (289) |
| `revisor/politica.py` | provável | | sim (64-67, 130-137) | | 5b |
| `agentes/middleware/revisor.py` | sim | | reescreve | | 5b |
| `agentes/montagem.py` | | sim | sim | sim (`turno_id`) | 5a |
| `agentes/ancora.py` | | | sim | | 5a, 5b |
| `conectores/{servidores,carregar}.py` | | | sim | | 5a, 5b |
| `api/agentes.py`, `permissoes.py`, `cerca.py` | | sim | | | |
| `migrations/0028`, `modelos/*` | | | | sim (lock) | (já na 0028) |
| `app/src/**` | | | | | 5c |

Na tabela, **sim** marca que o PR mexe no arquivo, e **provável** marca o que se deduz pelo escopo do PR1. Nas colunas do PR5, as células dizem qual parte (5a, 5b ou 5c) mexe ali.

**Ordem:**
1. **Agora, em paralelo:** PR1, PR2 e o 5c (interface só com o contrato), mais o commit de migração e `hash_acao` do PR4, se a 0028 e o esquema de políticas estiverem fechados.
2. **Depois do PR1 e do PR2:** PR3.
3. **Depois do PR3:** o resto do PR4 e o 5a. Coordenar o lock de `montagem.py`, que os dois tocam.
4. **Depois do PR4:** o 5b, e então liga-se o 5c.
5. **Em qualquer momento:** o PR curto do Claude com o metadado de `computador_*`, em `gateway/metadados.py` ou num arquivo que o Claude escolher. Tem de sair antes do G1.

---

## O que falta para o G1

1. **Decisões do Heitor:**
   - PR2: opção A ou B (navegador em todo bot novo);
   - PR3: chamadas do host pelo gateway ou numa allowlist;
   - PR4: texto do PC só pelo hash ou visível no cartão (mexe na Cerca B1);
   - PR5: rotinas com MCP param até a confirmação.
2. **No `STATUS.md`, antes do PR4:** o esquema final de `politicas_ferramenta_mcp` (o do mapa 4) e o contrato da API de políticas.
3. **PR curto do Claude:** o metadado de `computador_*` (`CONDICIONAL` e os campos de texto digitado) e o contrato do gateway para o PC, antes de a Fase 3 mudar as ações.
4. **`tests/integracao/test_gateway.py` completo** com os 12 itens do §4.3. Hoje o arquivo não existe.
5. **Medição:** a varredura verde; `test_gateway_sem_cartao_extra` verde; os 13 cenários (7 arquivos em `tests/ponta_a_ponta/`) 20/20 com 0 pulados; a contagem de `aprovacao.pedida` igual à do G0, já que os números do G0 estão no `STATUS.md`.
6. **Ainda aberto do G0, que pode sujar o 20×:** a instabilidade de `test_navegador_worker::test_dominio_novo_em_perfil_logado_pausa_aprova_e_navega` (`fix/navegador-worker-instavel`).