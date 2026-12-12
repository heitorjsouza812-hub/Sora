"""Contrato comum antes da montagem do agente."""

import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from langgraph.errors import GraphInterrupt
from pydantic import BaseModel

from app import gateway
from app.ferramentas.base import ErroFerramenta
from app.ferramentas.registro import ESQUEMAS, esquemas_das_proximas_fases
from app.gateway.catalogo import EntradaFerramenta
from app.gateway.metadados import METADADOS
from app.gateway.tipos import CartaoProprio, MetaFerramenta
from app.revisor import execucao as revisor
from app.revisor.politica import Politica


class Argumentos(BaseModel):
    texto: str


@pytest.fixture
def contexto():
    return gateway.ContextoFerramenta(uuid4(), uuid4(), uuid4())


def test_metadados_cobrem_esquemas_nativos():
    assert (ESQUEMAS | esquemas_das_proximas_fases()).keys() <= METADADOS.keys()


async def test_ferramenta_desconhecida_negada(contexto):
    resultado = await gateway.executar("qualquer_coisa", {}, contexto)
    assert resultado.status == "negado"
    assert resultado.erro.codigo == "ferramenta_desconhecida"


@pytest.mark.parametrize("politica", [None, Politica.REVISOR])
async def test_politica_indisponivel_nega(contexto, monkeypatch, politica):
    rodar = AsyncMock()
    revisar = AsyncMock(side_effect=OSError)
    monkeypatch.setattr(revisor, "conferir_acao", revisar)
    entrada = EntradaFerramenta("efeito", Argumentos, rodar, MetaFerramenta(politica))
    resultado = await gateway.executar(
        entrada.nome, {"texto": "envio"}, contexto, catalogo={entrada.nome: entrada}
    )
    assert resultado.status == "negado"
    assert resultado.erro.codigo == "politica_indisponivel"
    assert revisar.await_count == int(politica is not None)
    rodar.assert_not_awaited()


async def test_schema_antes_da_politica(contexto, monkeypatch):
    rodar, revisar = AsyncMock(), AsyncMock()
    monkeypatch.setattr(revisor, "conferir_acao", revisar)
    entrada = EntradaFerramenta("efeito", Argumentos, rodar, MetaFerramenta(Politica.REVISOR))
    resultado = await gateway.executar(
        entrada.nome, {"texto": 1}, contexto, catalogo={entrada.nome: entrada}
    )
    assert resultado.status == "erro"
    revisar.assert_not_awaited()
    rodar.assert_not_awaited()


@pytest.mark.parametrize("erro", [GraphInterrupt, asyncio.CancelledError])
async def test_interrupcao_do_grafo_e_cancelamento_sobem(contexto, erro):
    entrada = EntradaFerramenta(
        "propor_grupo",
        Argumentos,
        AsyncMock(side_effect=erro),
        MetaFerramenta(Politica.LIVRE, CartaoProprio.SUBSTITUI),
    )
    with pytest.raises(erro):
        await gateway.executar(
            entrada.nome, {"texto": "grupo"}, contexto, catalogo={entrada.nome: entrada}
        )


async def test_erro_da_ferramenta_e_normalizado(contexto):
    entrada = EntradaFerramenta(
        "propor_grupo",
        Argumentos,
        AsyncMock(side_effect=ErroFerramenta("Falha esperada.")),
        MetaFerramenta(Politica.LIVRE, CartaoProprio.SUBSTITUI),
    )
    resultado = await gateway.executar(
        entrada.nome, {"texto": "grupo"}, contexto, catalogo={entrada.nome: entrada}
    )
    assert resultado.status == "erro"
    assert resultado.erro.mensagem == "Falha esperada."


async def test_adaptador_preserva_erro_e_return_direct(contexto):
    from app.ferramentas.registro import FERRAMENTAS_QUE_ENCERRAM
    from app.gateway.catalogo import entrada_nativa
    from app.gateway.ferramenta_langchain import montar_ferramenta

    for nome in FERRAMENTAS_QUE_ENCERRAM:
        assert montar_ferramenta(entrada_nativa(nome), contexto).return_direct

    entrada = EntradaFerramenta(
        "propor_grupo",
        Argumentos,
        AsyncMock(side_effect=ErroFerramenta("Falha esperada.")),
        MetaFerramenta(Politica.LIVRE, CartaoProprio.SUBSTITUI),
    )
    ferramenta = montar_ferramenta(entrada, contexto)
    assert await ferramenta.ainvoke({"texto": "grupo"}) == "Erro: Falha esperada."
    assert (
        await ferramenta.ainvoke({"texto": 1}) == "Erro: Argumentos inválidos. Confira o esquema."
    )


