// Rotas de Configurações da etapa 4 (contrato em .maestri/contrato-etapa4.md): memória (Âncora),
// rotinas, conectores MCP, habilidades e Telegram (Relógio). Sem estado global: cada seção carrega e recarrega a sua lista.
import { useSyncExternalStore } from 'react';
import { api, ehErroApi, mensagemDeErro } from '../api/cliente';

export interface Memoria { id: string; agente_id: string | null; conteudo: string; tipo: string; origem: string; travada: boolean; criada_em: string }
export const listarMemorias = () => api.get<Memoria[]>('/v1/memorias');
export const criarMemoria = (conteudo: string, agenteId?: string) => api.post<Memoria>('/v1/memorias', { conteudo, ...(agenteId ? { agente_id: agenteId } : {}) });
export const apagarMemoria = (id: string) => api.delete<void>(`/v1/memorias/${id}`);
export const editarMemoria = (id: string, conteudo: string) => api.patch<Memoria>(`/v1/memorias/${id}`, { conteudo });
export const listarMemoriasDoAgente = (agenteId: string) => api.get<Memoria[]>('/v1/memorias').then(l => l.filter(m => m.agente_id === agenteId));

// ── Avisos "Guardei isto" (evento SSE memoria.criada): ficam até o usuário dispensar ou desfazer ──
export interface AvisoMemoria { memoriaId: string; agenteId: string; conversaId: string | null; texto: string }
let avisos: AvisoMemoria[] = [];
const ouvintesAvisos = new Set<() => void>();
const definirAvisos = (p: AvisoMemoria[]) => { avisos = p; ouvintesAvisos.forEach(f => f()); };
export function receberMemoriaCriada(d: Record<string, unknown>): void {
  const memoriaId = typeof d.memoria_id === 'string' ? d.memoria_id : '', agenteId = typeof d.agente_id === 'string' ? d.agente_id : '';
  if (!memoriaId || !agenteId || avisos.some(a => a.memoriaId === memoriaId)) return;
  definirAvisos([...avisos, { memoriaId, agenteId, conversaId: typeof d.conversa_id === 'string' ? d.conversa_id : null, texto: typeof d.texto === 'string' ? d.texto : '' }].slice(-5));
}
export const dispensarAvisoMemoria = (memoriaId: string) => definirAvisos(avisos.filter(a => a.memoriaId !== memoriaId));
export const reiniciarAvisosMemoria = () => definirAvisos([]);
export function useAvisosMemoria(agenteId?: string): AvisoMemoria[] {
  const todos = useSyncExternalStore(fn => { ouvintesAvisos.add(fn); return () => { ouvintesAvisos.delete(fn); }; }, () => avisos, () => avisos);
  return agenteId ? todos.filter(a => a.agenteId === agenteId) : todos;
}

export interface Rotina {
  id: string; agente_id: string | null; conversa_id: string | null; titulo: string; pedido: string; tipo: 'unico' | 'cron' | 'intervalo'; expressao: string | null; fuso: string | null;
  proxima_execucao: string | null; ultima_execucao: string | null; silencioso: boolean; ativa: boolean; ultimo_status: string | null; criada_em: string;
  /** Onda 3: o resultado segue para este bot, com este pedido. */
  seguinte_agente_id?: string | null; seguinte_pedido?: string | null;
}
export interface ExecucaoRotina { id: string; rotina_id: string; iniciada_em: string; concluida_em: string | null; status: 'executando' | 'enviada' | 'silenciosa' | 'falhou'; resumo: string | null; erro: string | null; mensagem_id: string | null; origem?: 'agenda' | 'manual' | 'webhook';
  repasse_status?: 'aguardando' | 'executando' | 'enviada' | 'silenciosa' | 'falhou' | null; repasse_erro?: string | null; repasse_mensagem_id?: string | null }
