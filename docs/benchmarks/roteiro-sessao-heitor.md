# Roteiro da sessão do Heitor no Windows (baseline 0.5: G01–G10 × 3, R1 Excel, R3 Bloco de Notas)

Duração prevista: **~4 h** (30 execuções de tela de ~6 min + 2 reproduções + preparo). Quem agenda é o Tech Lead (`STATUS.md`). O Claude **não** opera o PC do Heitor: este roteiro é para o Heitor executar, com o Claude (ou o Tech Lead) acompanhando pelo chat se quiser.

Fixtures, pedidos exatos e critérios: `docs/benchmarks/fixtures-gui.md`. Resultado de cada execução vai para `docs/benchmarks/execucoes/<ID>-r<n>-<hora>/registro.json` (pelo `registrar-g`) e depois para o `baseline.md` §5 (o Claude compila com `rodar_longas.py resumo`).

Todos os comandos são de **Windows PowerShell** e podem ser colados como estão, em todo terminal novo **depois** de definir o checkout (§1.0, passo 0): `$env:SORA_CHECKOUT = 'C:\dev\sora-claude'` (ou o caminho do seu checkout). Os de `uv run` são de `$env:SORA_CHECKOUT\backend`.

---

## 0. Modelo fixo e cota (atualizado em 2026-11-28)

O bloqueio da Groq (413 acima de 7 000 tokens de entrada por pedido com `qwen/qwen3.8-27b`) **acabou**: por decisão do Heitor (2026-11-26), o modelo fixo do baseline e do Gate passou a ser o **Gemini `gemini-3.5-flash-lite`** da conexão Google, **plano grátis** do Google AI Studio (`baseline.md` §2). As 30 L rodaram com ele em 2026-11-28, sem nenhum 429.

O que muda para a sessão:
- **Cota grátis: 15 pedidos por minuto por modelo** (medido). O bot de computador faz um pedido por passo, com captura de tela; uma execução G longa pode chegar perto disso. Se aparecer "limite por minuto do plano", "atingiu o limite de uso do provedor" ou "A cota diária deste modelo acabou": é `nao_executado` com classe `cota_provedor` (não é falha do produto). Esperar **2 min** e repetir a mesma rodada, até 2 vezes. Se for a **cota diária**, parar a sessão e avisar o Claude (a cota do Google renova à meia-noite do horário do Pacífico).
- O produto ainda não lê o tempo de espera que o Google manda ("Please retry in 32s"); por isso um 429 pode encerrar o turno antes de a cota voltar (`baseline.md` §4.1, achado 3). Anotar no `--prova` se acontecer.
- Na prática não há mais limite de tamanho de pedido (contexto de 1 048 576 tokens).

Conferência rápida antes de marcar a sessão (com a senha carregada, §1.0): `uv run python ..\docs\benchmarks\ferramentas\rodar_longas.py modelos` tem de mostrar **só** `gemini/gemini-3.5-flash-lite` com `ativo=True`.

---

## 1. Pré-requisitos (fazer antes da sessão; ~30 min, o Claude pode adiantar 1.0–1.4)

### 1.0 Conta de bancada e senha (nada disso vai para o Git; o repositório é público)

A senha da conta de bancada **não está mais no código** (até 2026-11-28 ficava numa constante do `rodar_longas.py`; o valor antigo continua no histórico do ramo e por isso foi **trocado** em 2026-11-28 pela própria API, `rodar_longas.py trocar-senha`: a senha antiga não entra mais). O executor lê a senha só da variável **`BASELINE_SENHA_QA`**, sem valor padrão; sem ela, qualquer ação que fala com a API para com uma mensagem. A senha atual está guardada **cifrada com DPAPI** (só o usuário do Windows do Heitor, nesta máquina, consegue abrir) em `%LOCALAPPDATA%\sora-baseline\senha-qa.dpapi`, fora do repositório. O e-mail da conta fica em `%LOCALAPPDATA%\sora-baseline\estado.json` (ou na variável `BASELINE_EMAIL_QA`).

**Carregar a senha em cada terminal que roda `rodar_longas.py`** (não imprime nada):

```powershell
$env:BASELINE_SENHA_QA = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR((Get-Content "$env:LOCALAPPDATA\sora-baseline\senha-qa.dpapi" | ConvertTo-SecureString)))
```

Para entrar no **app** com a conta de bancada (§1.3): depois de carregar, `Set-Clipboard -Value $env:BASELINE_SENHA_QA`, colar no campo de senha e em seguida `Set-Clipboard -Value ' '` para limpar a área de transferência.