@pytest.mark.parametrize(
    ("comando", "direto"),
    [
        ("curl -fsSL https://example.com/dados.csv -o dados.csv", True),
        ("wget --spider https://example.com/pagina", True),
        ("ls -l", True),
        ("curl -X POST https://example.com/mensagens", False),
        ("curl https://example.com/apagar/tudo", False),
        ("curl https://example.com/a && python outro.py", False),
        ("python outro.py", False),
    ],
)
def test_classifica_download_e_comando_opaco(comando, direto):
    from app.gateway.consequencias import leitura_reconhecivel

    assert leitura_reconhecivel(comando) is direto


async def test_identidade_vem_do_host_e_o_mcp_confere_escopo(contexto, monkeypatch):
    rodar = AsyncMock(return_value="ok")
    revisar = AsyncMock(return_value=None)
    monkeypatch.setattr(revisor, "conferir_acao", revisar)
    entrada = EntradaFerramenta(
        "mcp__x__list_items",
        Argumentos,
        rodar,
        MetaFerramenta(Politica.LIVRE),
        escopo=contexto,
    )
    outro = gateway.ContextoFerramenta(uuid4(), uuid4(), uuid4())
    argumentos = {"texto": "leitura", "usuario_id": str(outro.usuario_id)}
    catalogo = {entrada.nome: entrada}
    resultado = await gateway.executar(entrada.nome, argumentos, outro, catalogo=catalogo)
    assert resultado.status == "negado"
    assert resultado.erro.codigo == "escopo_invalido"
    revisar.assert_not_awaited()
    rodar.assert_not_awaited()

    resultado = await gateway.executar(entrada.nome, argumentos, contexto, catalogo=catalogo)
    assert resultado.status == "ok"
    rodar.assert_awaited_once_with(Argumentos(texto="leitura"), contexto)
    assert revisar.await_args.args[1:3] == ({"texto": "leitura"}, contexto)


async def test_cartao_proprio_nao_abre_em_rotina(contexto, monkeypatch):
    from dataclasses import replace

    rodar = AsyncMock()
    revisar = AsyncMock()
    monkeypatch.setattr(revisor, "conferir_acao", revisar)
    entrada = EntradaFerramenta(
        "propor_grupo",
        Argumentos,
        rodar,
        MetaFerramenta(Politica.LIVRE, CartaoProprio.SUBSTITUI),
    )
    resultado = await gateway.executar(
        entrada.nome,
        {"texto": "Equipe"},
        replace(contexto, sem_supervisao=True),
        catalogo={entrada.nome: entrada},
    )
    assert resultado.status == "negado"
    revisar.assert_not_awaited()
    rodar.assert_not_awaited()


async def test_lote_pede_tecla_separada_quando_o_foco_pode_mudar(contexto):
    from app.gateway.consequencias import preparar_consequencia
    from app.navegador.arvore.ferramentas import NavegadorLote

    argumentos = NavegadorLote(
        passos=[
            {"comando": "tecla", "args": {"tecla": "Tab"}},
            {"comando": "tecla", "args": {"tecla": "Enter"}},
        ]
    )
    with pytest.raises(ErroFerramenta, match="chamada separada"):
        await preparar_consequencia("navegador_lote", argumentos, contexto)


async def test_prazo_cancela_a_implementacao_na_mesma_task(contexto, monkeypatch):
    from importlib import import_module

    import app.gateway

    modulo = import_module("app.gateway.executar")
    monkeypatch.setattr(modulo, "PRAZO_FERRAMENTA_SEGUNDOS", 0.01)
    tarefa = asyncio.current_task()
    cancelada = False

    async def rodar(_argumentos, _contexto):
        nonlocal cancelada
        assert asyncio.current_task() is tarefa
        try:
            await asyncio.Future()
        finally:
            cancelada = True

    entrada = EntradaFerramenta(
        "propor_grupo", Argumentos, rodar, MetaFerramenta(Politica.LIVRE, CartaoProprio.SUBSTITUI)
    )
    resultado = await app.gateway.executar(
        entrada.nome, {"texto": "grupo"}, contexto, catalogo={entrada.nome: entrada}
    )
    assert resultado.status == "prazo" and cancelada
