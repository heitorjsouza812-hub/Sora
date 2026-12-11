# Sora comparada com o mercado (2026-12-11)

**De onde vêm as informações.** Os dados dos concorrentes vêm de duas pesquisas públicas feitas hoje, sem login. O que está marcado "[oficial]" saiu da central de ajuda ou da documentação do próprio produto, com o link ao lado. O que está marcado "[terceiro]" veio de imprensa ou blog. "Inferência" é conclusão minha, sem fonte. Os dados da Sora foram conferidos no código do ramo `onda3`, em `C:/dev/sora`.

**Pontos da Sora que conferi linha por linha no código:**
- **Acesso total:** aprova até envio para outra pessoa. A função `aprova_sozinho`, em `backend/app/revisor/decisoes.py:300-319`, devolve "sim" para o modo total sem olhar se a ação é envio. No modo Automático o envio fica de fora (`risco_baixo`, linha 284).
- **Juiz:** a regra "efeito externo para destino confiável e pedido explicitamente pelo usuário: PERMITIR" continua em `backend/prompts/revisor_acoes.v1.md`.
- **Apagar:** só esquecer memória e apagar habilidade têm cartão fixo (`backend/app/revisor/politica.py`). Apagar por app ou pelo navegador cai no juiz.
- **Padrão:** é "Perguntar sempre", com o texto "O bot pede sua aprovação antes de agir." (`app/src/api/preferenciasConversa.ts:9` e `app/src/components/ui/SeletorModelo.tsx:91`).
- **Escrita em app conectado:** passa pelo revisor (`politica.py`, lista `REVISADAS`).

---

## 1) Tabela por aspecto