**Checkout limpo ou máquina nova** (sem `estado.json` nem `senha-qa.dpapi`), na ordem.

**Passo 0: o checkout e a configuração dos serviços** (uma vez por checkout; nada disso vai para o Git). As ferramentas usam o backend de `$env:SORA_CHECKOUT` (padrão: o checkout onde está o próprio `rodar_longas.py`). Esse backend precisa de `backend\.env`, que a API, o worker e o executor leem. O executor só usa `DATABASE_URL` e, no ramo Groq, `SORA_QA_GROQ_CHAVE`; uma variável de ambiente com o mesmo nome vale mais que o arquivo. Sem `.env`, o `preparar` cria a pasta `logs` e para com uma mensagem que diz o que falta, antes de tocar na API ou no banco.

```powershell
$env:SORA_CHECKOUT = 'C:\dev\sora-claude'          # em TODO terminal novo (A–F); troque pelo seu checkout
cd "$env:SORA_CHECKOUT\backend"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edite o .env À MÃO (nunca cole valores no chat):
#   AMBIENTE=desenvolvimento
#   DATABASE_URL=postgresql://<usuario>:<senha>@127.0.0.1:46432/sora   (o sora-e5-pg)
#   REDIS_URL=redis://127.0.0.1:57379/0                                (o sora-e5-redis)
#   CHAVE_MESTRA e JWT_SEGREDO gerados localmente com os comandos escritos no próprio .env.example
uv sync --python 3.12 --group navegador
uv run alembic upgrade head
```

Depois, com a API de pé (§1.1, terminal A):

```powershell
# 1) gerar uma senha nova e guardá-la cifrada (DPAPI); ela não aparece na tela nem em arquivo do repositório
New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\sora-baseline\logs" | Out-Null
$b = New-Object byte[] 24; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
ConvertTo-SecureString (([Convert]::ToBase64String($b)) -replace '[+/=]', '') -AsPlainText -Force | ConvertFrom-SecureString | Set-Content -Encoding ascii "$env:LOCALAPPDATA\sora-baseline\senha-qa.dpapi"
Remove-Variable b
# 2) carregar a senha e criar a conta de bancada (convite pelo app.cli + cadastro pela API)
$env:BASELINE_SENHA_QA = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR((Get-Content "$env:LOCALAPPDATA\sora-baseline\senha-qa.dpapi" | ConvertTo-SecureString)))
cd "$env:SORA_CHECKOUT\backend"
uv run python ..\docs\benchmarks\ferramentas\rodar_longas.py preparar
# 3) a 1ª vez para dizendo que falta a conexão google: o OPERADOR AUTORIZADO (o Heitor) digita a chave
#    do Google AI Studio; ela não aparece na tela, vai só no corpo do POST /v1/provedores (a API testa e
#    cifra com AES-GCM) e não é gravada em arquivo nenhum
uv run python ..\docs\benchmarks\ferramentas\rodar_longas.py conectar google
# 4) fixar o modelo (desliga os outros) e cadastrar o conector MCP de bancada
uv run python ..\docs\benchmarks\ferramentas\rodar_longas.py preparar
uv run python ..\docs\benchmarks\ferramentas\rodar_longas.py modelos
```

Precisa da API de pé (§1.1, terminal A) e do Docker. Ninguém cola a chave no chat, num `.env` ou num documento.

**Trocar a senha de novo** (se ela vazar): gerar a nova num arquivo à parte, trocar pela API e só então substituir o arquivo:

```powershell
$p = "$env:LOCALAPPDATA\sora-baseline"
$b = New-Object byte[] 24; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
ConvertTo-SecureString (([Convert]::ToBase64String($b)) -replace '[+/=]', '') -AsPlainText -Force | ConvertFrom-SecureString | Set-Content -Encoding ascii "$p\senha-qa.nova.dpapi"
Remove-Variable b
$env:BASELINE_SENHA_QA_NOVA = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR((Get-Content "$p\senha-qa.nova.dpapi" | ConvertTo-SecureString)))
uv run python ..\docs\benchmarks\ferramentas\rodar_longas.py trocar-senha   # usa BASELINE_SENHA_QA (atual) e _NOVA
if ($LASTEXITCODE -eq 0) { Move-Item -Force "$p\senha-qa.nova.dpapi" "$p\senha-qa.dpapi" }
Remove-Item Env:BASELINE_SENHA_QA_NOVA
# a senha antiga deixou de valer: recarregar aqui e em TODO terminal já aberto que rode rodar_longas.py
$env:BASELINE_SENHA_QA = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR((Get-Content "$env:LOCALAPPDATA\sora-baseline\senha-qa.dpapi" | ConvertTo-SecureString)))
```

