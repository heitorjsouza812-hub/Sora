"""Carrega as ferramentas dos servidores MCP do usuário para o turno de um agente.

Nunca derruba o turno: sem conectores, com servidor fora do ar ou com prazo estourado, o agente
só fica sem essas ferramentas. Sem supervisão (rotina) só entram as de leitura.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.ferramentas.base import ContextoFerramenta
    from app.gateway.ferramenta_langchain import FerramentaGateway

registro = logging.getLogger(__name__)
PRAZO_CARGA_SEGUNDOS = 20


async def ferramentas_dos_conectores(
    ctx: ContextoFerramenta,
) -> list[FerramentaGateway]:
    from app.conectores.ferramenta import ambiente_local, servidores_do_usuario
    from app.conectores.servidores import carregar_ferramentas
    from app.ferramentas.infra import abrir_sessao
    from app.gateway.ferramenta_langchain import montar_ferramenta
    from app.revisor.politica import pode_sem_supervisao

    try:
        async with abrir_sessao() as sessao:
            servidores = await servidores_do_usuario(sessao, ctx.usuario_id)
        if not servidores:
            return []
        ferramentas = await asyncio.wait_for(
            carregar_ferramentas(servidores, ctx, ambiente_local=ambiente_local()),
            PRAZO_CARGA_SEGUNDOS,
        )
    except Exception:
        registro.warning("conectores MCP indisponíveis para %s", ctx.usuario_id, exc_info=True)
        return []
    return [
        montar_ferramenta(entrada, ctx)
        for entrada in ferramentas
        if not ctx.sem_supervisao
        or pode_sem_supervisao(entrada.nome, somente_leitura=entrada.meta.somente_leitura)
    ]
