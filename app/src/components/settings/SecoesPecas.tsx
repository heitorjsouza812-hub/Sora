// Seções de Configurações da etapa 4: Memória, Rotinas, Conectores, Habilidades e Telegram.
// Tudo vem das rotas reais; erro do servidor aparece com a mensagem dele (sem simulação).
import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { mensagemDeErro } from '../../api/cliente';
import * as pecas from '../../state/pecas';
import { Button, Input, Textarea } from '../base';
import { Modal } from '../overlay';
import { devolverAba, fecharAba, receberEventoEquipe, useEquipe } from '../../state/equipe';
import './pecas.css';
import { AgendaRotinas } from '../rotinas/AgendaRotinas';
import { FeedAgenda } from '../rotinas/FeedAgenda';
import { GanchoRotina } from '../rotinas/GanchoRotina';
import { RepasseRotina } from '../rotinas/RepasseRotina';
import { AprenderCorrecoes } from '../memoria/AprenderCorrecoes';
import { AppsConectaveis } from './AppsConectaveis';
import { FerramentasConector } from './FerramentasConector';

/** Lista carregada de uma rota, com recarregar e erro. */
function useLista<T>(carregar: () => Promise<T[]>, atualizarACada = 0) {
  const [itens, setItens] = useState<T[] | null>(null);
  const [erro, setErro] = useState('');
  const recarregar = useCallback(() => carregar().then(l => { setItens(l); setErro(''); }).catch(e => { setErro(mensagemDeErro(e)); setItens(l => l ?? []); }), [carregar]);
  useEffect(() => {
    void recarregar();
    if (!atualizarACada) return;
    const t = window.setInterval(() => { void recarregar(); }, atualizarACada);
    return () => window.clearInterval(t);
  }, [recarregar, atualizarACada]);
  return { itens, erro, recarregar };
}

/** Roda uma ação, mostra o erro e recarrega. */
function useAcao(recarregar: () => Promise<void>) {
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const rodar = async (f: () => Promise<unknown>) => {
    setOcupado(true); setErro('');
    try { await f(); await recarregar(); return true; } catch (e) { setErro(mensagemDeErro(e)); return false; } finally { setOcupado(false); }
  };
  return { erro, ocupado, rodar };
}

function Secao({ titulo, texto, children }: { titulo: string; texto: string; children: ReactNode }) {
  return <><header className="cfg-heading"><h2>{titulo}</h2><p>{texto}</p></header><div className="pc-secao">{children}</div></>;
}
const Erro = ({ texto }: { texto: string }) => texto ? <p className="pc-erro" role="alert">{texto}</p> : null;
const quando = (iso: string | null) => iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—';

export function SecaoMemoria() {
  const { itens, erro, recarregar } = useLista(pecas.listarMemorias);
  const acao = useAcao(recarregar);
  const [texto, setTexto] = useState('');
  const salvar = async (ev: FormEvent) => { ev.preventDefault(); if (texto.trim() && await acao.rodar(() => pecas.criarMemoria(texto.trim()))) setTexto(''); };
  return <Secao titulo="Memória" texto="O que a Sora e os bots lembram sobre você entre conversas. Você pode acrescentar ou apagar qualquer item; senhas e chaves não são aceitas.">
    <AprenderCorrecoes />
    <form className="pc-form" onSubmit={ev => void salvar(ev)}>
      <Input rotulo="Nova lembrança" value={texto} onChange={e => setTexto(e.target.value)} maxLength={500} placeholder="Ex.: Prefiro respostas curtas e em tópicos." />
      <Button type="submit" variante="primario" tamanho="M" disabled={!texto.trim() || acao.ocupado}>Guardar</Button>{(!texto.trim()) && <p className="pc-form-hint">Escreva uma lembrança para guardar.</p>}
    </form>
    <Erro texto={acao.erro || erro} />
    {itens === null ? <p role="status">Carregando memórias…</p> : !itens.length ? <p className="pc-vazio">Nada guardado ainda.</p> :
      <ul className="pc-lista">{itens.map(m => <li key={m.id}><span><p>{m.conteudo}</p><small>{m.origem === 'sintese' ? 'Aprendida da conversa' : m.origem === 'agente' ? 'Guardada por um bot' : 'Você'} · {quando(m.criada_em)}</small></span>
        <Button tamanho="M" variante="perigo" disabled={acao.ocupado} onClick={() => void acao.rodar(() => pecas.apagarMemoria(m.id))}>Esquecer</Button></li>)}</ul>}
  </Secao>;
}