export interface NovaRotina { agente_id?: string; titulo: string; pedido: string; silencioso?: boolean; fuso?: string; cron?: string; a_cada?: number; unidade?: 'minutos' | 'horas' | 'dias'; daqui_minutos?: number; /** data e hora de uma execução única (ISO) */ em?: string }
export const listarRotinas = () => api.get<Rotina[]>('/v1/rotinas');
export const listarRotinasDoAgente = (agenteId: string) => api.get<Rotina[]>(`/v1/rotinas?agente_id=${encodeURIComponent(agenteId)}`);
export const ultimasExecucoes = (id: string) => api.get<ExecucaoRotina[]>(`/v1/rotinas/${id}/execucoes?limite=5`);
export const criarRotina = (r: NovaRotina) => api.post<Rotina>('/v1/rotinas', r);
export const alterarRotina = (id: string, patch: Partial<Pick<Rotina, 'titulo' | 'pedido' | 'silencioso' | 'ativa' | 'seguinte_agente_id' | 'seguinte_pedido'>>) => api.patch<Rotina>(`/v1/rotinas/${id}`, patch);
export const apagarRotina = (id: string) => api.delete<void>(`/v1/rotinas/${id}`);
export const executarRotina = (id: string) => api.post<{ execucao_id: string }>(`/v1/rotinas/${id}/executar`);
export const execucoesDaRotina = (id: string) => api.get<ExecucaoRotina[]>(`/v1/rotinas/${id}/execucoes?limite=20`);

export interface Conector {
  id: string; nome: string; url: string; ativo: boolean; tem_cabecalhos: boolean;
  /** `indisponivel` (Fase 1): o servidor do conector não respondeu ou o login venceu; o conector continua na lista. */
  estado: 'desconhecido' | 'ok' | 'erro' | 'indisponivel'; n_ferramentas: number; ultimo_erro: string | null; criado_em: string;
  /** Fase 1 (PR 5b): ferramentas ainda não revisadas; enquanto houver, as rotinas com este conector ficam paradas. */
  n_sem_classificacao?: number;
  /** Fase 1 (PR 5b): quando a lista de ferramentas foi conferida no servidor do conector. */
  verificado_em?: string | null;
}
export const listarConectores = () => api.get<Conector[]>('/v1/conectores');
export const criarConector = (c: { nome: string; url: string; cabecalhos?: Record<string, string> }) => api.post<Conector>('/v1/conectores', c);
export const alterarConector = (id: string, ativo: boolean) => api.patch<Conector>(`/v1/conectores/${id}`, { ativo });
export const apagarConector = (id: string) => api.delete<void>(`/v1/conectores/${id}`);
export const testarConector = (id: string) => api.post<{ ok: boolean; ferramentas: string[]; erro: string | null }>(`/v1/conectores/${id}/testar`);

export interface Habilidade { id: string; nome: string; descricao: string; corpo: string; origem: string; criada_em: string; atualizada_em: string }
export const listarHabilidades = () => api.get<Habilidade[]>('/v1/habilidades');
export const criarHabilidade = (h: { nome: string; descricao: string; corpo: string }) => api.post<Habilidade>('/v1/habilidades', h);
export const alterarHabilidade = (id: string, h: { descricao?: string; corpo?: string }) => api.patch<Habilidade>(`/v1/habilidades/${id}`, h);
export const apagarHabilidade = (id: string) => api.delete<void>(`/v1/habilidades/${id}`);

export interface CanalExterno { canal: 'telegram'; disponivel: boolean; vinculos: { id: string; chat_id: string; criado_em: string }[] }
export interface CodigoVinculo { codigo: string; expira_em_segundos: number; comando: string }
export const listarCanaisExternos = () => api.get<CanalExterno[]>('/v1/canais');
export const gerarVinculoTelegram = () => api.post<CodigoVinculo>('/v1/canais/telegram/vinculo');
export const removerVinculoTelegram = (id: string) => api.delete<void>(`/v1/canais/telegram/vinculos/${id}`);

// ── Pendências do agente (Âncora): lista própria do agente, não acorda ninguém ────────────
export type StatusPendencia = 'aberta' | 'estacionada' | 'concluida';
export interface PendenciaAgente { id: string; agente_id: string; titulo: string; notas: string; status: StatusPendencia; criada_em: string; atualizada_em: string }
export const listarPendenciasDoAgente = (agenteId: string) => api.get<PendenciaAgente[]>(`/v1/agentes/${agenteId}/pendencias?incluir_concluidas=true`);
export const criarPendenciaDoAgente = (agenteId: string, p: { titulo: string; notas?: string; status?: 'aberta' | 'estacionada' }) => api.post<PendenciaAgente>(`/v1/agentes/${agenteId}/pendencias`, p);
export const alterarPendenciaDoAgente = (id: string, patch: { titulo?: string; notas?: string; status?: StatusPendencia }) => api.patch<PendenciaAgente>(`/v1/pendencias/${id}`, patch);
export const apagarPendenciaDoAgente = (id: string) => api.delete<void>(`/v1/pendencias/${id}`);

