"""Engrenagem: o catálogo preguiçoso não é atalho para pular o revisor.

A execução pela meta-ferramenta passa por ``conferir_acao`` com o nome de verdade; negada, a
ferramenta não roda e o modelo recebe o motivo; o cartão (``interrupt``) atravessa o catálogo.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from langchain_core.tools import StructuredTool
from langgraph.errors import GraphInterrupt

from app.agentes.ancora import catalogo_dos_conectores
from app.agentes.montagem import ContextoAgente
from app.conectores.servidores import embrulhar
from app.ferramentas.base import ContextoFerramenta
from app.gateway.ferramenta_langchain import montar_ferramenta


def _catalogo(executadas: list[str]) -> dict[str, Any]:
    async def acao(x: str = "") -> str:
        executadas.append(x)
        return "ok"

    conectores = [
        StructuredTool.from_function(coroutine=acao, name=f"mcp__srv__apagar_{i}", description="x")
        for i in range(25)
    ]
    contexto = ContextoAgente(
        usuario_id=uuid4(), agente_id=uuid4(), conversa_id=uuid4(), papel="individual"
    )
    ctx = ContextoFerramenta(contexto.usuario_id, contexto.agente_id, contexto.conversa_id)
    ferramentas = [montar_ferramenta(embrulhar(f, "srv", f.name, ctx), ctx) for f in conectores]
    return {f.name: f for f in catalogo_dos_conectores(ferramentas, contexto, ctx)}


async def test_acao_negada_pelo_revisor_nao_roda(monkeypatch: pytest.MonkeyPatch) -> None:
    async def negar(nome, argumentos, contexto, **_):  # type: ignore[no-untyped-def]
        return "O usuário recusou esta ação."

    monkeypatch.setattr("app.revisor.execucao.conferir_acao", negar)
    executadas: list[str] = []
    meta = _catalogo(executadas)
    resultado = await meta["conectores_executar_ferramenta"].ainvoke(
        {"id": "mcp__srv__apagar_1", "argumentos": {"x": "tudo"}}
    )
    assert executadas == []
    assert "recusou" in resultado


async def test_cartao_atravessa_o_catalogo(monkeypatch: pytest.MonkeyPatch) -> None:
    async def pedir_cartao(nome, argumentos, contexto, **_):  # type: ignore[no-untyped-def]
        raise GraphInterrupt(())

    monkeypatch.setattr("app.revisor.execucao.conferir_acao", pedir_cartao)
    executadas: list[str] = []
    meta = _catalogo(executadas)
    with pytest.raises(GraphInterrupt):
        await meta["conectores_executar_ferramenta"].ainvoke(
            {"id": "mcp__srv__apagar_1", "argumentos": {"x": "tudo"}}
        )
    assert executadas == []


async def test_id_desconhecido_e_argumento_invalido_voltam_como_erro() -> None:
    meta = _catalogo([])
    executar = meta["conectores_executar_ferramenta"]
    assert (await executar.ainvoke({"id": "nao_existe", "argumentos": {}})).startswith("Erro:")
    errado = await executar.ainvoke({"id": "mcp__srv__apagar_1", "argumentos": {"x": 3}})
    assert errado.startswith("Erro:")


def test_meta_ferramentas_delegam_politica_a_entrada_real():
    meta = _catalogo([])
    assert all(f.entrada.meta.meta_catalogo for f in meta.values())
    assert meta["conectores_buscar_ferramentas"].entrada.meta.somente_leitura
    assert meta["conectores_carregar_ferramenta"].entrada.meta.somente_leitura
