import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock('../cliente', async (importar) => ({ ...(await importar<typeof import('../cliente')>()), api }));

import { ErroApi } from '../cliente';
import {
  atualizarFerramentasDoConector, classificarFerramenta, falhaDaClassificacao, ferramentaEscreve, listarFerramentasDoConector, precisaConfirmarEscrita,
} from '../conectores';

describe('cliente da classificação de ferramentas (contrato do STATUS.md)', () => {
  beforeEach(() => Object.values(api).forEach(f => f.mockReset()));

  it('usa as três rotas do contrato, com o nome da ferramenta escapado', async () => {
    api.get.mockResolvedValue([]); api.post.mockResolvedValue({}); api.put.mockResolvedValue({});
    await listarFerramentasDoConector('c1');
    expect(api.get).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas');
    await atualizarFerramentasDoConector('c1');
    expect(api.post).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/atualizar');
    await classificarFerramenta('c1', 'pastas/criar arquivo', { politica: 'leitura', assinatura: 'abc' });
    expect(api.put).toHaveBeenCalledWith('/v1/conectores/c1/ferramentas/pastas%2Fcriar%20arquivo', { politica: 'leitura', assinatura: 'abc' });
    await classificarFerramenta('c1', 'apagar', { politica: 'liberada_em_rotina', assinatura: 'xyz', confirmar_escrita: true });
    expect(api.put).toHaveBeenLastCalledWith('/v1/conectores/c1/ferramentas/apagar', { politica: 'liberada_em_rotina', assinatura: 'xyz', confirmar_escrita: true });
  });

  it('só dispensa a confirmação quando a sugestão é leitura (na dúvida, pede)', () => {
    expect(ferramentaEscreve({ sugestao: 'leitura' })).toBe(false);
    expect(ferramentaEscreve({ sugestao: 'precisa_de_voce' })).toBe(true);
    expect(ferramentaEscreve({ sugestao: null })).toBe(true);
    expect(precisaConfirmarEscrita({ sugestao: null }, 'liberada_em_rotina')).toBe(true);
    expect(precisaConfirmarEscrita({ sugestao: 'leitura' }, 'liberada_em_rotina')).toBe(false);
    expect(precisaConfirmarEscrita({ sugestao: null }, 'leitura')).toBe(false);
    expect(precisaConfirmarEscrita({ sugestao: null }, 'precisa_de_voce')).toBe(false);
  });

  it('traduz 409, 404 e 422 do PUT', () => {
    expect(falhaDaClassificacao(new ErroApi(409, 'x'))).toBe('mudou');
    expect(falhaDaClassificacao(new ErroApi(404, 'x'))).toBe('sumiu');
    expect(falhaDaClassificacao(new ErroApi(422, 'x'))).toBe('pede_confirmacao');
    expect(falhaDaClassificacao(new ErroApi(500, 'x'))).toBe('outra');
    expect(falhaDaClassificacao(new Error('rede'))).toBe('outra');
  });
});
