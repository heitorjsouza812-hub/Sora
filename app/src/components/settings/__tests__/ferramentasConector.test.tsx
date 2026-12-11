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
const campo = (lista: HTMLElement, nome: string) => within(lista).getByLabelText(`Como os bots usam ${nome}`) as HTMLSelectElement;

async function abrirFerramentas() {
  render(<SecaoConectores />);
  await screen.findByText('Docs');
  fireEvent.click(screen.getByRole('button', { name: 'Ferramentas' }));
  const lista = await screen.findByRole('region', { name: 'Ferramentas de Docs' });
  await within(lista).findByText('listar_pastas');
  return lista;
}

/** Escolhe no campo e toca em Salvar (a escolha só vale depois disso). */
function escolherESalvar(lista: HTMLElement, nome: string, valor: string) {
  fireEvent.change(campo(lista, nome), { target: { value: valor } });
  fireEvent.click(within(lista).getByRole('button', { name: `Salvar ${nome}` }));
}

describe('Conectores → ferramentas de cada conector', () => {
  it('mostra na linha do conector quantas faltam revisar e que as rotinas estão paradas', async () => {
    render(<SecaoConectores />);
    expect(await screen.findByText(/2 ferramenta\(s\) sem revisão/)).toBeTruthy();
    expect(screen.getByText(/rotinas que usam este conector ficam paradas/)).toBeTruthy();
    expect(chamadasGet('/v1/conectores/c1/ferramentas')).toBe(0); // a lista só carrega ao abrir
    expect(document.body.textContent).not.toMatch(/MCP/);
  });

  it('conector fora do ar continua na lista, com "Fora do ar agora"', async () => {
    conectores = [conector({ estado: 'indisponivel', ultimo_erro: 'Precisa conectar de novo', n_sem_classificacao: 0 })];
    render(<SecaoConectores />);
    expect(await screen.findByText(/Fora do ar agora: Precisa conectar de novo/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Ferramentas' }));
    const lista = await screen.findByRole('region', { name: 'Ferramentas de Docs' });
    expect(within(lista).getByText(/Esta é a última lista que a Sora conferiu/)).toBeTruthy();
    // o aviso vem da lista (2 sem revisão), mesmo com o conector dizendo 0
    expect(await within(lista).findByText(/2 ferramentas ainda sem revisão/)).toBeTruthy();
  });

  it('abre a lista com as três escolhas e o estado "Ainda não revisada"', async () => {
    const lista = await abrirFerramentas();
    expect(screen.getByRole('button', { name: 'Ocultar ferramentas' }).getAttribute('aria-expanded')).toBe('true');
    const select = campo(lista, 'listar_pastas');
    expect(select.value).toBe('revisor');
    expect(Array.from(select.options).map(o => [o.textContent, o.disabled])).toEqual([
      ['Ainda não revisada', true], ['Leitura', false], ['Precisa de você', false], ['Liberada em rotina', false],
    ]);
    const lida = campo(lista, 'ler_documento');
    expect(lida.value).toBe('leitura');
    expect(Array.from(lida.options).map(o => o.textContent)).toEqual(['Leitura', 'Precisa de você', 'Liberada em rotina']);
    expect(within(lista).getByText(/2 ferramentas ainda sem revisão\. As rotinas que usam este conector ficam paradas/)).toBeTruthy();
    expect(within(lista).getByText(/Pelo nome, parece só consultar/)).toBeTruthy();
    expect(within(lista).getByText(/Pelo nome, pode mudar coisas/)).toBeTruthy();
    expect(lista.textContent).not.toMatch(/MCP|polític|revisor|hash|assinatura|ass-/i);
  });

  it('trocar o campo não grava nada; só "Salvar" manda o PUT (a seta do teclado não libera sozinha)', async () => {
    const lista = await abrirFerramentas();
    fireEvent.change(campo(lista, 'apagar_arquivo'), { target: { value: 'leitura' } });
    fireEvent.change(campo(lista, 'apagar_arquivo'), { target: { value: 'precisa_de_voce' } });
    expect(api.put).not.toHaveBeenCalled();
    expect(within(lista).getByText(/Ao salvar: Pede sua permissão a cada uso/)).toBeTruthy();
    fireEvent.click(within(lista).getByRole('button', { name: 'Desfazer apagar_arquivo' }));
    expect(campo(lista, 'apagar_arquivo').value).toBe('revisor');
    expect(within(lista).queryByRole('button', { name: 'Salvar apagar_arquivo' })).toBeNull();
    expect(api.put).not.toHaveBeenCalled();
  });

  it('"Salvar" manda PUT com a assinatura e recarrega a lista e os conectores', async () => {
    const lista = await abrirFerramentas();
    const antesConectores = chamadasGet('/v1/conectores');
    ferramentas = ferramentas.map(f => f.ferramenta === 'listar_pastas' ? { ...f, politica: 'leitura', confirmada_pelo_usuario: true } : f);
    escolherESalvar(lista, 'listar_pastas', 'leitura');
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/listar_pastas', { politica: 'leitura', assinatura: 'ass-listar_pastas' }));
    await waitFor(() => expect(chamadasGet('/v1/conectores')).toBe(antesConectores + 1));
    expect((await within(lista).findByRole('status')).textContent).toContain('“listar_pastas” agora está em “Leitura”');
    expect(chamadasGet('/v1/conectores/c1/ferramentas')).toBe(2);
    expect(within(lista).queryByRole('button', { name: 'Salvar listar_pastas' })).toBeNull();
    expect(await within(lista).findByText(/^1 ferramenta ainda sem revisão/)).toBeTruthy(); // a contagem vem da lista nova
  });

  it('"Liberada em rotina" numa ferramenta que escreve pede confirmação; Cancelar não grava', async () => {
    const lista = await abrirFerramentas();
    escolherESalvar(lista, 'apagar_arquivo', 'liberada_em_rotina');
    const dialogo = await screen.findByRole('dialog', { name: 'Liberar nas rotinas?' });
    expect(within(dialogo).getByText(/“apagar_arquivo” pode mudar coisas em Docs/)).toBeTruthy();
    expect(api.put).not.toHaveBeenCalled();
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Cancelar' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(api.put).not.toHaveBeenCalled();
  });

  it('confirmando, manda confirmar_escrita e fecha', async () => {
    const lista = await abrirFerramentas();
    escolherESalvar(lista, 'apagar_arquivo', 'liberada_em_rotina');
    const dialogo = await screen.findByRole('dialog', { name: 'Liberar nas rotinas?' });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Liberar mesmo assim' }));
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/apagar_arquivo',
      { politica: 'liberada_em_rotina', assinatura: 'ass-apagar_arquivo', confirmar_escrita: true }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('mesmo a que "parece só consultar" pede confirmação: quem diz isso é o próprio conector', async () => {
    const lista = await abrirFerramentas();
    escolherESalvar(lista, 'listar_pastas', 'liberada_em_rotina');
    const dialogo = await screen.findByRole('dialog', { name: 'Liberar nas rotinas?' });
    expect(within(dialogo).getByText(/“listar_pastas” diz que só consulta, mas quem informa isso é o próprio Docs/)).toBeTruthy();
    expect(api.put).not.toHaveBeenCalled();
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Liberar mesmo assim' }));
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/listar_pastas',
      { politica: 'liberada_em_rotina', assinatura: 'ass-listar_pastas', confirmar_escrita: true }));
  });

  it('erro ao confirmar mantém a confirmação aberta, com a mensagem do servidor', async () => {
    const lista = await abrirFerramentas();
    api.put.mockRejectedValueOnce(new ErroApi(500, 'Falha ao guardar.'));
    escolherESalvar(lista, 'apagar_arquivo', 'liberada_em_rotina');
    const dialogo = await screen.findByRole('dialog', { name: 'Liberar nas rotinas?' });
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Liberar mesmo assim' }));
    expect((await within(dialogo).findByRole('alert')).textContent).toContain('Falha ao guardar.');
    expect(screen.getByRole('dialog', { name: 'Liberar nas rotinas?' })).toBeTruthy();
    expect(within(lista).queryByRole('alert')).toBeNull(); // o erro não aparece duas vezes
  });

  it('409 (a ferramenta mudou) avisa, recarrega e usa a assinatura nova na próxima vez', async () => {
    const lista = await abrirFerramentas();
    api.put.mockRejectedValueOnce(new ErroApi(409, 'Assinatura velha.'));
    ferramentas = ferramentas.map(f => f.ferramenta === 'listar_pastas' ? { ...f, assinatura: 'ass-nova' } : f);
    escolherESalvar(lista, 'listar_pastas', 'leitura');
    expect((await within(lista).findByRole('status')).textContent).toMatch(/“listar_pastas” mudou desde a última vez.*confira e escolha de novo/);
    expect(chamadasGet('/v1/conectores/c1/ferramentas')).toBe(2);
    expect(within(lista).queryByRole('alert')).toBeNull();
    await waitFor(() => expect(campo(lista, 'listar_pastas').value).toBe('revisor')); // a escolha some: escolher de novo
    escolherESalvar(lista, 'listar_pastas', 'leitura');
    await waitFor(() => expect(api.put).toHaveBeenLastCalledWith('/v1/conectores/c1/ferramentas/listar_pastas', { politica: 'leitura', assinatura: 'ass-nova' }));
  });

  it('404 avisa que a ferramenta saiu e recarrega; outro erro mostra a mensagem do servidor', async () => {
    const lista = await abrirFerramentas();
    api.put.mockRejectedValueOnce(new ErroApi(404, 'Não encontrada.'));
    escolherESalvar(lista, 'listar_pastas', 'leitura');
    expect((await within(lista).findByRole('status')).textContent).toMatch(/não existe mais neste conector/);
    api.put.mockRejectedValueOnce(new ErroApi(500, 'Falha ao guardar.'));
    await waitFor(() => expect(campo(lista, 'listar_pastas').disabled).toBe(false));
    escolherESalvar(lista, 'listar_pastas', 'precisa_de_voce');
    expect((await within(lista).findByRole('alert')).textContent).toContain('Falha ao guardar.');
  });

  it('"Atualizar lista" busca no conector e recarrega', async () => {
    const lista = await abrirFerramentas();
    ferramentas = [...ferramentas, ferramenta('mover_arquivo')];
    fireEvent.click(within(lista).getByRole('button', { name: 'Atualizar lista' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/atualizar'));
    expect(await within(lista).findByText('mover_arquivo')).toBeTruthy();
    expect(within(lista).getByRole('status').textContent).toBe('Lista atualizada.');
  });

  it('"Atualizar lista" com o conector fora do ar mostra o erro e mantém a última lista', async () => {
    conectores = [conector({ estado: 'indisponivel' })];
    const lista = await abrirFerramentas();
    api.post.mockRejectedValueOnce(new ErroApi(502, 'O conector não respondeu.'));
    fireEvent.click(within(lista).getByRole('button', { name: 'Atualizar lista' }));
    expect((await within(lista).findByRole('alert')).textContent).toContain('O conector não respondeu.');
    expect(within(lista).getByText('listar_pastas')).toBeTruthy();
  });

  it('se a releitura falhar depois de atualizar, não diz "Lista atualizada."', async () => {
    const lista = await abrirFerramentas();
    api.get.mockImplementation(async (caminho: string) => {
      if (caminho === '/v1/conectores/c1/ferramentas') throw new ErroApi(503, 'Servidor ocupado.');
      return caminho === '/v1/conectores' ? conectores : [];
    });
    fireEvent.click(within(lista).getByRole('button', { name: 'Atualizar lista' }));
    expect((await within(lista).findByRole('alert')).textContent).toContain('Servidor ocupado.');
    expect(within(lista).queryByText('Lista atualizada.')).toBeNull();
  });

  it('lista que não carregou não finge estar vazia e mantém o aviso das rotinas paradas', async () => {
    api.get.mockImplementation(async (caminho: string) => {
      if (caminho === '/v1/conectores/c1/ferramentas') throw new ErroApi(500, 'Falha no servidor.');
      return caminho === '/v1/conectores' ? conectores : [];
    });
    render(<SecaoConectores />);
    await screen.findByText('Docs');
    fireEvent.click(screen.getByRole('button', { name: 'Ferramentas' }));
    const lista = await screen.findByRole('region', { name: 'Ferramentas de Docs' });
    expect((await within(lista).findByRole('alert')).textContent).toContain('Falha no servidor.');
    expect(within(lista).queryByText(/Nenhuma ferramenta conhecida/)).toBeNull();
    expect(within(lista).getByText(/2 ferramentas ainda sem revisão/)).toBeTruthy();
  });

  it('lista vazia explica como buscar', async () => {
    ferramentas = [];
    render(<SecaoConectores />);
    await screen.findByText('Docs');
    fireEvent.click(screen.getByRole('button', { name: 'Ferramentas' }));
    const lista = await screen.findByRole('region', { name: 'Ferramentas de Docs' });
    expect(await within(lista).findByText(/Nenhuma ferramenta conhecida ainda/)).toBeTruthy();
  });

  it('"Testar" também relê a lista aberta', async () => {
    const lista = await abrirFerramentas();
    api.post.mockResolvedValue({ ok: true, ferramentas: ['a'], erro: null });
    ferramentas = [...ferramentas, ferramenta('mover_arquivo')];
    fireEvent.click(screen.getByRole('button', { name: 'Testar' }));
    expect(await within(lista).findByText('mover_arquivo')).toBeTruthy();
  });

  it('o link ?secao=conectores&conector=ID abre a lista uma vez e sai da URL', async () => {
    window.history.replaceState(null, '', '/configuracoes?secao=conectores&conector=c1');
    const { unmount } = render(<SecaoConectores />);
    const lista = await screen.findByRole('region', { name: 'Ferramentas de Docs' });
    expect(await within(lista).findByText('apagar_arquivo')).toBeTruthy();
    expect(window.location.search).toBe('?secao=conectores');
    unmount();
    render(<SecaoConectores />); // voltar à aba não reabre sozinho
    await screen.findByText('Docs');
    expect(screen.queryByRole('region', { name: 'Ferramentas de Docs' })).toBeNull();
  });
});