export const LIMITE_PENDENCIAS_ABERTAS = 100;
const MSG_LIMITE = `Este agente já tem ${LIMITE_PENDENCIAS_ABERTAS} pendências abertas. Conclua ou apague alguma antes de criar outra.`;
/** O servidor responde 409 com um texto genérico; aqui o aviso diz o limite e o que fazer. */
export const mensagemPendencia = (e: unknown): string => ehErroApi(e) && e.status === 409 ? MSG_LIMITE : mensagemDeErro(e);

// ── Perfis do navegador (Leme): login salvo e domínios aprovados; nunca voltam cookies ────
export type TipoPerfil = 'compartilhado' | 'agente' | 'nomeado';
export interface PerfilNavegador { perfil_id: string; nome: string; tipo: TipoPerfil; dominios_aprovados: string[]; criado_em: string; atualizado_em: string }
export const listarPerfisNavegador = () => api.get<PerfilNavegador[]>('/v1/navegador/perfis');
export const apagarPerfilNavegador = (id: string) => api.delete<void>(`/v1/navegador/perfis/${id}`);
export const revogarDominioPerfil = (id: string, dominio: string) => api.delete<void>(`/v1/navegador/perfis/${id}/dominios/${encodeURIComponent(dominio)}`);

export const criarPerfilNavegador = (nome: string) => api.post<PerfilNavegador>('/v1/navegador/perfis', { nome });
/** Abre uma aba já assumida pelo usuário no perfil, para ele entrar na conta; devolve o estado da aba. */
export const abrirPerfilNavegador = (id: string, url: string, agenteId?: string) =>
  api.post<Record<string, unknown>>(`/v1/navegador/perfis/${id}/abrir`, { url, ...(agenteId ? { agente_id: agenteId } : {}) });
export type TipoNavegadorAgente = 'efemero' | 'compartilhado' | 'perfil' | 'agente';
export interface NavegadorDoAgente { agente_id: string; tipo: TipoNavegadorAgente; perfil_id: string | null; perfil_nome: string | null }
export const lerNavegadorDoAgente = (agenteId: string) => api.get<NavegadorDoAgente>(`/v1/agentes/${agenteId}/navegador`);
export const definirNavegadorDoAgente = (agenteId: string, tipo: Exclude<TipoNavegadorAgente, 'agente'>, perfilId?: string) =>
  api.put<NavegadorDoAgente>(`/v1/agentes/${agenteId}/navegador`, { tipo, ...(perfilId ? { perfil_id: perfilId } : {}) });

/** Mensagens próprias de perfis: o 409 do servidor pode ser nome repetido ou limite; o 503 é o navegador fora do ar. */
export function mensagemPerfil(e: unknown, aoCriar = false): string {
  if (ehErroApi(e) && e.status === 409 && aoCriar) return 'Já existe um perfil com esse nome ou você chegou ao limite de perfis. Escolha outro nome ou apague um perfil.';
  if (ehErroApi(e) && e.status === 503) return 'O navegador da Sora não respondeu agora. Tente de novo em instantes.';
  return mensagemDeErro(e);
}

// ── Busca nas mensagens (Ctrl+K): GET /v1/busca ──────────────────────────────────────────
export interface ResultadoBusca {
  tipo: 'conversa' | 'grupo'; mensagem_id: string; conversa_id: string | null; grupo_id: string | null; seq: number | null; agente_id: string | null;
  titulo: string; arquivado: boolean; autor: 'usuario' | 'sora' | 'agente' | 'sistema'; autor_nome: string; trecho: string; destaques: [number, number][]; criada_em: string;
}
export const buscarMensagens = (q: string, limite = 8, sinal?: AbortSignal) =>
  api.get<{ consulta: string; resultados: ResultadoBusca[] }>(`/v1/busca?q=${encodeURIComponent(q)}&limite=${limite}`, sinal ? { signal: sinal } : undefined).then(r => r.resultados);
/** Rota onde a mensagem mora; o hash #msg-ID é a dica para rolar até ela (quando a tela suportar). */
export const rotaDoResultado = (r: ResultadoBusca): string =>
  `${r.tipo === 'grupo' && r.grupo_id ? `/grupos/${r.grupo_id}` : r.agente_id ? `/bots/${r.agente_id}` : '/'}#msg-${r.mensagem_id}`;
