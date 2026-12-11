"""Chamadas emitidas pelos workers e pelos atalhos do próprio produto."""

from dataclasses import replace
from functools import partial
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from app import gateway
from app.ferramentas.base import ContextoFerramenta, ErroFerramenta
from app.gateway.catalogo import entrada_nativa


async def executar_host(
    nome: str,
    argumentos: BaseModel,
    ctx: ContextoFerramenta,
    **opcoes_do_host: Any,
) -> Any:
    catalogo = None
    if opcoes_do_host:
        entrada = entrada_nativa(nome)
        catalogo = (
            {nome: replace(entrada, rodar=partial(entrada.rodar, **opcoes_do_host))}
            if entrada is not None
            else {}
        )
    resultado = await gateway.executar(
        nome,
        argumentos.model_dump(mode="json", exclude_unset=True),
        ctx,
        chamada=gateway.Chamada(
            chamada_id=f"host:{uuid4()}", origem="host", turno_id=ctx.etapa_painel or ctx.etapa_id
        ),
        catalogo=catalogo,
    )
    if resultado.erro is not None:
        raise ErroFerramenta(resultado.erro.mensagem)
    return resultado.conteudo