| Aspecto | O que o mercado faz (quais produtos) | Sora hoje | Igual? |
|---|---|---|---|
| **Começar um pedido** | Descreve o objetivo, anexa arquivos e escolhe modelo e esforço (ChatGPT Work, Claude, Gemini Task, Manus, Genspark) [oficial] | Campo único com sugestões, seletor de modelo e raciocínio, anexos | ✅ |
| **Mostrar o plano antes** | O Claude mostra a abordagem para você revisar [oficial, support.claude.com/en/articles/13345190]. O Genspark mostra os passos no chat [oficial] | Não mostra plano. Faz direto ou pergunta com o cartão Continuar/Parar | ⚠️ |
| **O que roda sem perguntar** | Faz direto o trabalho comum. Pede confirmação para enviar mensagem, apagar, comprar e enviar formulário, mesmo com "Sempre permitir" (Gemini, support.google.com/gemini/answer/16596215). Exclusão de arquivo sempre pede (Claude) [oficial] | Pagamento e senha estão bloqueados. Mas escrever no Notion e em outros apps passa pelo revisor e pode virar cartão. No modo padrão ("Perguntar sempre"), tudo que passa pelo revisor vira cartão | ❌ |
| **Enviar para outra pessoa** | Sempre confirma (Gemini). E-mail feito por rotina fica como rascunho (Grok Bot, docs.grok.com/grok-bot/approvals-security-and-privacy.md). Workflows seguram envio por padrão (Genspark) [oficial] | Pode sair sem cartão: pelo juiz, quando você já citou o destino, e no modo "Acesso total". Clicar em "Enviar" no navegador também passa (achado aberto) | ❌ |
| **Apagar** | Sempre confirma (Gemini, Claude). O Relevance classifica destrutivo como "Always ask" [oficial] | Só memória e habilidade têm cartão fixo. Apagar em app conectado pode passar no "Acesso total" e até ganhar "Sempre permitir" | ❌ |
| **Comprar / pagar** | Sempre confirma ou pede para você assumir (ChatGPT, help.openai.com/articles/20001280; Gemini) [oficial] | Bloqueio absoluto em todos os modos | ✅ |
| **Modos de autonomia** | Três níveis: Manual / Auto / Skip no Claude; Ask / Approve for me / Full access no Manus Studio [oficial]. O padrão do Manus é o do meio | Perguntar sempre / Automático / Acesso total. O padrão é o mais restrito | ⚠️ |
| **Cartão de permissão** | Permitir uma vez / Sempre / Negar (Grok Bot [oficial], GenTeam [oficial], Gemini "Allow once / for this chat / Always") | Permitir uma vez / Sempre permitir / Recusar | ✅ |
| **Permissão por ferramenta de app** | Claude: Always allow / Needs approval / Always ask / Blocked. Relevance: Auto / Ask / Always ask [oficial] | Não existe. A classificação de ferramentas MCP está no plano (PR5), mas ainda não tem tela nem API | ❌ |
| **Ver o trabalho ao vivo** | "View live" (Gemini). Painel da direita (Genspark, Grok Bot). O Claude mostra cada passo [oficial] | Painel Trabalho com linha do tempo e tela ao vivo do navegador e do computador | ✅ |
| **Assumir e devolver** | Take over / Go back (Gemini). Take over / Hand back (Genspark). Take control / I'm done (Grok Bot). Em login e CAPTCHA (Manus) [oficial] | Assumir a aba / Devolver ao bot. Senha nunca digitada pelo bot | ✅ |
| **Parar** | Stop no campo (Gemini, Claude) e Esc no controle do PC (Claude) [oficial] | Enviar vira Parar, Parar por bot no grupo, Parar na borda do PC. Falha: no chat direto, Parar não fecha o cartão pendente | ⚠️ |
| **Usar o seu computador** | Permissão por programa, que expira em 2 h sem uso ou 24 h; lista de programas em que só olha ou só clica (Claude, support.claude.com/en/articles/14128542) [oficial] | Desligado por padrão e ligado por bot. Primeira ação em cada programa vira cartão. Bloqueia terminal e cofre de senhas. Sem prazo de validade | ⚠️ |
| **Rotinas por horário** | Criar conversando, testar e pausar; a rotina pausa sozinha depois de falhas (ChatGPT, Claude, Manus, Perplexity, Grok, Lindy) [oficial] | Todo dia / Dias úteis / Toda semana + hora, pausar, Rodar agora. Pausa automática depois de falhas: não vi | ⚠️ |
| **Rotinas disparadas por evento** | E-mail novo, Slack, GitHub, Agenda (ChatGPT help 10291617, Manus, Perplexity, Grok, Lindy) [oficial] | Só webhook. Sem gatilho de Gmail, Slack ou Agenda | ❌ |
| **Rotina sem você olhando** | Faz e pausa quando precisa de aprovação (ChatGPT, Claude); "Allow for all scheduled runs" (Claude) [oficial] | Só ferramentas de uma lista fechada; o resto pausa. Liberar envio para rotina ainda não existe (PR5) | ⚠️ |
| **Apps conectados** | Gmail, Drive, Agenda, Slack e dezenas de outros (todos) [oficial] | 11 apps por login (Canva, Notion, Figma, Stripe…) e MCP próprio. Faltam Google (Gmail/Drive/Agenda) e Slack | ❌ |
| **Memória** | Liga/desliga, editar, isolar por projeto (ChatGPT, Claude, Gemini) [oficial] | Memória editável, "Guardei isto" com Desfazer, aprende com correções | ✅ |
| **Entregáveis** | Docs, planilhas, slides, sites interativos com link (ChatGPT Work "Sites", Manus, Genspark) [oficial] | Arquivos e imagens na resposta e tela /arquivos com pastas. Sem site ao vivo nem comparação "versão anterior / nova" no app | ⚠️ |
| **Compartilhar** | Link de uma tarefa ou de um arquivo, público ou do time (Manus, Genspark, Claude por artefato) [oficial] | Só compartilha bot (link, .zip, importar). Não compartilha conversa nem arquivo | ❌ |
| **Avisos** | Push e/ou e-mail quando a tarefa termina ou precisa de você (ChatGPT, Perplexity, Grok Automations, Genspark) [oficial] | Ilha e aviso no desktop, Web Push no navegador e no celular, "(N) Sora". Sem e-mail | ⚠️ |
| **Celular** | Apps iOS/Android com as mesmas tarefas (todos) [oficial] | Site responsivo com push. Sem app de loja; PWA "a decidir"; microfone não testado num celular de verdade | ⚠️ |
| **Voz** | Voz no chat; se você desliga, a tarefa continua em texto (ChatGPT help 11391654) [oficial] | Ditado em todos os campos; conversa por voz contínua só com bot (não com a Sora nem no grupo) | ⚠️ |
| **Criar assistente próprio** | Os GPTs foram aposentados hoje (help.openai.com/en/articles/8554397). Os Gems viram "skills" (support.google.com/gemini/answer/18560919). Genspark e Relevance criam por conversa [oficial] | Bot criado por descrição ou por conversa com a Sora (cartão de rascunho), com cor, rotina e ferramentas | ✅ |
| **Vários agentes trabalhando juntos** | Manus Cue, Grok Bot (grupos e "Primary Bot"), Relevance Workforces, Perplexity Teammates [oficial/terceiro] | Grupos de 2 a 5 bots com a Sora como chefe | ✅ |
| **Pessoas trabalhando juntas** | Convidar colegas para a tarefa (Manus Collab), Team Bots (Grok), multiplayer (Perplexity) [oficial/terceiro] | Não existe: o "grupo" é só de bots | ❌ |
| **Uso e limite visível** | Saldo na barra lateral (ChatGPT, Lindy), alerta de saldo baixo (Manus), preço antes de gerar vídeo (Genspark), "Continuar?" em tarefa cara (Lindy) [oficial] | "Uso do mês" com custo dos seus provedores; cartão com custo do vídeo. Sem teto nem alerta | ⚠️ |
| **Começar sem chave de API** | Funciona ao criar a conta (todos) | Precisa trazer a chave de um provedor (o primeiro passo é "Conecte sua primeira API") | ❌ |
| **Idioma** | Vários idiomas; o Manus tem PT-BR na documentação [oficial] | Só PT-BR, bem feito | ⚠️ (de propósito) |

