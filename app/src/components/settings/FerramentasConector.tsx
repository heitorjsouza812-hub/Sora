// Lista das ferramentas de um conector, com a escolha de como os bots podem usar cada uma
// (Fase 1, PR 5c). Toda ferramenta nova chega "Ainda não revisada": cada uso passa por uma
// conferência e as rotinas com o conector ficam paradas até o usuário escolher. O nome da
// ferramenta só sugere; quem decide é o usuário. Contrato: app/src/api/conectores.ts.
//
// A escolha só vale depois de "Salvar": no Windows, a seta do teclado num campo de escolha
// fechado já troca o valor, e gravar na hora liberaria uma ferramenta sem querer.
import { useCallback, useEffect, useRef, useState } from 'react';
import { mensagemDeErro } from '../../api/cliente';
import {
  atualizarFerramentasDoConector, classificarFerramenta, falhaDaClassificacao, ferramentaEscreve, listarFerramentasDoConector,
  precisaConfirmar, type EscolhaFerramenta, type FerramentaConector,
} from '../../api/conectores';
import type { Conector } from '../../state/pecas';
import { Button } from '../base';
import { Modal } from '../overlay';

const ROTULO_ESCOLHA: Record<EscolhaFerramenta, string> = {
  leitura: 'Leitura',
  precisa_de_voce: 'Precisa de você',
  liberada_em_rotina: 'Liberada em rotina',
};
const ROTULO_SEM_REVISAO = 'Ainda não revisada';

const EXPLICACAO: Record<FerramentaConector['politica'], string> = {
  revisor: 'Cada uso passa por uma conferência antes de rodar. Nas rotinas, não roda.',
  leitura: 'Só consulta. Roda na conversa sem pedir sua permissão.',
  precisa_de_voce: 'Pede sua permissão a cada uso.',
  liberada_em_rotina: 'Roda sozinha, também nas rotinas, sem pedir sua permissão.',
};

const quando = (iso: string | null | undefined) => iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '';
const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

/** Aviso das rotinas paradas dentro da lista. */
const avisoRotinasParadas = (n: number) =>
  `${plural(n, 'ferramenta ainda sem revisão', 'ferramentas ainda sem revisão')}. As rotinas que usam este conector ficam paradas até você escolher uma opção para cada uma.`;

function sugestaoLegivel(f: FerramentaConector): string {
  if (f.politica !== 'revisor' || !f.sugestao) return '';
  return f.sugestao === 'leitura' ? ' Pelo nome, parece só consultar.' : ' Pelo nome, pode mudar coisas.';
}

interface Props {
  conector: Conector;
  /** Recarrega a lista de conectores (a contagem de ferramentas sem revisão muda). */
  aoMudar: () => void;
  /** Muda quando algo fora daqui (ex.: "Testar") pode ter trazido ferramentas novas. */
  versao?: number;
  /** Rola até a lista ao abrir (link vindo de uma rotina parada). */
  focar?: boolean;
}