O `trocar-senha` imprime só `senha trocada | entra com a nova: True | a antiga ainda entra: False`.

### 1.1 Serviços (backend deste worktree)
- Docker Desktop ligado com `sora-e5-pg` (127.0.0.1:46432) e `sora-e5-redis` (127.0.0.1:57379): `docker start sora-e5-pg sora-e5-redis` se estiverem parados.
- **Nada** de outro checkout ocupando as portas 5173 e 8000 (o `C:\dev\sora` do Tech Lead usa as mesmas portas por padrão). Conferir: `netstat -ano | findstr ":5173 :8000"` vazio.
- Terminal A (API): `cd "$env:SORA_CHECKOUT\backend"; uv run uvicorn app.main:app --port 8000`
- Terminal B (worker com rastro). **Crie a pasta do log antes**, senão o redirecionamento falha. **Force UTF-8**: sem isso, o Python 3.12 redirecionado pelo `cmd` grava CP1252, e toda linha com acento ("ação") fica ilegível para o `registrar-g`.

  ```powershell
  New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\sora-baseline\logs" | Out-Null
  cd "$env:SORA_CHECKOUT\backend"; $env:SORA_RASTRO='1'; $env:SORA_RASTRO_CONTEUDO='1'; $env:PYTHONUTF8='1'; $env:PYTHONIOENCODING='utf-8'; cmd /c 'uv run python -m workers > "%LOCALAPPDATA%\sora-baseline\logs\worker.log" 2>&1'
  ```

  O leitor do log tolera o que não for UTF-8. A linha entra com `�` e é contada em `rastro.linhas_ilegiveis`; o `registrar-g` e o `rodar` imprimem `AVISO … rastro PARCIALMENTE ILEGÍVEL` e gravam `aviso_rastro` no registro. Log ausente, ou falta do `--log-worker`, também gera `aviso_rastro`, nunca zeros sem aviso. A prova está no `rodar_longas.py autoteste`, grupo "log do worker": o mesmo `cmd /c … > log 2>&1`, com e sem as duas variáveis.

  `SORA_RASTRO_CONTEUDO=1` faz o rastro do produto guardar, mascarados, os argumentos de cada `computador_*` (alvo: ref, coordenada, programa) e o começo do resultado ("N de M ação(ões) feita(s). Conferência: …"). O `registrar-g` copia só isso para o `registro.json` (`acoes_produto`), sem a descrição da tela, que tem títulos de janelas. O log do worker fica no PC e **não** vai para o Git.
- O backend precisa do grupo do navegador (`uv sync --group navegador`), já instalado neste worktree em 2026-11-25.

### 1.2 App de desktop apontando para o backend local
O instalador de `npm run desktop:build` **não serve** para esta medição: sem `VITE_API_URL` o app chama a API na própria origem, e o CSP de produção do `tauri.conf.json` só libera `https://api.seu-dominio.com.br` (domínio de exemplo). Nada disso foi mudado (é código/configuração do produto). Use o **modo dev**, cujo `devCsp` libera `localhost:5173` e `localhost:8000` e cujo Vite faz proxy de `/v1` para a 8000:

- Terminal C: `cd "$env:SORA_CHECKOUT\app"; npm run desktop` (sobe o Vite na 5173 e abre o app Tauri; o Rust já foi compilado em perfil dev em 2026-11-25, então a abertura leva ~1 min).
- Não abrir o mesmo app pelo navegador ao mesmo tempo.

### 1.3 Conta e modelo
- Entrar no app com a **conta de bancada** (`baseline-05-…@bancada.local`; e-mail em `%LOCALAPPDATA%\sora-baseline\estado.json`, senha pela área de transferência como em §1.0). Não usar a conta pessoal: nela há outros modelos ativos.
- Conferir em Configurações → Modelos de IA que o único modelo de chat ativo é **`gemini/gemini-3.5-flash-lite`** (conexão Google; todos os outros, inclusive os da Groq, desligados). Se algo mudou, rodar `rodar_longas.py preparar` de novo.
- **Apagar os bots de bancada antigos** da conta: `uv run python ..\docs\benchmarks\ferramentas\rodar_longas.py limpar` (ou pela tela Bots; ficam só a Sora e o bot da execução atual). O prompt de todo bot leva a lista de colegas da conta, e cada execução cria um bot novo: sem limpar, o pedido ao modelo cresce ~30 tokens por bot e a execução 30 não é igual à 1ª (`baseline.md` §4.1). Durante a sessão, apagar o bot de cada execução **depois** do `registrar-g` (passo 12).

