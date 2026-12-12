"""Executa ferramentas no contexto definido pelo host."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import replace
from time import monotonic
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from app.ferramentas.base import PRAZO_FERRAMENTA_SEGUNDOS, ContextoFerramenta, ErroFerramenta
from app.gateway.autorizacao import conferir_acao
from app.gateway.catalogo import ArgumentosValidados, EntradaFerramenta, entrada_nativa
from app.gateway.consequencias import Preparacao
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

    if entrada.escopo is not None and entrada.escopo != ctx:
        return falha("negado", "escopo_invalido", "Ferramenta fora do escopo deste turno.")

    meta = entrada.meta
    if not meta.meta_catalogo and meta.politica is None:
        return falha("negado", "politica_indisponivel", "Política da ferramenta indisponível.")
    preparacao = Preparacao()
    em_execucao = False

    try:
        async with asyncio.timeout(PRAZO_FERRAMENTA_SEGUNDOS):
            if not meta.meta_catalogo:
                if meta.cartao_proprio is CartaoProprio.SUBSTITUI:
                    if ctx.sem_supervisao and not pode_sem_supervisao(
                        nome, somente_leitura=meta.somente_leitura
                    ):
                        return falha("negado", "sem_supervisao", revisor.SEM_SUPERVISAO)
                else:
                    dados = chamada or Chamada(f"gateway:{uuid4()}")
                    try:
                        negada, preparacao = await conferir_acao(entrada, validados, ctx, dados)
                    except (SQLAlchemyError, RedisError, OSError, RuntimeError) as erro:
                        registro.warning(
                            "Política indisponível para %s (%s)", nome, type(erro).__name__
                        )
                        return falha(
                            "negado",
                            "politica_indisponivel",
                            "Política da ferramenta indisponível.",
                        )
                    if negada is not None:
                        return falha("negado", "acao_negada", negada)

            em_execucao = True
            conteudo = await _rodar(entrada, validados, ctx, preparacao)
    except ValidationError:
        return falha("erro", "argumentos_invalidos", "Argumentos inválidos. Confira o esquema.")
    except ErroFerramenta as erro:
        return falha("erro", "erro_ferramenta", str(erro))
    except TimeoutError:
        if not em_execucao:
            return falha("negado", "politica_indisponivel", "Não deu tempo de verificar a ação.")
        resultado = falha("prazo", "prazo", "A ferramenta demorou demais.")
        if meta.politica is not Politica.LIVRE and not meta.meta_catalogo:
            resultado.efeito = "incerto"
        return resultado

    marcar_se_externo(nome, ctx)
    duracao = int((monotonic() - inicio) * 1_000)
    if isinstance(conteudo, ResultadoFerramenta):
        return replace(conteudo, duracao_ms=duracao)
    return ResultadoFerramenta(status="ok", conteudo=conteudo, duracao_ms=duracao)


async def _rodar(
    entrada: EntradaFerramenta,
    argumentos: ArgumentosValidados,
    ctx: ContextoFerramenta,
    preparacao: Preparacao,
) -> Any:
    if preparacao.alvos is None:
        return await entrada.rodar(argumentos, ctx)
    from app.navegador.arvore.motor import ALVOS_AUTORIZADOS

    token = ALVOS_AUTORIZADOS.set(preparacao.alvos)
    try:
        return await entrada.rodar(argumentos, ctx)
    finally:
        ALVOS_AUTORIZADOS.reset(token)