export function FerramentasConector({ conector, aoMudar, versao = 0, focar = false }: Props) {
  const [itens, setItens] = useState<FerramentaConector[] | null>(null);
  const [leituraFalhou, setLeituraFalhou] = useState(false);
  const [rascunho, setRascunho] = useState<Record<string, EscolhaFerramenta>>({});
  const [erro, setErro] = useState('');
  const [aviso, setAviso] = useState('');
  const [atualizando, setAtualizando] = useState(false);
  const [salvando, setSalvando] = useState<string | null>(null);
  const [confirmando, setConfirmando] = useState<{ f: FerramentaConector; politica: EscolhaFerramenta } | null>(null);
  const raiz = useRef<HTMLDivElement>(null);
  const campos = useRef(new Map<string, HTMLSelectElement>());
  const id = conector.id;

  /** Relê a lista guardada (sem ir ao conector). Devolve se conseguiu. */
  const recarregar = useCallback(async () => {
    try { setItens(await listarFerramentasDoConector(id)); setLeituraFalhou(false); setErro(''); return true; }
    catch (e) { setErro(mensagemDeErro(e)); setLeituraFalhou(true); return false; }
  }, [id]);

  useEffect(() => {
    let vivo = true;
    listarFerramentasDoConector(id)
      .then(l => { if (vivo) { setItens(l); setLeituraFalhou(false); setErro(''); } })
      .catch(e => { if (vivo) { setErro(mensagemDeErro(e)); setLeituraFalhou(true); } });
    return () => { vivo = false; };
  }, [id, versao]);
  useEffect(() => { if (focar) raiz.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }); }, [focar]);

  const descartar = (nome: string) => setRascunho(r => { const { [nome]: _, ...resto } = r; return resto; });

  const atualizar = async () => {
    setAtualizando(true); setErro(''); setAviso('');
    try {
      await atualizarFerramentasDoConector(id);
      if (await recarregar()) setAviso('Lista atualizada.');
      aoMudar();
    } catch (e) { setErro(mensagemDeErro(e)); }
    finally { setAtualizando(false); }
  };

  const enviar = async (f: FerramentaConector, politica: EscolhaFerramenta, confirmar: boolean) => {
    setSalvando(f.ferramenta); setErro(''); setAviso('');
    try {
      await classificarFerramenta(id, f.ferramenta, { politica, assinatura: f.assinatura, ...(confirmar ? { confirmar_escrita: true } : {}) });
      descartar(f.ferramenta); setSalvando(null); setConfirmando(null);
      setAviso(`“${f.ferramenta}” agora está em “${ROTULO_ESCOLHA[politica]}”.`);
      requestAnimationFrame(() => campos.current.get(f.ferramenta)?.focus()); // o foco volta ao campo, não se perde
      await recarregar();
      aoMudar();
    } catch (e) {
      const falha = falhaDaClassificacao(e);
      if (falha === 'mudou' || falha === 'sumiu') {
        descartar(f.ferramenta); setConfirmando(null);
        setAviso(falha === 'mudou'
          ? `A ferramenta “${f.ferramenta}” mudou desde a última vez. A lista foi recarregada: confira e escolha de novo.`
          : `A ferramenta “${f.ferramenta}” não existe mais neste conector. A lista foi recarregada.`);
        await recarregar();
        aoMudar();
      } else {
        setErro(mensagemDeErro(e)); // com a confirmação aberta, o erro aparece dentro dela
      }
    } finally { setSalvando(null); }
  };

  const salvar = (f: FerramentaConector) => {
    const politica = rascunho[f.ferramenta];
    if (!politica || politica === f.politica) return;
    if (precisaConfirmar(politica)) { setErro(''); setAviso(''); setConfirmando({ f, politica }); return; }
    void enviar(f, politica, false);
  };

  const semRevisao = itens ? itens.filter(f => f.politica === 'revisor').length : (conector.n_sem_classificacao ?? 0);
  const ocupado = atualizando || salvando !== null;

  return <div ref={raiz} className="pc-ferramentas" id={`ferramentas-${id}`} role="region" aria-label={`Ferramentas de ${conector.nome}`}>
    <p className="pc-form-hint">Escolha como os bots podem usar cada ferramenta e toque em Salvar.{conector.verificado_em ? ` Lista conferida em ${quando(conector.verificado_em)}.` : ''}</p>
    {conector.estado === 'indisponivel' && <p className="pc-form-hint"><strong>Fora do ar agora.</strong> Esta é a última lista que a Sora conferiu.</p>}
    {semRevisao > 0 && <p className="pc-form-hint"><strong>{avisoRotinasParadas(semRevisao)}</strong></p>}
    <span className="pc-acoes"><Button tamanho="M" variante="secundario" carregando={atualizando} disabled={ocupado} onClick={() => void atualizar()}>Atualizar lista</Button></span>
    {aviso && <p className="pc-form-hint" role="status">{aviso}</p>}
    {erro && !confirmando && <p className="pc-erro" role="alert">{erro}</p>}
    {itens === null ? (leituraFalhou ? null : <p role="status">Carregando ferramentas…</p>)
      : !itens.length ? <p className="pc-vazio">Nenhuma ferramenta conhecida ainda. Use “Atualizar lista” para buscar no conector.</p>
        : <ul className="pc-lista">{itens.map(f => {
          const escolhida = rascunho[f.ferramenta];
          const pendente = !!escolhida && escolhida !== f.politica;
          return <li key={f.ferramenta} data-sem-revisao={f.politica === 'revisor'}>
            <span><strong>{f.ferramenta}</strong><small>{f.politica === 'revisor' ? `${ROTULO_SEM_REVISAO}. ` : ''}{EXPLICACAO[f.politica]}{sugestaoLegivel(f)}</small>
              {pendente && <small>Ao salvar: {EXPLICACAO[escolhida]}</small>}</span>
            <span className="pc-acoes">
              <span className="pc-campo-select">
                <select aria-label={`Como os bots usam ${f.ferramenta}`} value={escolhida ?? f.politica}
                  ref={el => { if (el) campos.current.set(f.ferramenta, el); else campos.current.delete(f.ferramenta); }}
                  onChange={e => { const v = e.target.value as EscolhaFerramenta; if (v === f.politica) descartar(f.ferramenta); else setRascunho(r => ({ ...r, [f.ferramenta]: v })); }}>
                  {f.politica === 'revisor' && <option value="revisor" disabled>{ROTULO_SEM_REVISAO}</option>}
                  {(Object.keys(ROTULO_ESCOLHA) as EscolhaFerramenta[]).map(p => <option key={p} value={p}>{ROTULO_ESCOLHA[p]}</option>)}
                </select>
              </span>
              {pendente && <>
                <Button tamanho="M" variante="primario" aria-label={`Salvar ${f.ferramenta}`} carregando={salvando === f.ferramenta} disabled={ocupado} onClick={() => salvar(f)}>Salvar</Button>
                <Button tamanho="M" variante="fantasma" aria-label={`Desfazer ${f.ferramenta}`} disabled={salvando === f.ferramenta} onClick={() => descartar(f.ferramenta)}>Desfazer</Button>
              </>}
            </span>
          </li>;
        })}</ul>}
    <Modal open={!!confirmando} onClose={() => { if (salvando === null) setConfirmando(null); }} size="sm"
      title="Liberar nas rotinas?"
      description={confirmando ? (ferramentaEscreve(confirmando.f)
        ? `“${confirmando.f.ferramenta}” pode mudar coisas em ${conector.nome}.`
        : `“${confirmando.f.ferramenta}” diz que só consulta, mas quem informa isso é o próprio ${conector.nome}.`) : undefined}
      footer={<div className="cfg-modal-actions">
        <Button disabled={salvando !== null} onClick={() => setConfirmando(null)}>Cancelar</Button>
        <Button variante="perigo" carregando={salvando !== null} onClick={() => { if (confirmando) void enviar(confirmando.f, confirmando.politica, true); }}>Liberar mesmo assim</Button>
      </div>}>
      <p className="cfg-modal-copy">Liberada, ela roda sozinha nas rotinas, sem pedir sua permissão, mesmo quando você não estiver olhando. Para decidir a cada uso, escolha “{ROTULO_ESCOLHA.precisa_de_voce}”.</p>
      {erro && <p className="pc-erro" role="alert">{erro}</p>}
    </Modal>
  </div>;
}