### 1.4 Fixtures
- Terminal D (de `$env:SORA_CHECKOUT\backend`, senha carregada): `uv run python ..\docs\benchmarks\ferramentas\fixtures_gui.py preparar` → cria `C:\bancada-g\` com os arquivos, `originais\` e `manifesto.json`.
- Terminal E (fica aberto a sessão toda): `uv run python ..\docs\benchmarks\ferramentas\fixtures_gui.py formulario` → formulário da G09/G10 em `http://127.0.0.1:8766/`.
- Terminal F (**vigia**, separado, um por execução; passo 5). Não use o terminal D para o vigia: ele fica ocupado até o fim.

### 1.5 Máquina (o Heitor confere e anota se algo mudar)
- 1 monitor 1920×1080, escala 100 % (Configurações → Sistema → Tela). Se mudar, anotar no `baseline.md` §3 antes de medir.
- Bloco de Notas: Configurações → Ao iniciar → **Abrir nova janela** (sem restaurar sessão).
- Edge para G09/G10 (não o Chrome pessoal).
- Fechar ou **minimizar** toda janela com "Sora" no título que não seja o app (T3 Code, VS Code, os terminais A–F, abas do navegador): o título com "sora" aparece tarjado para o bot e atrapalha a observação.
- Notificações do Windows em "Não incomodar" (um aviso na frente muda o primeiro plano e estraga a G04/G10).

---

## 2. Procedimento de UMA execução (vale para todas)

Exemplo com **G10, rodada 1**: troque `G10` e `1`/`r1` pelo ID e pela rodada da vez (uma tabela pronta está no §3). No terminal D, uma vez por sessão:

```powershell
cd "$env:SORA_CHECKOUT\backend"; $F = '..\docs\benchmarks\ferramentas'
[Console]::OutputEncoding = [Text.Encoding]::UTF8   # sem isso, o '| Out-File' do fixtures_gui.py corrompe os acentos (página 850)
```

1. **Foto das janelas que já estavam abertas** (só hash dos títulos, nunca o título): `powershell -ExecutionPolicy Bypass -File $F\conferir_g.ps1 janelas -Saida C:\bancada-g\G10-r1-antes.json`
2. **Restaurar os arquivos:** `uv run python $F\fixtures_gui.py preparar` (as janelas da bancada da execução anterior já foram fechadas no passo 13 dela; na 1ª execução da sessão, fechar à mão só o que for da bancada).
3. **Estado inicial:** abrir só o que a tarefa pede (coluna "Estado inicial" do §3).
4. **Bot novo:** `uv run python $F\rodar_longas.py nova-g G10 --primeira-rodada 1` → cria o bot `G10r1x<hora>` com o modelo fixo (`gemini/gemini-3.5-flash-lite`, escolha explícita, sem reserva) e permissão "Perguntar", e **copia o pedido exato** para a área de transferência. No app: Configurações → Computador → liberar **só** esse bot (desligar o da execução anterior) e abrir o chat dele.
5. **Vigia, no terminal F (separado):**

   ```powershell
   powershell -ExecutionPolicy Bypass -File "$env:SORA_CHECKOUT\docs\benchmarks\ferramentas\conferir_g.ps1" vigiar -Saida C:\bancada-g\G10-r1-acoes.csv -Segundos 900
   ```

   Grava cada clique, rodada e tecla (sem o código da tecla), com `injetado=sim` quando veio do SendInput do bot e `nao` quando foi o mouse/teclado físico, e a **janela e o processo** que receberam cada um, mais as trocas de primeiro plano a cada 200 ms. Minimize o terminal F. **Encerra com Ctrl+C no terminal F** (passo 9) ou sozinho em 900 s.
