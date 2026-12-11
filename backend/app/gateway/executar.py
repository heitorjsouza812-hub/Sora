"""Executa ferramentas no contexto definido pelo host."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from time import monotonic
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.ferramentas.base import PRAZO_FERRAMENTA_SEGUNDOS, ContextoFerramenta, ErroFerramenta
from app.gateway.catalogo import ArgumentosValidados, EntradaFerramenta, entrada_nativa
from app.gateway.tipos import (
    CartaoProprio,
    Chamada,
    ErroTipado,
    ResultadoFerramenta,
    StatusFerramenta,
)
from app.revisor import execucao as revisor
from app.revisor.contaminacao import marcar_se_externo
from app.revisor.politica import Politica, pode_sem_supervisao

registro = logging.getLogger(__name__)


def _validar(entrada: EntradaFerramenta, argumentos: dict[str, Any]) -> ArgumentosValidados:
    if not isinstance(argumentos, dict):
        raise ErroFerramenta("Os argumentos precisam ser um objeto.")
    if isinstance(entrada.esquema, dict):
        from app.ferramentas.catalogo_preguicoso import validar_argumentos

        validar_argumentos(entrada.esquema, argumentos)
        return argumentos
    return entrada.esquema.model_validate(argumentos)


async def executar(
    nome: str,
    argumentos: dict[str, Any],
    ctx: ContextoFerramenta,
    *,
    chamada: Chamada | None = None,
    catalogo: Mapping[str, EntradaFerramenta] | None = None,
) -> ResultadoFerramenta:
    inicio = monotonic()

    def falha(status: StatusFerramenta, codigo: str, mensagem: str) -> ResultadoFerramenta:
        return ResultadoFerramenta(
            status=status,
            erro=ErroTipado(codigo, mensagem),
            duracao_ms=int((monotonic() - inicio) * 1_000),
        )

    entrada = entrada_nativa(nome) if catalogo is None else catalogo.get(nome)
    if entrada is None:
        return falha(
            "negado", "ferramenta_desconhecida", "Ferramenta desconhecida ou não autorizada."
        )
    try:
        validados = _validar(entrada, argumentos)
    except (ValidationError, ErroFerramenta):
        return falha("erro", "argumentos_invalidos", "Argumentos inválidos. Confira o esquema.")

    # As ferramentas validam caminho, domínio e programa no serviço que detém o recurso.
    meta = entrada.meta
    if not meta.meta_catalogo:
        if meta.politica is None:
            return falha("negado", "politica_indisponivel", "Política da ferramenta indisponível.")
        if ctx.sem_supervisao and not pode_sem_supervisao(
            nome, somente_leitura=meta.somente_leitura
        ):
            return falha("negado", "sem_supervisao", revisor.SEM_SUPERVISAO)
        if meta.cartao_proprio is not CartaoProprio.SUBSTITUI:
            dados = chamada or Chamada("")
            try:
                negada = await revisor.conferir_acao(
                    nome,
                    argumentos,
                    ctx,
                    chamada_id=dados.chamada_id,
                    chamada_legada=dados.chamada_legada,
                    cartoes_retomados=dados.cartoes_retomados,
                    somente_leitura=meta.somente_leitura,
                )
            except (SQLAlchemyError, OSError, RuntimeError):
                registro.warning("política indisponível para %s", nome, exc_info=True)
                return falha(
                    "negado", "politica_indisponivel", "Política da ferramenta indisponível."
                )
            if negada is not None:
                return falha("negado", "acao_negada", negada)

    try:
        async with asyncio.timeout(PRAZO_FERRAMENTA_SEGUNDOS):
            conteudo = await entrada.rodar(validados, ctx)
    except ErroFerramenta as erro:
        return falha("erro", "erro_ferramenta", str(erro))
    except TimeoutError:
        resultado = falha("prazo", "prazo", "A ferramenta demorou demais.")
        if meta.politica is not Politica.LIVRE and not meta.meta_catalogo:
            resultado.efeito = "incerto"
        return resultado

    marcar_se_externo(nome, ctx)
    return ResultadoFerramenta(
        status="ok", conteudo=conteudo, duracao_ms=int((monotonic() - inicio) * 1_000)
    )
