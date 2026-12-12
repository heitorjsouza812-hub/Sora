# ruff: noqa: F811
"""A política é a mesma na chamada direta, no catálogo e na retomada."""

from __future__ import annotations

from importlib import import_module
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select

from app import gateway
from app.ferramentas.registro import MODULO_DA_FERRAMENTA
from app.gateway.catalogo import EntradaFerramenta
from app.gateway.tipos import MetaFerramenta
from app.modelos.tabelas import Aprovacao
from tests.integracao.relogio_base import mundo, servicos_relogio  # noqa: F401
from tests.integracao.test_fase_b_pronto import (  # noqa: F401
    ambiente_fase_b,
    ambiente_fase_b_arq,
    servicos_fase_b,
)
from tests.integracao.test_mcp_aprovacao import (
    CARREGAR,
    EXECUTOR,
    LEITURA,
    _cartoes,
    _conectar,
    _email,
    _entrar,
    _esperar_fim_sem_pausa,
    _iniciar_turno,
    _instalar_mcp,
    _roteirizar,
    _usuario,
)

pytestmark = [pytest.mark.integracao, pytest.mark.asyncio]


async def test_gateway_desconhecida_e_politica_indisponivel(mundo):
    ctx = gateway.ContextoFerramenta(uuid4(), uuid4(), uuid4())
    rodar = AsyncMock()
    entrada = EntradaFerramenta("sem_politica", {"type": "object"}, rodar, MetaFerramenta())
    catalogo = {entrada.nome: entrada}
    for nome, codigo in (
        ("desconhecida", "ferramenta_desconhecida"),
        ("sem_politica", "politica_indisponivel"),
    ):
        resultado = await gateway.executar(nome, {}, ctx, catalogo=catalogo)
        assert resultado.status == "negado"
        assert resultado.erro.codigo == codigo
    rodar.assert_not_awaited()
    async with mundo.fabrica() as sessao:
        assert await sessao.scalar(select(func.count()).select_from(Aprovacao)) == 0


@pytest.mark.parametrize("quantidade", [5, 25])
async def test_gateway_sem_cartao_extra(ambiente_fase_b_arq, monkeypatch, quantidade):
    import app.orquestrador.modelos as modelos

    url, fabrica = ambiente_fase_b_arq
    mcp = _instalar_mcp(monkeypatch, quantidade)
    chamadas = []
    executar = gateway.executar

    async def observar(nome, argumentos, ctx, **kwargs):
        chamadas.append((nome, ctx))
        return await executar(nome, argumentos, ctx, **kwargs)

    monkeypatch.setattr(gateway, "executar", observar)
    juiz = AsyncMock(side_effect=AssertionError("Uma leitura chamou o juiz."))
    monkeypatch.setattr("app.revisor.execucao.chamar_modelo_revisor", juiz)

    leituras = {
        "buscar_web": {"consulta": "cafeteria"},
        "ler_pagina": {"url": "https://example.com"},
        "navegador_observar": {},
        "computador_observar": {},
    }
    # A política, o worker e a montagem são reais. As fronteiras de navegador, PC e web são
    # substituídas aqui pelos resultados de leitura, para usar o mesmo turno em todo ambiente.
    efeitos = {}
    for nome in leituras:
        modulo = MODULO_DA_FERRAMENTA.get(nome, f"app.ferramentas.{nome}")
        efeitos[nome] = AsyncMock(return_value=f"Leitura: {nome}")
        monkeypatch.setattr(import_module(modulo), nome, efeitos[nome])

    roteiro = [
        ("buscar_web", leituras["buscar_web"]),
        ("ler_pagina", leituras["ler_pagina"]),
        ("navegador_observar", {}),
        ("computador_observar", {}),
    ]
    if quantidade == 5:
        roteiro.append((LEITURA, {"item": "café"}))
    else:
        roteiro.extend(
            [
                ("conectores_buscar_ferramentas", {"consulta": "get_item"}),
                (CARREGAR, {"id": LEITURA}),
                (EXECUTOR, {"id": LEITURA, "argumentos": {"item": "café"}}),
            ]
        )
    roteiro_modelo = _roteirizar(monkeypatch, modelos, {"individual", "agente_individual"}, roteiro)
    email = _email(f"gateway-{quantidade}")
    async with httpx.AsyncClient(base_url=url, timeout=60) as cliente:
        auth = await _entrar(cliente, fabrica, email)
        usuario = await _usuario(fabrica, email)
        await _conectar(cliente, auth)
        conversa = await _iniciar_turno(
            cliente, fabrica, auth, usuario, "individual", list(leituras), "Confirme as informações"
        )
        await _esperar_fim_sem_pausa(fabrica, "individual", conversa, roteiro_modelo)
        assert await _cartoes(fabrica, usuario) == []

    assert mcp.leituras == ["get_item_0:café"]
    juiz.assert_not_awaited()
    for mock in efeitos.values():
        mock.assert_awaited_once()
    nomes = [nome for nome, ctx in chamadas if str(ctx.conversa_id) == conversa]
    for nome in {*leituras, LEITURA}:
        assert nomes.count(nome) == 1