---

## 2) O que está diferente do mercado, por prioridade

**1. Envio para outra pessoa pode sair sem cartão**
- **O que muda para você:** e-mail, mensagem ou post nunca sai sem você ver, mesmo citando o destino ou no "Acesso total". Hoje sai: pelo juiz, pelo modo total (`decisoes.py:318-319`) e pelo clique em "Enviar" no navegador.
- **Esforço:** médio.
- **Plano:** já previsto (PR1 `fix/envio-sempre-cartao` e achados do PR3 no STATUS.md).
- **Tipo:** correção, porque a decisão já foi tomada.

**2. Apagar não pede cartão sempre**
- **O que muda para você:** apagar no Notion, no Drive ou pelo navegador passa a pedir sempre, sem "Sempre permitir". Hoje pode passar no "Acesso total" e até virar regra salva.
- **Esforço:** médio (é preciso reconhecer "apagar" em app e navegador).
- **Plano:** previsto em parte (o PR1 fala de "ação destrutiva"); a regra completa vem da decisão de hoje.
- **Tipo:** correção.

**3. Criar e editar no seu espaço ainda pede permissão**
- **O que muda para você:** "crie a página no Notion" acontece direto, sem cartão. Hoje escrever em app passa pelo revisor, e no padrão "Perguntar sempre" vira cartão.
- **Esforço:** médio.
- **Plano:** novo (decisão de hoje; muda o PR5).
- **Tipo:** correção.
- **Inferência:** este é o ponto que mais deixa a Sora "chata" comparada aos outros.

**4. Modos, padrão e textos ficaram velhos**
- **O que muda para você:** o seletor hoje diz "O bot pede sua aprovação antes de agir"; o catálogo de apps diz "toda ação que muda algo no app pede a sua aprovação". O texto combinado ("Enviar para alguém, comprar ou apagar sempre pede a sua aprovação.") não aparece no app.
- **Esforço:** pequeno para os textos.
- **Plano:** previsto em parte (o texto novo está no STATUS.md); falta decidir o resto.
- **Tipo:** **decisão sua.** Com "faz direto em todos os modos", o que diferencia os três modos? Sugestão: manter três, como o Claude e o Manus, com "Automático" como padrão (igual ao Manus) e "Perguntar sempre" para quem quer ver cada passo.

**5. Rotina sem você olhando**
- **O que muda para você:** a rotina faz o que não tem consequência e só para diante de enviar, comprar ou apagar (a menos que você tenha liberado). Hoje para em quase tudo que não está na lista curta, e não há tela para liberar.
- **Esforço:** médio.
- **Plano:** previsto (PR5 ajustado pela decisão de hoje).
- **Tipo:** correção.

**6. Rotina que falha várias vezes não pausa sozinha**
- **O que muda para você:** você é avisado em vez de a rotina falhar em silêncio.
- **Esforço:** pequeno.
- **Plano:** novo.
- **Tipo:** correção.
- **Inferência:** não vi pausa automática no código.

**7. Faltam os apps do Google e o Slack**
- **O que muda para você:** os usos mais comuns (resumir e-mails, marcar na agenda, achar arquivo) passam a funcionar sem configurar MCP.
- **Esforço:** grande (login do Google e verificação do app no Google).
- **Plano:** novo (o CLAUDE.md fala de plugins em geral).
- **Tipo:** **decisão sua** (prioridade).

**8. Precisa trazer chave de API para começar**
- **O que muda para você:** a pessoa entra e já usa, sem ir buscar chave em outro site.
- **Esforço:** grande (custo, cobrança, limites).
- **Plano:** novo.
- **Tipo:** **decisão sua** (modelo de negócio).

**9. Rotina disparada por evento (e-mail novo, mensagem no Slack, Agenda)**
- **O que muda para você:** "quando chegar e-mail do cliente X, faça Y".
- **Esforço:** grande, e depende do item 7.
- **Plano:** novo.
- **Tipo:** decisão sua.

**10. Parar no chat direto não fecha o cartão pendente**
- **O que muda para você:** depois do Parar não sobra cartão perdido na tela.
- **Esforço:** pequeno.
- **Plano:** já previsto (pendência no STATUS.md).
- **Tipo:** correção.

**11. Aviso por e-mail quando a tarefa termina ou precisa de você**
- **Esforço:** médio (o e-mail está desligado hoje).
- **Plano:** novo.
- **Tipo:** decisão sua.