/** Intervalo guardado em segundos ("86400") → "1 dia". */
function intervaloLegivel(expressao: string | null): string {
  const n = Number(expressao);
  if (!expressao || !Number.isFinite(n) || n <= 0) return expressao ?? '';
  const [v, un] = n % 86400 === 0 ? [n / 86400, 'dia'] : n % 3600 === 0 ? [n / 3600, 'hora'] : n % 60 === 0 ? [n / 60, 'minuto'] : [n, 'segundo'];
  return `${v} ${un}${v === 1 ? '' : 's'}`;
}

const ROTULO_EXEC: Record<string, string> = { executando: 'Rodando', enviada: 'Enviada', silenciosa: 'Sem resposta', falhou: 'Falhou' };

function Execucoes({ rotinaId }: { rotinaId: string }) {
  const carregar = useCallback(() => pecas.execucoesDaRotina(rotinaId), [rotinaId]);
  const { itens, erro } = useLista(carregar, 5000);
  if (erro) return <Erro texto={erro} />;
  if (itens === null) return <p role="status">Carregando…</p>;
  if (!itens.length) return <p className="pc-vazio">Ainda não rodou.</p>;
  return <ul className="pc-execs">{itens.map(x => <li key={x.id}>{quando(x.iniciada_em)} · <b>{ROTULO_EXEC[x.status] ?? x.status}</b>{x.resumo ? ` — ${x.resumo}` : ''}{x.erro ? ` (${x.erro})` : ''}{x.repasse_status ? ` · passar adiante: ${ROTULO_EXEC[x.repasse_status] ?? (x.repasse_status === 'aguardando' ? 'na fila' : x.repasse_status)}` : ''}{x.repasse_erro ? ` (${x.repasse_erro})` : ''}</li>)}</ul>;
}

