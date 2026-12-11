// Classificação das ferramentas de cada conector (Fase 1, PR 5c). Contrato no STATUS.md
// ("Contrato da API de políticas") e esquema de `politicas_ferramenta_mcp` (migração 0028):
//   GET  /v1/conectores/{id}/ferramentas                  → lista guardada, sem ir à rede
//   POST /v1/conectores/{id}/ferramentas/atualizar        → busca a lista de novo no servidor do conector
//   PUT  /v1/conectores/{id}/ferramentas/{ferramenta}     → {politica, assinatura, confirmar_escrita?}
//        404 (não existe) · 409 (assinatura velha: a ferramenta mudou) · 422 (escrita em rotina sem confirmar)
// Os campos de cada ferramenta são os da tabela; nenhum outro é presumido.
import { api, ehErroApi } from './cliente';

/** `revisor` é o padrão de toda ferramenta nova ("ainda não revisada"): cada uso passa pela conferência. */
export type PoliticaFerramenta = 'revisor' | 'leitura' | 'precisa_de_voce' | 'liberada_em_rotina';
/** As três escolhas do usuário; `revisor` só existe como estado inicial. */
export type EscolhaFerramenta = Exclude<PoliticaFerramenta, 'revisor'>;

export interface FerramentaConector {
  /** Nome original da ferramenta no servidor do conector (também é a chave do PUT). */
  ferramenta: string;
  politica: PoliticaFerramenta;
  /** O que o nome e as anotações da ferramenta sugerem. Só sugere: nunca libera nada sozinho. */
  sugestao: PoliticaFerramenta | null;
  /** Assinatura da descrição e dos parâmetros; volta no PUT para o servidor saber se a ferramenta mudou. */
  assinatura: string;
  confirmada_pelo_usuario: boolean;
  visto_em: string | null;
  atualizado_em: string | null;
}

export interface MudancaFerramenta { politica: EscolhaFerramenta; assinatura: string; confirmar_escrita?: boolean }

const base = (conectorId: string) => `/v1/conectores/${encodeURIComponent(conectorId)}/ferramentas`;

export const listarFerramentasDoConector = (conectorId: string) => api.get<FerramentaConector[]>(base(conectorId));
export const atualizarFerramentasDoConector = (conectorId: string) => api.post<unknown>(`${base(conectorId)}/atualizar`);
export const classificarFerramenta = (conectorId: string, ferramenta: string, mudanca: MudancaFerramenta) =>
  api.put<unknown>(`${base(conectorId)}/${encodeURIComponent(ferramenta)}`, mudanca);

/** Uma ferramenta "escreve" quando nada indica que ela só lê. Na dúvida, pede a confirmação. */
export const ferramentaEscreve = (f: Pick<FerramentaConector, 'sugestao'>) => f.sugestao !== 'leitura';

/** Liberar uma ferramenta que escreve para rodar sozinha exige a confirmação explícita do usuário. */
export const precisaConfirmarEscrita = (f: Pick<FerramentaConector, 'sugestao'>, politica: EscolhaFerramenta) =>
  politica === 'liberada_em_rotina' && ferramentaEscreve(f);

export type FalhaClassificacao = 'mudou' | 'sumiu' | 'pede_confirmacao' | 'outra';
/** Traduz a resposta de erro do PUT para o que a tela faz em seguida. */
export function falhaDaClassificacao(e: unknown): FalhaClassificacao {
  if (!ehErroApi(e)) return 'outra';
  if (e.status === 409) return 'mudou';
  if (e.status === 404) return 'sumiu';
  if (e.status === 422) return 'pede_confirmacao';
  return 'outra';
}