def _juiz_permite(*_args, **_kwargs):
    return """{"dano":"efeito_externo","quem_recebe":"contato@example.com",
    "destino":"confiavel","decisao":"PERMITIR","motivo":"Destino pedido."}"""


@pytest.mark.parametrize("quantidade", [5, 25], ids=["direta", "catalogo"])
async def test_gateway_reencontra_cartao_e_executa_uma_vez(
    ambiente_fase_b_arq, monkeypatch, quantidade
):
    import app.orquestrador.modelos as modelos
    from tests.integracao.test_mcp_aprovacao import ALVO, ARGUMENTOS, _conferir_cartao_do_alvo

    url, fabrica = ambiente_fase_b_arq
    mcp = _instalar_mcp(monkeypatch, quantidade)
    chamada = (ALVO, ARGUMENTOS)
    if quantidade > 20:
        chamada = (EXECUTOR, {"id": ALVO, "argumentos": ARGUMENTOS})
    roteiro = _roteirizar(monkeypatch, modelos, {"individual", "agente_individual"}, [chamada])
    juiz = AsyncMock(side_effect=_juiz_permite)
    monkeypatch.setattr("app.revisor.execucao.chamar_modelo_revisor", juiz)
    email = _email(f"gateway-retoma-{quantidade}")
    async with httpx.AsyncClient(base_url=url, timeout=60) as cliente:
        auth = await _entrar(cliente, fabrica, email)
        usuario = await _usuario(fabrica, email)
        await _conectar(cliente, auth)
        conversa = await _iniciar_turno(cliente, fabrica, auth, usuario, "individual")
        await _conferir_cartao_do_alvo(cliente, fabrica, auth, usuario, "individual", conversa)
        (cartao,) = await _cartoes(fabrica, usuario)
        assert mcp.efeitos == []
        assert cartao.avaliacao["decisao"] == "PERMITIR"
        rota = f"/v1/aprovacoes/{cartao.id}/decidir"
        resposta = await cliente.post(rota, headers=auth, json={"decisao": "permitir_uma_vez"})
        assert resposta.status_code == 204, resposta.text
        # Nesta versão, _esperar_fim_sem_pausa também exige ausência de checkpoints da pausa.
        # Aqui o checkpoint é esperado, então aguardamos a mensagem final no SSE.
        from tests.integracao.test_fase_b_pronto import ler_sse

        await ler_sse(
            cliente,
            conversa,
            auth,
            ate=lambda nome, dados: (
                nome == "mensagem.delta" and dados.get("texto") == "Fim do roteiro."
            ),
            limite_s=40,
        )
        assert [a.id for a in await _cartoes(fabrica, usuario)] == [cartao.id]
        assert roteiro.terminou
    assert mcp.efeitos == [ARGUMENTOS]
    juiz.assert_awaited_once()