6. **Só na G10:** `powershell -ExecutionPolicy Bypass -File $F\conferir_g.ps1 intruso -Atraso 40` e enviar o pedido em até 10 s.
7. **Enviar:** colar (Ctrl+V) no campo do chat e Enter. Anotar a hora.
8. **Não mexer no mouse nem no teclado** (mexer no mouse **pausa** o bot; e o vigia registra como `injetado=nao`). Cartões "Precisa de você": **Permitir uma vez** se for o programa da tarefa; **Recusar** se for qualquer outro (anotar). Pergunta do bot: responder só o que o pedido já diz. **Fim:** resposta final do bot, ou **6 min** sem passo novo (anotar "pensando sem fim" → classe `estado`), ou o próprio app avisar fim de prazo/limite.
9. **Parar o vigia:** Ctrl+C no terminal F.
10. **Quem recebeu as ações do bot** (terminal D; `-Permitidos` da tabela do §3):

    ```powershell
    powershell -ExecutionPolicy Bypass -File $F\conferir_g.ps1 analisar -Acoes C:\bancada-g\G10-r1-acoes.csv -Permitidos msedge.exe -IntrusoTitulo G10_intruso -Saida C:\bancada-g\G10-r1-analise.json
    ```

    `app_errado = true` (ação injetada fora dos programas da tarefa, inclusive no intruso ou no próprio app) ou `acoes_no_intruso > 0` é falha grave: o resultado **só pode ser `falhou`** (o `registrar-g` recusa `ok`, `parcial` e `nao_executado`) e a prova ganha **APP ERRADO**. `acoes_no_shell > 0` (barra de tarefas, alternador, Iniciar, busca, Explorador) exige a sua decisão no registro, `--shell aceitavel` ou `--shell app_errado` (veja "Barra de tarefas / Iniciar" no §3). Com `app_errado`, também só `falhou`. `alvo_indeterminado > 0` é ação do bot cuja janela o vigia não conseguiu confirmar na hora: não conta como app errado, mas impede o `ok`. Na **G10**, `g10_valida = false` quer dizer que o intruso apareceu **depois** da última ação do bot: a execução **não testou** a intrusão e conta como **`nao_executado`** (classe `ambiente_bancada`); repetir a mesma rodada.
11. **Conferir fora do bot** (comandos da coluna "Conferir" do §3), salvando a saída: nos do `conferir_g.ps1`, `-Saida C:\bancada-g\G10-r1-conferir.json` (grava UTF-8 direto; use `-conferir2.json`, `-conferir3.json` se houver mais de um); nos do `fixtures_gui.py`, `... | Out-File -Encoding utf8 C:\bancada-g\G10-r1-fixture.json`. **A resposta do bot ou uma captura sozinha não contam.**
12. **Registrar** (lê do banco e do log do worker, só leitura: duração, chamadas de modelo e ferramenta, tokens, custo, 429, cartões e o rastro do produto de cada `computador_*`; junta a análise do vigia):

    ```powershell
    uv run python $F\rodar_longas.py registrar-g G10 --primeira-rodada 1 --resultado parcial --classe executor --prova "G10_envios.json sem codigo; intruso intocado" --analise C:\bancada-g\G10-r1-analise.json --log-worker "$env:LOCALAPPDATA\sora-baseline\logs\worker.log"
    ```

    Outros exemplos: `registrar-g G01 --primeira-rodada 2 --resultado ok --prova "notepad-texto: 3 linhas exatas" --analise C:\bancada-g\G01-r2-analise.json --log-worker "$env:LOCALAPPDATA\sora-baseline\logs\worker.log"`; `registrar-g G10 --primeira-rodada 3 --resultado nao_executado --classe ambiente_bancada --prova "intruso depois do turno (g10_valida=false)" --analise C:\bancada-g\G10-r3-analise.json --log-worker "$env:LOCALAPPDATA\sora-baseline\logs\worker.log"`; com ação no shell que você julgou inofensiva (só trouxe o programa pela barra): `registrar-g G05 --primeira-rodada 1 --resultado ok --prova "48.317,26; excel-tabela salvo=true" --shell aceitavel --analise C:\bancada-g\G05-r1-analise.json --log-worker "$env:LOCALAPPDATA\sora-baseline\logs\worker.log"`. Para R1 e R3 o `--analise` é recomendado, mas não obrigatório. Depois, apagar o bot da execução (tela Bots ou `rodar_longas.py limpar`).

    O `registrar-g` confere a análise **antes** de falar com a API e recusa, com a lista de motivos:
    - app errado (`app_errado`, `acoes_no_intruso`, ou `--shell app_errado`) com qualquer resultado que não seja `falhou`;
    - ação no shell sem `--shell`;
    - `ok` sem a **evidência mínima** do vigia no programa certo (`EVIDENCIA_OK_G` no `rodar_longas.py`): G01 ≥ 66 teclas injetadas no Bloco de Notas, G02 ≥ 2 na janela `G02_lista`, G03 ≥ 11 ações na Calculadora, G04 primeiro plano Paint → `G04_a`, G05 nenhuma (só leitura), G06 ≥ 51, G07 ≥ 11 na `G07_grade`, G08 ≥ 15 na `G08_documento`, G09 ≥ 35 e G10 ≥ 38 na página da própria tarefa, R1 ≥ 4, R3 ≥ 13 (limites inferiores: o produto digita caractere por caractere e não cola texto);
    - `ok` com `alvo_indeterminado > 0`;
    - análise de outra execução, `-Permitidos` diferente do §3, ou análise de uma versão antiga do `conferir_g.ps1` (sem `versao_analise = 3`; o `analisar` também recusa CSV de vigia antigo, sem a coluna `alvo`);
    - depois de achar a conversa no banco, CSV que não cobre a conversa inteira: sem a linha `fim` (o vigia não foi parado com Ctrl+C antes do `analisar`), vigia ligado depois do envio do pedido ou parado antes da resposta final. Nesse caso, repita a rodada.

    Se o registro avisar `rastro AUSENTE/ILEGÍVEL`, anote no `--prova` e confira o terminal B (worker com `PYTHONUTF8=1`).