export function SecaoRotinas() {
  const { itens, erro, recarregar } = useLista(pecas.listarRotinas, 5000);
  const acao = useAcao(recarregar);
  const [titulo, setTitulo] = useState(''); const [pedido, setPedido] = useState('');
  const [modo, setModo] = useState<'cron' | 'intervalo'>('intervalo'); const [cron, setCron] = useState('0 9 * * *'); const [aCada, setACada] = useState(1);
  const [unidade, setUnidade] = useState<'minutos' | 'horas' | 'dias'>('horas');
  const [aberta, setAberta] = useState<string | null>(null);
  const criar = async (ev: FormEvent) => {
    ev.preventDefault();
    const ok = await acao.rodar(() => pecas.criarRotina({ titulo: titulo.trim(), pedido: pedido.trim(), ...(modo === 'cron' ? { cron } : { a_cada: aCada, unidade }) }));
    if (ok) { setTitulo(''); setPedido(''); }
  };
  return <Secao titulo="Rotinas" texto="Pedidos que a Sora faz sozinha, no horário que você marcar. Rotinas rodam sem você olhando: só usam ferramentas seguras e o navegador sem logins salvos.">
    <AgendaRotinas aoCriar={recarregar} />
    <FeedAgenda />
    <form className="pc-form pc-form-coluna" onSubmit={ev => void criar(ev)}>
      <Input rotulo="Título" value={titulo} onChange={e => setTitulo(e.target.value)} maxLength={80} />
      <Textarea rotulo="O que fazer" value={pedido} onChange={e => setPedido(e.target.value)} rows={3} />
      <div className="pc-linha">
        <label>Repetir<select value={modo} onChange={e => setModo(e.target.value as 'cron' | 'intervalo')}><option value="intervalo">A cada…</option><option value="cron">Expressão cron</option></select></label>
        {modo === 'cron' ? <label>Cron<input value={cron} onChange={e => setCron(e.target.value)} /></label>
          : <><label>Quantidade<input type="number" min={1} value={aCada} onChange={e => setACada(Math.max(1, Number(e.target.value) || 1))} /></label>
            <label>Unidade<select value={unidade} onChange={e => setUnidade(e.target.value as 'minutos' | 'horas' | 'dias')}><option value="minutos">minutos</option><option value="horas">horas</option><option value="dias">dias</option></select></label></>}
      </div>
      <Button type="submit" variante="primario" tamanho="M" disabled={!titulo.trim() || !pedido.trim() || acao.ocupado}>Criar rotina</Button>{(!titulo.trim() || !pedido.trim()) && <p className="pc-form-hint">Preencha o título e o que a rotina deve fazer.</p>}
    </form>
    <Erro texto={acao.erro || erro} />
    {itens === null ? <p role="status">Carregando rotinas…</p> : !itens.length ? <p className="pc-vazio">Nenhuma rotina ainda.</p> :
      <ul className="pc-lista">{itens.map(r => <li key={r.id} data-ativa={r.ativa}>
        <span><strong>{r.titulo}</strong><p>{r.pedido}</p><small>{r.tipo === 'cron' ? `cron ${r.expressao}` : r.tipo === 'intervalo' ? `a cada ${intervaloLegivel(r.expressao)}` : 'uma vez'} · próxima: {quando(r.proxima_execucao)} · última: {quando(r.ultima_execucao)}{r.ultimo_status ? ` (${ROTULO_EXEC[r.ultimo_status] ?? r.ultimo_status})` : ''}{!r.ativa ? ' · pausada' : ''}</small>
          {aberta === r.id && <><Execucoes rotinaId={r.id} /><RepasseRotina rotina={r} aoMudar={() => void recarregar()} /><GanchoRotina rotinaId={r.id} /></>}</span>
        <span className="pc-acoes">
          <Button tamanho="M" variante="secundario" disabled={acao.ocupado} onClick={() => void acao.rodar(() => pecas.alterarRotina(r.id, { ativa: !r.ativa }))}>{r.ativa ? 'Pausar' : 'Retomar'}</Button>
          <Button tamanho="M" variante="secundario" disabled={acao.ocupado} onClick={() => void acao.rodar(() => pecas.executarRotina(r.id))}>Rodar agora</Button>
          <Button tamanho="M" variante="secundario" onClick={() => setAberta(aberta === r.id ? null : r.id)}>{aberta === r.id ? 'Ocultar' : 'Histórico'}</Button>
          <Button tamanho="M" variante="perigo" disabled={acao.ocupado} onClick={() => void acao.rodar(() => pecas.apagarRotina(r.id))}>Apagar</Button>
        </span></li>)}</ul>}
  </Secao>;
}

