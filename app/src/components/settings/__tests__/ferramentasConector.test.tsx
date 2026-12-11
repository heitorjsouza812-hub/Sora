import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() }));
vi.mock('../../../api/cliente', async (importar) => ({ ...(await importar<typeof import('../../../api/cliente')>()), api }));
vi.mock('../../mascot', () => ({ SoraOrb: () => <span /> }));

import { ErroApi } from '../../../api/cliente';
import type { FerramentaConector } from '../../../api/conectores';
import { SecaoConectores } from '../SecoesPecas';

const conector = (extra: Record<string, unknown> = {}) => ({
  id: 'c1', nome: 'Docs', url: 'https://docs.exemplo.com/mcp', ativo: true, tem_cabecalhos: false, estado: 'ok', n_ferramentas: 3,
  ultimo_erro: null, criado_em: '2026-12-01T10:00:00Z', n_sem_classificacao: 2, verificado_em: '2026-12-10T12:00:00Z', ...extra,
});
const ferramenta = (nome: string, extra: Partial<FerramentaConector> = {}): FerramentaConector => ({
  ferramenta: nome, politica: 'revisor', sugestao: null, assinatura: `ass-${nome}`, confirmada_pelo_usuario: false,
  visto_em: '2026-12-10T12:00:00Z', atualizado_em: '2026-12-10T12:00:00Z', ...extra,
});

let conectores: ReturnType<typeof conector>[];
let ferramentas: FerramentaConector[];

beforeEach(() => {
  conectores = [conector()];
  ferramentas = [
    ferramenta('listar_pastas', { sugestao: 'leitura' }),
    ferramenta('apagar_arquivo', { sugestao: 'precisa_de_voce' }),
    ferramenta('ler_documento', { politica: 'leitura', sugestao: 'leitura', confirmada_pelo_usuario: true }),
  ];
  api.get.mockImplementation(async (caminho: string) => {
    if (caminho === '/v1/conectores/apps') return [];
    if (caminho === '/v1/conectores') return conectores;
    if (caminho === '/v1/conectores/c1/ferramentas') return ferramentas;
    throw new Error(`rota inesperada: ${caminho}`);
  });
  api.put.mockResolvedValue({});
  api.post.mockResolvedValue({});
});
afterEach(() => { Object.values(api).forEach(f => f.mockReset()); window.history.replaceState(null, '', '/'); });

const chamadasGet = (caminho: string) => api.get.mock.calls.filter(([c]) => c === caminho).length;

async function abrirFerramentas() {
  render(<SecaoConectores />);
  await screen.findByText('Docs');
  fireEvent.click(screen.getByRole('button', { name: 'Ferramentas' }));
  return screen.findByRole('region', { name: 'Ferramentas de Docs' });
}

