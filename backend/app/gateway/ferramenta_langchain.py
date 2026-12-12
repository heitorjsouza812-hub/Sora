"""Adapta o gateway ao protocolo de ferramentas do LangChain."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

from langchain_core.tools import StructuredTool, ToolException
from pydantic import Field

from app import gateway
from app.ferramentas.base import ContextoFerramenta
from app.gateway.catalogo import EntradaFerramenta
from app.gateway.tipos import Chamada, ResultadoFerramenta

chamada_atual: ContextVar[str] = ContextVar("chamada_atual", default="")


class FerramentaGateway(StructuredTool):
    entrada: EntradaFerramenta = Field(exclude=True)

    def _parse_input(
        self, tool_input: str | dict[str, Any], tool_call_id: str | None
    ) -> dict[str, Any]:
        # O esquema continua visível ao modelo. A validação acontece no gateway.
        if isinstance(tool_input, str):
            raise ToolException("Os argumentos precisam ser um objeto.")
        return tool_input


def conteudo_para_modelo(resultado: ResultadoFerramenta) -> Any:
    if resultado.erro is None:
        return resultado.conteudo
    if resultado.erro.codigo in {"acao_negada", "sem_supervisao"}:
        return resultado.erro.mensagem
    return f"Erro: {resultado.erro.mensagem}"


def montar_ferramenta(
    entrada: EntradaFerramenta,
    ctx: ContextoFerramenta,
    *,
    cartoes_retomados: Callable[[], set[str] | None] | None = None,
) -> FerramentaGateway:
    catalogo = {entrada.nome: entrada}

    async def invocar(**argumentos: Any) -> Any:
        resultado = await gateway.executar(
            entrada.nome,
            argumentos,
            ctx,
            chamada=Chamada(
                chamada_atual.get(),
                turno_id=ctx.etapa_painel or ctx.etapa_id,
                cartoes_retomados=cartoes_retomados() if cartoes_retomados is not None else None,
            ),
            catalogo=catalogo,
        )
        return conteudo_para_modelo(resultado)

    metadata = dict(entrada.metadata)
    if entrada.meta.somente_leitura is not None:
        metadata["somente_leitura"] = entrada.meta.somente_leitura
    return FerramentaGateway.from_function(
        coroutine=invocar,
        name=entrada.nome,
        description=entrada.descricao,
        args_schema=entrada.esquema,
        return_direct=entrada.meta.encerra,
        metadata=metadata,
        entrada=entrada,
        handle_tool_error=True,
    )
