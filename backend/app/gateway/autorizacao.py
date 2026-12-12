"""Liga a política do catálogo e a consequência observada ao revisor.

O revisor do PR #19 continua classificando ferramentas externas pelo verbo e pelos
argumentos. A consequência observada aqui só complementa essa classificação nas
ferramentas internas de navegador e terminal. O cartão gravado precisa levar essa
evidência para que cartao_obrigatorio e cartao_sempre a reconheçam também na retomada.
O juiz, seu prazo e a reserva ficam no revisor.
"""

from __future__ import annotations

from pydantic import BaseModel

from app.ferramentas.base import ContextoFerramenta
from app.gateway.catalogo import ArgumentosValidados, EntradaFerramenta
from app.gateway.consequencias import Preparacao, preparar_consequencia
from app.gateway.tipos import Chamada
from app.revisor import execucao as revisor


async def conferir_acao(
    entrada: EntradaFerramenta,
    argumentos: ArgumentosValidados,
    ctx: ContextoFerramenta,
    chamada: Chamada,
) -> tuple[str | None, Preparacao]:
    preparacao = await preparar_consequencia(entrada.nome, argumentos, ctx)
    dados = (
        argumentos.model_dump(mode="json", exclude_unset=True)
        if isinstance(argumentos, BaseModel)
        else argumentos
    )
    negada = await revisor.conferir_acao(
        entrada.nome,
        preparacao.argumentos_do_cartao(dados),
        ctx,
        chamada_id=chamada.chamada_id,
        chamada_legada=chamada.chamada_legada,
        cartoes_retomados=chamada.cartoes_retomados,
        somente_leitura=entrada.meta.somente_leitura,
        politica=entrada.meta.politica,
        consequencia_gateway=preparacao.consequencia,
        acao_examinada=preparacao.examinada,
    )
    return negada, preparacao
