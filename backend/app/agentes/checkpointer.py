"""Checkpointer dos agentes (especificação §6.1, "Como uma etapa roda" e
"Pausas e retomada").

``AsyncPostgresSaver`` (``langgraph-checkpoint-postgres``, driver ``psycopg``
3) no mesmo PostgreSQL, em tabelas próprias criadas pelo ``setup()``. Cada
etapa roda com ``thread_id = "etapa:{etapa_id}"``.

A URL é sempre convertida por ``app.core.config.url_psycopg``: a
``DATABASE_URL`` do SQLAlchemy vem como ``postgresql+asyncpg://``, que o
psycopg não entende.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import url_psycopg

TAMANHO_DO_POOL = 10

OPCOES_DE_CONEXAO: dict[str, Any] = {
    "autocommit": True,  # o saver controla as próprias transações
    "prepare_threshold": 0,  # sem prepared statements (funciona atrás de pgbouncer)
    "row_factory": dict_row,  # o saver lê as linhas como dicionário
}
"""Opções que o ``AsyncPostgresSaver`` exige em cada conexão do pool."""


def thread_da_etapa(etapa_id: UUID) -> str:
    """``"etapa:{etapa_id}"``."""
    return f"etapa:{etapa_id}"


def thread_da_tarefa_canal(tarefa_id: UUID, turno_seq: int) -> str:
    """Thread de um turno de tarefa de grupo: cada turno começa limpo (o pacote do canal já traz
    o histórico) e a retomada de um cartão volta exatamente ao turno que pausou."""
    return f"canal-tarefa:{tarefa_id}:{turno_seq}"


def thread_da_conversa(conversa_id: UUID) -> str:
    """Thread da Sora ou de um agente individual numa conversa: ``"conversa:{id}"``."""
    return f"conversa:{conversa_id}"


async def pausa_da_conversa(
    sessao, saver, conversa_id: UUID, cartao: str
) -> tuple[str, str] | None:
    """Localiza o interrupt do cartão no checkpoint atual, inclusive de turnos anteriores."""
    from sqlalchemy import text

    base = thread_da_conversa(conversa_id)
    threads = await sessao.scalars(
        text(
            "SELECT DISTINCT w.thread_id FROM checkpoint_writes w "
            "WHERE (w.thread_id = :base OR w.thread_id LIKE :pedidos) "
            "AND w.checkpoint_ns = '' AND w.channel = '__interrupt__' "
            "AND w.checkpoint_id = (SELECT max(c.checkpoint_id) FROM checkpoints c "
            "WHERE c.thread_id = w.thread_id AND c.checkpoint_ns = '')"
        ),
        {"base": base, "pedidos": f"{base}:pedido:%"},
    )
    for thread in threads:
        checkpoint = await saver.aget_tuple({"configurable": {"thread_id": thread}})
        for _, canal, pausas in checkpoint.pending_writes if checkpoint else ():
            if canal == "__interrupt__":
                for pausa in pausas:
                    valor = pausa.value
                    if isinstance(valor, dict) and cartao in (
                        valor.get("aprovacao_id"),
                        valor.get("pergunta_id"),
                    ):
                        return thread, pausa.id
    return None


PEDIDO_NA_THREAD = ":pedido:"


def pedido_da_thread(thread: str) -> UUID | None:
    """``conversa:{id}:pedido:{mensagem_id}`` → ``mensagem_id`` (o pedido do usuário)."""
    if PEDIDO_NA_THREAD not in thread:
        return None
    try:
        return UUID(thread.rsplit(PEDIDO_NA_THREAD, 1)[1])
    except ValueError:
        return None


async def pedidos_dos_cartoes(sessao, conversa_id: UUID) -> dict[UUID, UUID]:
    """Cartão (aprovação ou pergunta) → pedido do usuário cujo turno pausou nele.

    Vem da pausa gravada no checkpoint de cada pedido (``conversa:{id}:pedido:{mensagem_id}``),
    que é onde o worker procura o cartão para retomar (``pausa_da_conversa``). Cartão cuja pausa
    ainda não foi gravada fica fora. Sem as tabelas do checkpointer (nenhum turno rodou), vazio.
    """
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from sqlalchemy import text

    if await sessao.scalar(text("SELECT to_regclass('checkpoint_writes')")) is None:
        return {}
    linhas = await sessao.execute(
        text(
            "SELECT thread_id, type, blob FROM checkpoint_writes "
            "WHERE thread_id LIKE :pedidos AND checkpoint_ns = '' AND channel = '__interrupt__'"
        ),
        {"pedidos": f"{thread_da_conversa(conversa_id)}{PEDIDO_NA_THREAD}%"},
    )
    serde = JsonPlusSerializer()
    cartoes: dict[UUID, UUID] = {}
    for thread, tipo, blob in linhas:
        pedido = pedido_da_thread(thread)
        if pedido is None:
            continue
        try:
            pausas = serde.loads_typed((tipo, bytes(blob)))
        except Exception:  # pausa ilegível não muda nada: o cartão fica sem pedido conhecido
            continue
        for pausa in pausas if isinstance(pausas, list | tuple) else [pausas]:
            valor = getattr(pausa, "value", None)
            if not isinstance(valor, dict):
                continue
            for chave in ("aprovacao_id", "pergunta_id"):
                try:
                    cartoes[UUID(str(valor[chave]))] = pedido
                except (KeyError, ValueError):
                    pass
    return cartoes


async def abrir_checkpointer(
    database_url: str, *, tamanho_do_pool: int = TAMANHO_DO_POOL
) -> AsyncPostgresSaver:
    """Abre o checkpointer (uma vez por worker) e roda o ``setup()``.

    Aceita a ``DATABASE_URL`` crua ou já convertida; sempre usa a do psycopg.
    """
    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        url_psycopg(database_url),
        min_size=1,
        max_size=tamanho_do_pool,
        kwargs=OPCOES_DE_CONEXAO,
        open=False,
    )
    await pool.open()
    try:
        saver = AsyncPostgresSaver(pool)  # type: ignore[arg-type]
        await saver.setup()
    except BaseException:
        await pool.close()
        raise
    return saver


async def fechar_checkpointer(checkpointer: AsyncPostgresSaver) -> None:
    """Fecha o pool do checkpointer no desligamento do worker."""
    await checkpointer.conn.close()  # o pool aberto em ``abrir_checkpointer``