export function SecaoConectores() {
  const { itens, erro, recarregar } = useLista(pecas.listarConectores);
  const acao = useAcao(recarregar);
  const [nome, setNome] = useState(''); const [url, setUrl] = useState(''); const [chave, setChave] = useState(''); const [valor, setValor] = useState('');
  const [teste, setTeste] = useState<Record<string, string>>({});
  // ?secao=conectores&conector=ID (vindo de uma rotina parada) já abre a lista de ferramentas daquele conector
  const [doLink] = useState(() => typeof window === 'undefined' ? null : new URLSearchParams(window.location.search).get('conector'));
  const [aberto, setAberto] = useState<string | null>(doLink);
  const [versaoFerramentas, setVersaoFerramentas] = useState(0);
  // o link vale uma vez: sai da URL para a lista não reabrir sozinha ao voltar para esta aba
  useEffect(() => {
    if (!doLink) return;
    const u = new URL(window.location.href); u.searchParams.delete('conector');
    window.history.replaceState(window.history.state, '', u.pathname + u.search + u.hash);
  }, [doLink]);
  const criar = async (ev: FormEvent) => {
    ev.preventDefault();
    const ok = await acao.rodar(() => pecas.criarConector({ nome: nome.trim(), url: url.trim(), ...(chave.trim() && valor ? { cabecalhos: { [chave.trim()]: valor } } : {}) }));
    if (ok) { setNome(''); setUrl(''); setChave(''); setValor(''); }
  };
  const testar = (id: string) => void acao.rodar(async () => {
    const r = await pecas.testarConector(id);
    setTeste(t => ({ ...t, [id]: r.ok ? `Funcionou: ${r.ferramentas.length} ferramenta(s).` : `Falhou: ${r.erro ?? 'sem detalhe'}` }));
    setVersaoFerramentas(v => v + 1); // o teste também confere a lista de ferramentas
  });
  return <Secao titulo="Conectores" texto="Apps e servidores que dão mais ferramentas aos bots. No servidor próprio, só endereços https públicos; os cabeçalhos (chaves de acesso) ficam guardados no servidor e nunca voltam para esta tela.">
    <AppsConectaveis aoConectar={() => void recarregar()} />
    <h3 className="pc-subtitulo">Outro servidor</h3>
    <form className="pc-form pc-form-coluna" onSubmit={ev => void criar(ev)}>
      <Input rotulo="Nome" value={nome} onChange={e => setNome(e.target.value)} maxLength={60} />
      <Input rotulo="Endereço (https)" value={url} onChange={e => setUrl(e.target.value)} placeholder="https://servidor.exemplo.com/mcp" />
      <div className="pc-linha"><label>Cabeçalho (opcional)<input value={chave} onChange={e => setChave(e.target.value)} placeholder="Authorization" /></label>
        <label>Valor<input type="password" value={valor} onChange={e => setValor(e.target.value)} autoComplete="off" /></label></div>
      <Button type="submit" variante="primario" tamanho="M" disabled={!nome.trim() || !url.trim() || acao.ocupado}>Adicionar conector</Button>{(!nome.trim() || !url.trim()) && <p className="pc-form-hint">Preencha o nome e o endereço do conector.</p>}
    </form>
    <Erro texto={acao.erro || erro} />
    {itens === null ? <p role="status">Carregando conectores…</p> : !itens.length ? <p className="pc-vazio">Nenhum conector ainda.</p> :
      <ul className="pc-lista">{itens.map(c => <li key={c.id}>
        <span><strong>{c.nome}</strong><p>{c.url}</p><small>{c.estado === 'ok' ? `Funcionando · ${c.n_ferramentas} ferramenta(s)` : c.estado === 'erro' ? `Com erro${c.ultimo_erro ? `: ${c.ultimo_erro}` : ''}` : c.estado === 'indisponivel' ? `Fora do ar agora${c.ultimo_erro ? `: ${c.ultimo_erro}` : ''}` : 'Ainda não testado'}{c.n_sem_classificacao ? ` · ${c.n_sem_classificacao} ferramenta(s) sem revisão` : ''}{c.tem_cabecalhos ? ' · com cabeçalhos' : ''}{!c.ativo ? ' · desligado' : ''}</small>
          {!!c.n_sem_classificacao && aberto !== c.id && <small><strong>As rotinas que usam este conector ficam paradas até você revisar as ferramentas.</strong></small>}
          {teste[c.id] && <small role="status">{teste[c.id]}</small>}</span>
        <span className="pc-acoes">
          <Button tamanho="M" variante="secundario" aria-expanded={aberto === c.id} aria-controls={aberto === c.id ? `ferramentas-${c.id}` : undefined} onClick={() => setAberto(aberto === c.id ? null : c.id)}>{aberto === c.id ? 'Ocultar ferramentas' : 'Ferramentas'}</Button>
          <Button tamanho="M" variante="secundario" disabled={acao.ocupado} onClick={() => testar(c.id)}>Testar</Button>
          <Button tamanho="M" variante="secundario" disabled={acao.ocupado} onClick={() => void acao.rodar(() => pecas.alterarConector(c.id, !c.ativo))}>{c.ativo ? 'Desligar' : 'Ligar'}</Button>
          <Button tamanho="M" variante="perigo" disabled={acao.ocupado} onClick={() => void acao.rodar(() => pecas.apagarConector(c.id))}>Remover</Button>
        </span>
        {aberto === c.id && <FerramentasConector conector={c} aoMudar={() => void recarregar()} versao={versaoFerramentas} focar={c.id === doLink} />}</li>)}</ul>}
  </Secao>;
}

