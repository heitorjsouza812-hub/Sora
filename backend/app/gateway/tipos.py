"""Contratos da execução, preenchidos pelo host."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from app.revisor.politica import Politica


class CartaoProprio(StrEnum):
    NENHUM = "nenhum"
    SUBSTITUI = "substitui"
    CONDICIONAL = "condicional"


@dataclass(frozen=True, slots=True)
class MetaFerramenta:
    politica: Politica | None = None
    cartao_proprio: CartaoProprio = CartaoProprio.NENHUM
    meta_catalogo: bool = False
    somente_leitura: bool | None = None
    encerra: bool = False


@dataclass(frozen=True, slots=True)
class Chamada:
    chamada_id: str
    origem: Literal["modelo", "catalogo", "host"] = "modelo"
    turno_id: UUID | None = None
    chamada_legada: str | None = None
    cartoes_retomados: set[str] | None = None


@dataclass(frozen=True, slots=True)
class ErroTipado:
    codigo: str
    mensagem: str


StatusFerramenta = Literal["ok", "erro", "negado", "precisa_aprovacao", "cancelado", "prazo"]
EfeitoFerramenta = Literal["nenhum", "confirmado", "incerto"]


@dataclass(slots=True)
class ResultadoFerramenta:
    status: StatusFerramenta
    conteudo: Any = None
    erro: ErroTipado | None = None
    evidencia: dict[str, Any] | None = None
    artefatos: list[str] = field(default_factory=list)
    duracao_ms: int = 0
    efeito: EfeitoFerramenta = "nenhum"