**12. Compartilhar conversa ou arquivo por link**
- **Esforço:** médio.
- **Plano:** novo.
- **Tipo:** decisão sua.

**13. Comparar versão anterior e nova**
- **O que muda para você:** essa comparação está na referência visual e na tela /celular, que só roda em desenvolvimento; não está no app real.
- **Esforço:** médio.
- **Plano:** novo (estava no CLAUDE.md §4.2 e §5.2, mas não foi feito).
- **Tipo:** correção ou decisão.

**14. Limite de uso com alerta e "Continuar?" em tarefa cara**
- **Esforço:** médio.
- **Plano:** novo.
- **Tipo:** decisão sua.

**15. Permissão do PC com prazo e lista "só olha / só clica"**
- **O que muda para você:** a permissão para um programa expira sozinha (o Claude usa 2 h sem uso ou 24 h no máximo).
- **Esforço:** pequeno a médio.
- **Plano:** novo (a Fase 3 trata do computador, mas não do prazo).
- **Tipo:** decisão sua.

**16. Celular instalável e microfone testado num celular de verdade**
- **Esforço:** médio.
- **Plano:** já previsto (CLAUDE.md §7.5, PWA "a decidir").
- **Tipo:** decisão sua.

**17. Voz contínua com a Sora e no grupo**
- **Esforço:** médio.
- **Plano:** novo.
- **Tipo:** decisão sua.

**18. Trabalhar com outras pessoas (convidar colegas)**
- **Esforço:** grande.
- **Plano:** novo.
- **Tipo:** **decisão sua**; mexe no produto inteiro.

**19. Mostrar o plano antes de tarefa grande**
- **Esforço:** pequeno (no prompt).
- **Plano:** novo.
- **Tipo:** decisão sua. O mercado é dividido: o Claude mostra, o Gemini age direto.

---

## 3) O que a Sora já faz melhor (manter)

1. **Equipe de bots com chefe.** Grupos de 2 a 5 bots coordenados pela Sora, cada bot com nome, cor e movimento próprios. Só Grok Bot, Manus Cue e Relevance têm algo parecido, e nenhum com essa identidade visual.
2. **Navegador e computador próprios para cada bot, rodando em paralelo**, com tela ao vivo e Assumir clicando na imagem. O Grok Bot divide um único computador entre todos os bots [oficial].
3. **Bloqueios que nenhum modo desliga:** pagamento, senha, terminal, cofre de senhas, a própria Sora. E o "Acesso total" volta a valer como Automático quando o bot leu conteúdo de fora. O "Skip" do Claude não confere nada [oficial].
4. **Toda aprovação automática fica registrada** no painel Trabalho ("Aprovado automaticamente").
5. **Controle do PC desligado por padrão** e ligado por bot, com borda acesa, Parar sempre visível e pausa ao mexer no mouse.
6. **Escolha de qualquer modelo e provedor** (inclusive local), sem troca escondida e com aviso quando troca. Hoje isso obriga a trazer chave, mas também dá liberdade e custo baixo. Só o Manus tem algo parecido (modo "Flex") [oficial].
7. **Memória com "Guardei isto" e Desfazer na hora**, e aprendizado com as correções.
8. **Canais da empresa só leitura**, com cuidados de LGPD (máscara de CPF e cartão, "apagar tudo deste cliente").
9. **Ilha da Sora** no desktop: ver os bots trabalhando fora do app.
10. **Bot que você monta e compartilha** (link, .zip, importar), justamente quando o ChatGPT aposentou os GPTs (hoje) e o Gemini tira os Gems (2026-12-17) [oficial].
11. **Produto inteiro em PT-BR**, com vocabulário simples e sem jargão.

---

**O que não foi confirmado nas fontes públicas:**
- botão Parar e tela "ao vivo" no ChatGPT Work;
- aviso ao terminar uma Task do Gemini;
- push do Claude no celular;
- preço e status do Grok Bot (só fontes de terceiros).

As comparações nessas linhas são inferência. Nada aqui propõe copiar texto, marca ou ícone de terceiros; os nomes dos botões dos concorrentes aparecem só para identificar o recurso.

**Arquivos citados:**
- `C:/dev/sora/STATUS.md` (linhas 17 e 26-32)
- `C:/dev/sora/backend/app/revisor/decisoes.py`
- `C:/dev/sora/backend/app/revisor/politica.py`
- `C:/dev/sora/backend/prompts/revisor_acoes.v1.md`
- `C:/dev/sora/app/src/components/ui/SeletorModelo.tsx`
- `C:/dev/sora/app/src/api/preferenciasConversa.ts`
- `C:/dev/sora/app/src/components/settings/AppsConectaveis.tsx`
- `C:/dev/sora/docs/SORA_PLANO_CORRECOES_NO_LUGAR.md`