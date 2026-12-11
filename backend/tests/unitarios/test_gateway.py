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
        ("curl -X POST https://example.com/mensagens", False),
        ("curl https://example.com/apagar/tudo", False),
        ("curl https://example.com/a && python outro.py", False),
        ("python outro.py", False),
    ],
)
def test_classifica_download_e_comando_opaco(comando, direto):
    from app.gateway.consequencias import download_reconhecivel

    assert download_reconhecivel(comando) is direto