export function SecaoHabilidades() {
  const { itens, erro, recarregar } = useLista(pecas.listarHabilidades);
  const acao = useAcao(recarregar);
  const [nome, setNome] = useState(''); const [descricao, setDescricao] = useState(''); const [conteudo, setConteudo] = useState('');
  const criar = async (ev: FormEvent) => { ev.preventDefault(); if (await acao.rodar(() => pecas.criarHabilidade({ nome: nome.trim(), descricao: descricao.trim(), corpo: conteudo }))) { setNome(''); setDescricao(''); setConteudo(''); } };
  return <Secao titulo="Habilidades" texto="Instruções reutilizáveis. Digite /Nome numa conversa para usar uma habilidade, ou @Nome para chamá-la dentro de um pedido.">
    <form className="pc-form pc-form-coluna" onSubmit={ev => void criar(ev)}>
      <Input rotulo="Nome" value={nome} onChange={e => setNome(e.target.value)} maxLength={40} />
      <Input rotulo="Para que serve" value={descricao} onChange={e => setDescricao(e.target.value)} maxLength={200} />
      <Textarea rotulo="Instruções" value={conteudo} onChange={e => setConteudo(e.target.value)} rows={5} />
      <Button type="submit" variante="primario" tamanho="M" disabled={!nome.trim() || !descricao.trim() || !conteudo.trim() || acao.ocupado}>Criar habilidade</Button>{(!nome.trim() || !descricao.trim() || !conteudo.trim()) && <p className="pc-form-hint">Preencha o nome, a descrição e as instruções.</p>}
    </form>
    <Erro texto={acao.erro || erro} />
    {itens === null ? <p role="status">Carregando habilidades…</p> : !itens.length ? <p className="pc-vazio">Nenhuma habilidade ainda.</p> :
      <ul className="pc-lista">{itens.map(h => <li key={h.id}><span><strong>/{h.nome}</strong><p>{h.descricao}</p><small>{h.origem === 'usuario' ? 'Você' : h.origem} · atualizada {quando(h.atualizada_em)}</small></span>
        <Button tamanho="M" variante="perigo" disabled={acao.ocupado} onClick={() => void acao.rodar(() => pecas.apagarHabilidade(h.id))}>Apagar</Button></li>)}</ul>}
  </Secao>;
}

export function SecaoTelegram() {
  const { itens, erro, recarregar } = useLista(pecas.listarCanaisExternos);
  const acao = useAcao(recarregar);
  const [codigo, setCodigo] = useState<pecas.CodigoVinculo | null>(null);
  const tg = itens?.find(c => c.canal === 'telegram');
  return <Secao titulo="Telegram" texto="Converse com a Sora pelo Telegram. Você gera um código aqui e manda ao bot da Sora.">
    <Erro texto={acao.erro || erro} />
    {itens === null ? <p role="status">Carregando…</p> : !tg || !tg.disponivel ? <p className="pc-vazio">O Telegram não está ligado neste servidor.</p> : <>
      <Button tamanho="M" variante="primario" disabled={acao.ocupado} onClick={() => void acao.rodar(async () => setCodigo(await pecas.gerarVinculoTelegram()))}>Gerar código de vínculo</Button>
      {codigo && <p className="pc-codigo" role="status">Envie ao bot: <code>{codigo.comando}</code> <small>(vale por {Math.round(codigo.expira_em_segundos / 60)} min)</small></p>}
      {!tg.vinculos.length ? <p className="pc-vazio">Nenhum chat vinculado.</p> :
        <ul className="pc-lista">{tg.vinculos.map(v => <li key={v.id}><span><strong>Chat {v.chat_id}</strong><small>Vinculado em {quando(v.criado_em)}</small></span>
          <Button tamanho="M" variante="perigo" disabled={acao.ocupado} onClick={() => void acao.rodar(() => pecas.removerVinculoTelegram(v.id))}>Desvincular</Button></li>)}</ul>}
    </>}
  </Secao>;
}