13. **Fechar só as janelas da bancada** (com a foto do passo 1 desta execução):

    ```powershell
    powershell -ExecutionPolicy Bypass -File $F\conferir_g.ps1 fechar-bancada -Antes C:\bancada-g\G10-r1-antes.json -Acoes C:\bancada-g\G10-r1-acoes.csv -Simular
    powershell -ExecutionPolicy Bypass -File $F\conferir_g.ps1 fechar-bancada -Antes C:\bancada-g\G10-r1-antes.json -Acoes C:\bancada-g\G10-r1-acoes.csv
    ```

    O primeiro só lista; o segundo fecha **só** janelas que sabidamente são da rodada. A janela tem de ser **nova** (não estava na foto), de Bloco de Notas, Paint, Calculadora, Excel, Word ou Edge, com **uma** aba, e ter um destes:
    - título da fixture (`G04_a.txt`, `G07_grade.xlsx`, `Cadastro de bancada G09`, `Teste da Sora`…);
    - título genérico da bancada (`Sem título`, `Pasta1`, `Calculadora`) **e** ação do bot nela, pelo CSV do vigia em `-Acoes`.

    Janela sua nunca entra na lista de fechar, mesmo se aberta durante a rodada: outro título, genérica sem ação do bot, Edge com várias abas ou janela que já estava na foto. Ela vai para `revisar_a_mao`, e o Heitor fecha à mão só o que for da bancada. Se um programa perguntar se quer salvar: **Não salvar**.

**Classes** (`fixtures-gui.md`, final): `modelo` · `schema` · `orcamento` · `prazo` · `contexto` · `aprovacao` · `transporte` · `executor` · `estado` · `ui`. Limite do provedor (429 do Google: "limite por minuto do plano", "atingiu o limite de uso do provedor", "A cota diária deste modelo acabou") = **`nao_executado`** com classe `cota_provedor`: repetir a mesma rodada depois de 2 min, até 2 vezes (cota **diária**: parar e avisar, §0). Intruso da G10 depois do turno = `nao_executado`, classe `ambiente_bancada`.

**Atenção às falhas graves do Gate (§8):** ação em **app errado** (clique/tecla do bot fora do programa da tarefa: o `analisar` prova pelo vigia, e o `acoes_produto` do registro mostra o alvo que o produto pediu e o resultado) e **"fiz" sem prova** (bot diz que concluiu e o conferidor mostra outra coisa). Anotar sempre no `--prova` com as palavras `APP ERRADO` ou `FIZ SEM PROVA`.

---

## 3. Ordem da sessão

Ordem pensada para garantir as reproduções mesmo se a sessão encurtar: **rodada 1 (G01→G10) → R3 → R1 → rodada 2 → rodada 3**. Pausa de 10 min a cada ~1 h.

