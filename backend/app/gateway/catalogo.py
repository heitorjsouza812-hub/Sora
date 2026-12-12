"""Entradas montadas pelo host. O modelo escolhe pelo nome e só fornece argumentos."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from importlib import import_module
from typing import Any

from pydantic import BaseModel

from app.ferramentas.base import ContextoFerramenta
from app.gateway.metadados import METADADOS
from app.gateway.tipos import MetaFerramenta

ArgumentosValidados = BaseModel | dict[str, Any]
Esquema = type[BaseModel] | dict[str, Any]
Implementacao = Callable[[ArgumentosValidados, ContextoFerramenta], Awaitable[Any]]


@dataclass(frozen=True, slots=True)
class EntradaFerramenta:
    nome: str
    esquema: Esquema
    rodar: Implementacao
    meta: MetaFerramenta
    descricao: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    escopo: ContextoFerramenta | None = None


def entrada_nativa(nome: str) -> EntradaFerramenta | None:
    from app.ferramentas.registro import (
        ESQUEMAS,
        MODULO_DA_FERRAMENTA,
        RegistrarEfeitoDeTeste,
        _registrar_efeito_de_teste,
    )
    from app.llm.falso import modelo_falso_ativo

    meta = METADADOS.get(nome, MetaFerramenta())
    if nome == "registrar_efeito_de_teste" and modelo_falso_ativo():

        async def efeito_de_teste(_args: ArgumentosValidados, ctx: ContextoFerramenta) -> str:
            return await _registrar_efeito_de_teste(ctx)

        return EntradaFerramenta(
            nome,
            RegistrarEfeitoDeTeste,
            efeito_de_teste,
            meta,
            (RegistrarEfeitoDeTeste.__doc__ or nome).strip(),
        )

    esquema = ESQUEMAS.get(nome)
    if esquema is None:
        return None
    modulo = MODULO_DA_FERRAMENTA.get(nome, f"app.ferramentas.{nome}")
    funcao: Implementacao = getattr(import_module(modulo), nome)
    return EntradaFerramenta(nome, esquema, funcao, meta, (esquema.__doc__ or nome).strip())