const ROTULO_PERFIL: Record<pecas.TipoPerfil, string> = { compartilhado: 'Compartilhado entre os bots', agente: 'Exclusivo de um bot', nomeado: 'Perfil nomeado' };

/** Aba aberta para o usuário entrar na conta: já assumida por ele; o login é salvo sozinho a cada 15 s. */
function AbaDeLogin({ abaId, aoEncerrar }: { abaId: string; aoEncerrar: () => void }) {
  const aba = useEquipe().abas[abaId];
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const agir = async (f: () => Promise<void>) => { setOcupado(true); setErro(''); try { await f(); aoEncerrar(); } catch (e) { setErro(mensagemDeErro(e)); } finally { setOcupado(false); } };
  return <div className="pc-aba" role="status" aria-label="Aba aberta para entrar">
    <p><strong>Aba aberta para você entrar</strong>{aba ? ` — ${aba.titulo || aba.url}` : ''}</p>
    <small>Entre na sua conta no navegador da Sora. O login é salvo sozinho a cada 15 segundos e nenhum bot mexe nessa aba enquanto ela é sua.</small>
    <span className="pc-acoes">
      <Button tamanho="M" variante="primario" disabled={ocupado} onClick={() => void agir(() => fecharAba(abaId))}>Concluir e fechar</Button>
      <Button tamanho="M" variante="secundario" disabled={ocupado} onClick={() => void agir(() => devolverAba(abaId))}>Devolver aos bots</Button>
    </span>
    <Erro texto={erro} />
  </div>;
}

const urlValida = (texto: string) => { const t = texto.trim().toLowerCase(); return t.startsWith('http://') || t.startsWith('https://'); };

function AbrirParaEntrar({ perfil, aoAbrir }: { perfil: pecas.PerfilNavegador; aoAbrir: (abaId: string) => void }) {
  const [url, setUrl] = useState('');
  const [erro, setErro] = useState('');
  const [abrindo, setAbrindo] = useState(false);
  const abrir = async (ev: FormEvent) => {
    ev.preventDefault(); setErro(''); setAbrindo(true);
    try {
      const aba = await pecas.abrirPerfilNavegador(perfil.perfil_id, url.trim());
      receberEventoEquipe({ tipo: 'navegador.aba', dados: aba });
      aoAbrir(String(aba.aba_id));
      setUrl('');
    } catch (e) { setErro(pecas.mensagemPerfil(e)); } finally { setAbrindo(false); }
  };
  return <form className="pc-form pc-abrir" onSubmit={ev => void abrir(ev)} aria-label={`Abrir ${perfil.nome} para entrar`}>
    <Input rotulo={`Site para entrar em “${perfil.nome}”`} value={url} onChange={e => setUrl(e.target.value)} placeholder="https://banco.com/entrar" inputMode="url" />
    <Button type="submit" tamanho="M" variante="secundario" disabled={!urlValida(url) || abrindo}>{abrindo ? 'Abrindo…' : 'Abrir para entrar'}</Button>
    <Erro texto={erro} />
  </form>;
}