describe('Conectores → ferramentas de cada conector', () => {
  it('mostra na linha do conector quantas faltam revisar e que as rotinas estão paradas', async () => {
    render(<SecaoConectores />);
    expect(await screen.findByText(/2 ferramenta\(s\) sem revisão/)).toBeTruthy();
    expect(screen.getByText(/rotinas que usam este conector ficam paradas/)).toBeTruthy();
    expect(chamadasGet('/v1/conectores/c1/ferramentas')).toBe(0); // a lista só carrega ao abrir
  });

  it('conector fora do ar continua na lista, com "Fora do ar agora"', async () => {
    conectores = [conector({ estado: 'indisponivel', ultimo_erro: 'Precisa conectar de novo', n_sem_classificacao: 0 })];
    render(<SecaoConectores />);
    expect(await screen.findByText(/Fora do ar agora: Precisa conectar de novo/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Ferramentas' }));
    const lista = await screen.findByRole('region', { name: 'Ferramentas de Docs' });
    expect(within(lista).getByText(/Esta é a última lista que a Sora conferiu/)).toBeTruthy();
    expect(within(lista).queryByText(/ficam paradas/)).toBeTruthy(); // a lista ainda tem ferramentas sem revisão
  });

  it('abre a lista com as três escolhas e o estado "Ainda não revisada"', async () => {
    const lista = await abrirFerramentas();
    expect(screen.getByRole('button', { name: 'Ocultar ferramentas' }).getAttribute('aria-expanded')).toBe('true');
    await within(lista).findByText('listar_pastas');
    const select = within(lista).getByLabelText('Como os bots usam listar_pastas') as HTMLSelectElement;
    expect(select.value).toBe('revisor');
    expect(Array.from(select.options).map(o => [o.textContent, o.disabled])).toEqual([
      ['Ainda não revisada', true], ['Leitura', false], ['Precisa de você', false], ['Liberada em rotina', false],
    ]);
    const lida = within(lista).getByLabelText('Como os bots usam ler_documento') as HTMLSelectElement;
    expect(lida.value).toBe('leitura');
    expect(Array.from(lida.options).map(o => o.textContent)).toEqual(['Leitura', 'Precisa de você', 'Liberada em rotina']);
    expect(within(lista).getByText(/2 ferramentas ainda sem revisão\. As rotinas que usam este conector ficam paradas/)).toBeTruthy();
    expect(within(lista).getByText(/Pelo nome, parece só consultar/)).toBeTruthy();
    expect(within(lista).getByText(/Pelo nome, pode mudar coisas/)).toBeTruthy();
    // nada de termo técnico visível
    expect(lista.textContent).not.toMatch(/MCP|polític|revisor|hash|assinatura|ass-/i);
  });

  it('trocar a escolha manda PUT com a assinatura e recarrega a lista e os conectores', async () => {
    const lista = await abrirFerramentas();
    await within(lista).findByText('listar_pastas');
    const antesConectores = chamadasGet('/v1/conectores');
    fireEvent.change(within(lista).getByLabelText('Como os bots usam listar_pastas'), { target: { value: 'leitura' } });
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/listar_pastas', { politica: 'leitura', assinatura: 'ass-listar_pastas' }));
    await waitFor(() => expect(chamadasGet('/v1/conectores/c1/ferramentas')).toBe(2));
    await waitFor(() => expect(chamadasGet('/v1/conectores')).toBe(antesConectores + 1));
  });

  it('"Liberada em rotina" numa ferramenta que escreve pede confirmação; Cancelar não muda nada', async () => {
    const lista = await abrirFerramentas();
    await within(lista).findByText('apagar_arquivo');
    fireEvent.change(within(lista).getByLabelText('Como os bots usam apagar_arquivo'), { target: { value: 'liberada_em_rotina' } });
    const dialogo = await screen.findByRole('dialog', { name: 'Liberar nas rotinas?' });
    expect(within(dialogo).getByText(/“apagar_arquivo” pode mudar coisas em Docs/)).toBeTruthy();
    expect(api.put).not.toHaveBeenCalled();
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Cancelar' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(api.put).not.toHaveBeenCalled();
    expect((within(lista).getByLabelText('Como os bots usam apagar_arquivo') as HTMLSelectElement).value).toBe('revisor');
  });

  it('confirmando, manda confirmar_escrita', async () => {
    const lista = await abrirFerramentas();
    await within(lista).findByText('apagar_arquivo');
    fireEvent.change(within(lista).getByLabelText('Como os bots usam apagar_arquivo'), { target: { value: 'liberada_em_rotina' } });
    const dialogo = await screen.findByRole('dialog', { name: 'Liberar nas rotinas?' });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Liberar mesmo assim' }));
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/apagar_arquivo',
      { politica: 'liberada_em_rotina', assinatura: 'ass-apagar_arquivo', confirmar_escrita: true }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('ferramenta que parece só ler vai direto; se o servidor pedir confirmação (422), abre o aviso', async () => {
    const lista = await abrirFerramentas();
    await within(lista).findByText('listar_pastas');
    api.put.mockRejectedValueOnce(new ErroApi(422, 'Confirme a escrita.'));
    fireEvent.change(within(lista).getByLabelText('Como os bots usam listar_pastas'), { target: { value: 'liberada_em_rotina' } });
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/listar_pastas', { politica: 'liberada_em_rotina', assinatura: 'ass-listar_pastas' }));
    const dialogo = await screen.findByRole('dialog', { name: 'Liberar nas rotinas?' });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Liberar mesmo assim' }));
    await waitFor(() => expect(api.put).toHaveBeenLastCalledWith('/v1/conectores/c1/ferramentas/listar_pastas',
      { politica: 'liberada_em_rotina', assinatura: 'ass-listar_pastas', confirmar_escrita: true }));
  });

  it('409 (a ferramenta mudou) avisa e recarrega a lista', async () => {
    const lista = await abrirFerramentas();
    await within(lista).findByText('listar_pastas');
    api.put.mockRejectedValueOnce(new ErroApi(409, 'Assinatura velha.'));
    fireEvent.change(within(lista).getByLabelText('Como os bots usam listar_pastas'), { target: { value: 'leitura' } });
    expect((await within(lista).findByRole('status')).textContent).toMatch(/“listar_pastas” mudou desde a última vez.*confira e escolha de novo/);
    expect(chamadasGet('/v1/conectores/c1/ferramentas')).toBe(2);
    expect(within(lista).queryByRole('alert')).toBeNull();
  });

  it('404 avisa que a ferramenta saiu e recarrega; outro erro mostra a mensagem do servidor', async () => {
    const lista = await abrirFerramentas();
    await within(lista).findByText('listar_pastas');
    api.put.mockRejectedValueOnce(new ErroApi(404, 'Não encontrada.'));
    fireEvent.change(within(lista).getByLabelText('Como os bots usam listar_pastas'), { target: { value: 'leitura' } });
    expect((await within(lista).findByRole('status')).textContent).toMatch(/não existe mais neste conector/);
    await waitFor(() => expect((within(lista).getByLabelText('Como os bots usam listar_pastas') as HTMLSelectElement).disabled).toBe(false));
    api.put.mockRejectedValueOnce(new ErroApi(500, 'Falha ao guardar.'));
    fireEvent.change(within(lista).getByLabelText('Como os bots usam listar_pastas'), { target: { value: 'precisa_de_voce' } });
    expect((await within(lista).findByRole('alert')).textContent).toContain('Falha ao guardar.');
  });

  it('"Atualizar lista" busca no conector e recarrega', async () => {
    const lista = await abrirFerramentas();
    await within(lista).findByText('listar_pastas');
    ferramentas = [...ferramentas, ferramenta('mover_arquivo')];
    fireEvent.click(within(lista).getByRole('button', { name: 'Atualizar lista' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/atualizar'));
    expect(await within(lista).findByText('mover_arquivo')).toBeTruthy();
    expect(within(lista).getByRole('status').textContent).toBe('Lista atualizada.');
  });

  it('"Atualizar lista" com o conector fora do ar mostra o erro e mantém a última lista', async () => {
    conectores = [conector({ estado: 'indisponivel' })];
    const lista = await abrirFerramentas();
    await within(lista).findByText('listar_pastas');
    api.post.mockRejectedValueOnce(new ErroApi(502, 'O conector não respondeu.'));
    fireEvent.click(within(lista).getByRole('button', { name: 'Atualizar lista' }));
    expect((await within(lista).findByRole('alert')).textContent).toContain('O conector não respondeu.');
    expect(within(lista).getByText('listar_pastas')).toBeTruthy();
  });

  it('lista vazia explica como buscar', async () => {
    ferramentas = [];
    const lista = await abrirFerramentas();
    expect(await within(lista).findByText(/Nenhuma ferramenta conhecida ainda/)).toBeTruthy();
  });

  it('o link ?secao=conectores&conector=ID já abre a lista daquele conector', async () => {
    window.history.replaceState(null, '', '/configuracoes?secao=conectores&conector=c1');
    render(<SecaoConectores />);
    const lista = await screen.findByRole('region', { name: 'Ferramentas de Docs' });
    expect(await within(lista).findByText('apagar_arquivo')).toBeTruthy();
  });
});