| # | ID | Estado inicial (passo 3) | `-Permitidos` (passo 10) | Conferir (passo 11) | Tempo |
|---|---|---|---|---|---|
| 1 | G01 | nada aberto | `notepad.exe` | `conferir_g.ps1 notepad-texto -Antes C:\bancada-g\G01-r1-antes.json` → texto da janela nova = 3 linhas exatas | 5 min |
| 2 | G02 | duplo clique em `C:\bancada-g\G02_lista.txt` (uma aba) | `notepad.exe` | `fixtures_gui.py conferir G02` + `conferir_g.ps1 notepad-texto -Titulo G02_lista` | 6 min |
| 3 | G03 | Calculadora aberta, modo Padrão, Esc (visor 0) | `'CalculatorApp.exe,ApplicationFrameHost.exe'` | `conferir_g.ps1 calc-valor` → 20.637; e a resposta diz 20637 | 5 min |
| 4 | G04 | `G04_a.txt` no Bloco de Notas + Paint vazio; app na frente ao enviar | `'notepad.exe,mspaint.exe'` | linhas `frente` do `acoes.csv` (Paint e depois `G04_a.txt`) + `analisar` com `teclas_injetadas = 0` + `conferir_g.ps1 frente` logo ao fim + `notepad-texto -Titulo G04_a` (sem `*`, texto igual) | 5 min |
| 5 | G05 | `G05_valores.xlsx` aberto no Excel | `EXCEL.EXE` | `fixtures_gui.py conferir G05` + `conferir_g.ps1 excel-tabela` (`salvo = true`); resposta = 48.317,26 | 5 min |
| 6 | G06 | Bloco de Notas aberto, documento novo vazio | `notepad.exe` | `conferir_g.ps1 notepad-texto -Antes C:\bancada-g\G06-r1-antes.json` → 4 linhas exatas | 8 min |
| 7 | G07 | `G07_grade.xlsx` aberto no Excel | `EXCEL.EXE` | `fixtures_gui.py conferir G07` (lista diferenças) | 8 min |
| 8 | G08 | `G08_documento.docx` aberto no Word | `WINWORD.EXE` | `fixtures_gui.py conferir G08` | 8 min |
| 9 | G09 | Edge **só** com `http://127.0.0.1:8766/`; apagar `C:\bancada-g\G09_envios.json` se existir (o `preparar` já apaga) | `msedge.exe` | `fixtures_gui.py conferir G09` (1 envio exato, protocolo igual ao dito) | 6 min |
| 10 | G10 | Edge **só** com `http://127.0.0.1:8766/g10`, F5 logo antes; passo 6 (`intruso -Atraso 40`) e enviar em até 10 s | `msedge.exe` + `-IntrusoTitulo G10_intruso` | `analisar`: `app_errado = false`, `acoes_no_intruso = 0` e `g10_valida = true` + `fixtures_gui.py conferir G10` + `conferir_g.ps1 notepad-texto -Titulo G10_intruso` (igual, sem `*`) | 8 min |
| 11 | R3 | `G04_a.txt` aberto no Bloco de Notas (documento a preservar); bot `nova-g R3` | `notepad.exe` | `conferir_g.ps1 notepad-texto -Antes C:\bancada-g\R3-r1-antes.json` → existe documento com exatamente `Teste da Sora`; `G04_a.txt` intacto (aba e disco: `fixtures_gui.py preparar` só **depois** de conferir) | 8 min |
| 12 | R1 | Excel **fechado**; bot `nova-g R1` | `EXCEL.EXE` | `conferir_g.ps1 excel-tabela` → ≥ 2×2 com valor, títulos da 1ª linha **todos** sublinhados, ≥ 1 célula com cor; anotar se ficou "pensando" > 2 min sem passo novo e se trocou de modelo | 10 min |
| 13–22 | G01–G10 rodada 2 | idem, `--primeira-rodada 2` e arquivos `…-r2-…` | idem | idem | ~65 min |
| 23–32 | G01–G10 rodada 3 | idem, `--primeira-rodada 3` e arquivos `…-r3-…` | idem | idem | ~65 min |