export function SecaoNavegador() {
  const { itens, erro, recarregar } = useLista(pecas.listarPerfisNavegador);
  const acao = useAcao(recarregar);
  const [apagando, setApagando] = useState<pecas.PerfilNavegador | null>(null);
  const [nome, setNome] = useState('');
  const [erroCriar, setErroCriar] = useState('');
  const [abas, setAbas] = useState<Record<string, string>>({}); // perfil_id → aba aberta para login
  const apagar = async () => { if (apagando && await acao.rodar(() => pecas.apagarPerfilNavegador(apagando.perfil_id))) setApagando(null); };
  const criar = async (ev: FormEvent) => {
    ev.preventDefault(); setErroCriar('');
    try { await pecas.criarPerfilNavegador(nome.trim()); setNome(''); await recarregar(); } catch (e) { setErroCriar(pecas.mensagemPerfil(e, true)); }
  };
  return <Secao titulo="Navegador" texto="Perfis com login salvo para os bots usarem sites em seu nome. Crie um perfil, abra um site para entrar na sua conta e escolha qual bot usa qual perfil. Um bot só abre um site novo num perfil com login depois da sua aprovação; aqui você vê o que já aprovou e pode revogar. Senhas e cookies nunca aparecem nesta tela.">
    <form className="pc-form" onSubmit={ev => void criar(ev)} aria-label="Criar perfil">
      <Input rotulo="Novo perfil" value={nome} onChange={e => setNome(e.target.value)} maxLength={60} placeholder="Ex.: Trabalho" />
      <Button type="submit" variante="primario" tamanho="M" disabled={!nome.trim()}>Criar perfil</Button>
    </form>
    <Erro texto={erroCriar || acao.erro || erro} />
    {itens === null ? <p role="status">Carregando perfis…</p> : !itens.length ? <p className="pc-vazio">Nenhum perfil com login salvo ainda. Crie um perfil acima, abra um site para entrar na conta e ele passa a ser usado pelos bots que você escolher.</p> :
      <ul className="pc-lista">{itens.map(p => <li key={p.perfil_id}>
        <span><strong>{p.nome}</strong><small>{ROTULO_PERFIL[p.tipo]}</small>
          {p.dominios_aprovados.length === 0 ? <small>Nenhum domínio aprovado ainda.</small> :
            <ul className="pc-dominios" aria-label={`Domínios aprovados em ${p.nome}`}>{p.dominios_aprovados.map(d => <li key={d}><code>{d}</code>
              <button type="button" aria-label={`Revogar ${d} em ${p.nome}`} disabled={acao.ocupado} onClick={() => void acao.rodar(() => pecas.revogarDominioPerfil(p.perfil_id, d))}>Revogar</button></li>)}</ul>}
          {p.tipo === 'nomeado' && (abas[p.perfil_id]
            ? <AbaDeLogin abaId={abas[p.perfil_id]} aoEncerrar={() => { setAbas(a => { const { [p.perfil_id]: _, ...resto } = a; return resto; }); void recarregar(); }} />
            : <AbrirParaEntrar perfil={p} aoAbrir={id => setAbas(a => ({ ...a, [p.perfil_id]: id }))} />)}
        </span>
        <span className="pc-acoes"><Button tamanho="M" variante="perigo" disabled={acao.ocupado} onClick={() => setApagando(p)}>Apagar perfil</Button></span></li>)}</ul>}
    <Modal open={!!apagando} onClose={() => { if (!acao.ocupado) setApagando(null); }} title="Apagar este perfil?" description="O login e os domínios aprovados serão apagados." size="sm"
      footer={<div className="cfg-modal-actions"><Button disabled={acao.ocupado} onClick={() => setApagando(null)}>Cancelar</Button><Button variante="perigo" carregando={acao.ocupado} onClick={() => void apagar()}>Apagar perfil</Button></div>}>
      <p className="cfg-modal-copy">{apagando?.tipo === 'nomeado' ? `Os bots que usavam “${apagando.nome}” voltam ao perfil compartilhado. ` : ''}Para usar esse login de novo, será preciso entrar na conta outra vez.</p>
      <Erro texto={acao.erro} />
    </Modal>
  </Secao>;
}