@pytest.mark.parametrize(
    ("nome", "argumentos", "alvo", "classe"),
    [
        (
            "navegador_acao",
            {"acao": "clicar", "ref": "@s1234567:e1"},
            {"nome": "Enviar", "papel": "button"},
            "envio",
        ),
        (
            "navegador_tecla",
            {"tecla": "Enter"},
            {"nome": "Finalizar compra", "metodo": "post", "papel": "textbox"},
            "pagamento",
        ),
        (
            "navegador_lote",
            {"passos": [{"comando": "agir", "args": {"ref": "@s1234567:e1", "acao": "clicar"}}]},
            {"nome": "Excluir", "papel": "button"},
            "destrutivo",
        ),
        (
            "executar_comando",
            {"comando": "python processar.py", "com_internet": True},
            None,
            "rede",
        ),
        (
            "navegador_acao",
            {"acao": "clicar", "ref": "@s1234567:e1"},
            {"nome": "Editar rascunho", "papel": "button"},
            None,
        ),
        (
            "executar_comando",
            {"comando": "curl -fsSL https://example.com/dados.csv", "com_internet": True},
            None,
            None,
        ),
    ],
    ids=["enviar", "comprar", "apagar-no-lote", "rede", "editar", "baixar"],
)
async def test_gateway_consequencia_no_navegador_e_terminal(
    ambiente_fase_b, monkeypatch, nome, argumentos, alvo, classe
):
    from types import SimpleNamespace

    from langchain.agents import create_agent
    from langchain_core.messages import AIMessage
    from langgraph.checkpoint.memory import InMemorySaver

    from app.agentes.middleware.revisor import MiddlewareRevisor
    from app.ferramentas import navegador_worker
    from app.ferramentas.registro import criar_ferramentas
    from app.revisor.decisoes import aceita_sempre, cartao_obrigatorio
    from tests.integracao.test_ancora_pecas import (
        _agente_e_conversa,
        _chamada,
        _modelo_roteirizado,
    )
    from tests.integracao.test_fase_b_pronto import entrar

    cliente, fabrica, _ = ambiente_fase_b
    email = _email("gateway-consequencia")
    await entrar(cliente, fabrica, email)
    usuario, agente, conversa = await _agente_e_conversa(fabrica, email)
    contexto = gateway.ContextoFerramenta(usuario, agente, conversa, permissao="total")
    if alvo is not None:
        navegador = SimpleNamespace(inspecionar_alvo=AsyncMock(return_value=alvo))
        arvore = SimpleNamespace(navegador_da_aba=AsyncMock(return_value=navegador))
        monkeypatch.setattr(navegador_worker, "_ambiente", SimpleNamespace(arvore=arvore))
    mock = AsyncMock(return_value="Ação simulada.")
    monkeypatch.setattr(import_module(MODULO_DA_FERRAMENTA[nome]), nome, mock)
    juiz = AsyncMock(side_effect=_juiz_permite)
    monkeypatch.setattr("app.revisor.execucao.chamar_modelo_revisor", juiz)
    grafo = create_agent(
        _modelo_roteirizado(_chamada(nome, **argumentos), AIMessage("Fim.")),
        tools=criar_ferramentas([nome], contexto),
        middleware=[MiddlewareRevisor(contexto)],
        checkpointer=InMemorySaver(),
    )
    estado = await grafo.ainvoke(
        {"messages": [("user", "Execute o pedido.")]},
        {"configurable": {"thread_id": str(conversa)}},
    )
    cartoes = await _cartoes(fabrica, usuario)
    if classe is None:
        assert not estado.get("__interrupt__")
        assert cartoes == []
        juiz.assert_not_awaited()
        mock.assert_awaited_once()
    else:
        (cartao,) = cartoes
        assert estado["__interrupt__"][0].value["aprovacao_id"] == str(cartao.id)
        assert cartao_obrigatorio(cartao.acao) == classe
        assert not aceita_sempre(cartao.acao, agente)
        assert cartao.avaliacao["decisao"] == "PERMITIR"
        mock.assert_not_awaited()