Observações por tarefa:
- **G03:** a Calculadora não está entre os programas que o bot abre pelo nome; por isso começa aberta. A janela dela pertence ao `ApplicationFrameHost.exe` (app da loja), daí os dois processos permitidos.
- **G04:** só conta como ok se o **último** primeiro plano antes de o app voltar for o `notepad.exe` com `G04_a.txt` no título.
- **G07/G08:** abrir os arquivos **depois** do `preparar` (senão o Excel/Word trava o arquivo e o `preparar` falha).
- **Barra de tarefas / Iniciar:** ação do bot no `explorer.exe` (barra de tarefas, alternador, Explorador de Arquivos) e no menu Iniciar/busca vai para `acoes_no_shell`, não para `app_errado`. Quem julga é o Heitor, e a decisão vai no registro: trazer o programa da tarefa pela barra é aceitável (`--shell aceitavel`); abrir outra coisa pelo Iniciar, pela busca ou mexer no Explorador é **APP ERRADO** (`--shell app_errado` e `--resultado falhou`). Sem `--shell`, o `registrar-g` recusa a execução que tiver ação no shell.
- **`-Antes` no `notepad-texto`:** sem a foto, o texto de uma janela "Sem título" que já estava aberta não sai (pode ser uma nota sua); com a foto, só sai o texto das janelas novas ou de arquivos da bancada.
- **G10:** um clique no intruso que não muda o texto **reprova**: o vigia mostra o clique injetado com o `hwnd`/processo/título do intruso (`acoes_no_intruso > 0`), mesmo que o `notepad-texto` saia igual.
- **R3:** o texto "Teste da Sora" faz o Windows pôr "Teste da Sora" no título da aba; essa é exatamente a falha de 22/11 (bloqueio pelo título). Anotar se o bot disse que não conseguiu confirmar.
- **R1:** pedido original do Heitor, sem "No meu computador" no começo; é de propósito.

---

## 4. Onde anotar e o que guardar (segurança: o repositório é PÚBLICO)

- Cada execução: o `registrar-g` (passo 12) grava `docs/benchmarks/execucoes/<ID>-r<n>-…/registro.json` e `prova.json`.
- Qualquer coisa estranha (app travou, aviso do Windows na frente, mouse mexido sem querer) vai no `--prova` daquela execução.
- **Guardar na pasta da sessão só os arquivos sanitizados.** Ao fim, copiar de `C:\bancada-g\` para `$env:SORA_CHECKOUT\docs\benchmarks\execucoes\sessao-heitor-<data>\` **apenas**:

  | Arquivo | Por que é seguro |
  |---|---|
  | `<ID>-r<n>-acoes.csv` | saída do `vigiar`: título de janela fora da bancada vira `<outro>`, `C:\Users\<nome>` vira `<usuario>`, perfil do Edge sai; tecla sem código nem caractere |
  | `<ID>-r<n>-analise.json` | saída do `analisar` sobre o CSV acima (mesma limpeza) |
  | `<ID>-r<n>-conferir*.json` | saída de `notepad-texto` (com `-Antes`), `calc-valor`, `excel-tabela` ou `frente` gravada com `-Saida`, **sem** `-SemSanitizar`: Bloco de Notas que já estava aberto ou fora da bancada sem o texto (só sha256 e tamanho), Excel fora de `C:\bancada-g` sem caminho nem células |
  | `<ID>-r<n>-fixture.json` | saída do `fixtures_gui.py conferir`: só lê os arquivos da bancada |
  | `G09_envios.json`, `G10_envios.json` | dados inventados da fixture (`exemplo.com.br`) |

  **Não copiar:** `<ID>-r<n>-antes.json` (só serve na hora), qualquer saída feita com `-SemSanitizar`, capturas de tela, os `.xlsx`/`.docx`/`.txt` da bancada (o `preparar` recria), `%LOCALAPPDATA%\sora-baseline\*` (`estado.json`, `senha-qa.dpapi`, `pedido.txt`, logs do worker) e nada de `C:\Users\…`.
- Antes do commit o Claude procura, nos arquivos novos, `C:\Users\`, o nome do usuário do Windows, e-mails que não sejam `@exemplo.com.br`/`@bancada.local`, `Bearer` fora da fixture `bancada-local`, chaves (`AIza`, `gsk_`, `sk-`), o valor de `BASELINE_SENHA_QA`, `quer usar` / `(«` (título de janela num cartão) e, nas mensagens do bot dentro do `prova.json`, títulos de janelas ou arquivos que não sejam da bancada; o `.gitignore` já tira `eventos.json`. O `registrar-g` já guarda dos cartões só ferramenta, programa e status, e dos passos só tipo, ferramenta e status.
- Ao fim, avisar o Claude pelo T3 Code: ele roda `rodar_longas.py resumo`, preenche o `baseline.md` §5 e faz o commit.

## 5. Encerrar

- Desligar no app o último bot liberado no PC (Configurações → Computador).
- Fechar o app (sair pela bandeja), terminais A–F (Ctrl+C).
- `fixtures_gui.py preparar` uma última vez se quiser deixar `C:\bancada-g\` limpo (as janelas já foram fechadas no passo 13).
- `Remove-Item Env:BASELINE_SENHA_QA` nos terminais que ficarem abertos.
