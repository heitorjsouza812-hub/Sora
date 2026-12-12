"""Contrato entre a classificação do gateway e a aprovação do revisor."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.computador import ExecutarComando
from app.ferramentas.base import ContextoFerramenta
from app.gateway.autorizacao import conferir_acao
from app.gateway.catalogo import EntradaFerramenta
from app.gateway.tipos import Chamada, MetaFerramenta
from app.revisor.politica import Politica


@pytest.mark.parametrize(
    ("comando", "consequencia"),
    [("curl https://example.com/a.csv", None), ("python processar.py", "rede")],
)
async def test_revisor_recebe_consequencia_e_identidade_do_host(monkeypatch, comando, consequencia):
    revisor = AsyncMock(return_value="resultado da política")
    monkeypatch.setattr("app.revisor.execucao.conferir_acao", revisor)
    ctx = ContextoFerramenta(uuid4(), uuid4(), uuid4())
    retomados = {"cartao-pendente"}
    chamada = Chamada(
        "id-do-turno", "catalogo", chamada_legada="id-antigo", cartoes_retomados=retomados
    )
    entrada = EntradaFerramenta(
        "executar_comando", ExecutarComando, AsyncMock(), MetaFerramenta(Politica.REVISOR)
    )
    resultado, preparacao = await conferir_acao(
        entrada,
        ExecutarComando(comando=comando, com_internet=True),
        ctx,
        chamada,
    )
    assert resultado == "resultado da política"
    assert preparacao.consequencia == consequencia
    revisor.assert_awaited_once_with(
        "executar_comando",
        {"comando": comando, "com_internet": True},
        ctx,
        chamada_id="id-do-turno",
        chamada_legada="id-antigo",
        cartoes_retomados=retomados,
        somente_leitura=None,
        politica=Politica.REVISOR,
        consequencia_gateway=consequencia,
        acao_examinada=True,
    )
