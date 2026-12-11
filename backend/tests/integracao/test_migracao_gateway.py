"""Verifica a reversibilidade, as restrições e a exclusão de invocações da 0028."""

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from testcontainers.postgres import PostgresContainer

from app.modelos.tabelas import Conector, Conversa, InvocacaoFerramenta, PoliticaFerramentaMCP

pytestmark = pytest.mark.integracao
RAIZ = Path(__file__).resolve().parents[2]


def _conferir_0027(con: Connection) -> None:
    schema = inspect(con)
    assert con.scalar(text("SELECT version_num FROM alembic_version")) == "0027"
    assert not schema.has_table("invocacoes_ferramenta")
    assert not schema.has_table("politicas_ferramenta_mcp")
    assert "acao_hash" not in {coluna["name"] for coluna in schema.get_columns("aprovacoes")}
    assert con.execute(
        text("SELECT to_regtype('efeito_ferramenta'), to_regtype('politica_ferramenta_mcp')")
    ).one() == (None, None)


def _conferir_0028(con: Connection, cartao_legado: UUID) -> None:
    assert con.scalar(text("SELECT version_num FROM alembic_version")) == "0028"
    assert inspect(con).has_table("invocacoes_ferramenta")
    assert inspect(con).has_table("politicas_ferramenta_mcp")
    assert con.execute(
        text("SELECT acao_hash FROM aprovacoes WHERE id = :id"), {"id": cartao_legado}
    ).one() == (None,)


def _conferir_invocacoes(con: Connection, usuario: UUID, agente: UUID, aprovacao: UUID) -> None:
    conversas = Conversa.__table__
    invocacoes = InvocacaoFerramenta.__table__
    conversa = con.scalar(
        conversas.insert().values(usuario_id=usuario, agente_id=agente).returning(conversas.c.id)
    )
    chamada = invocacoes.insert().values(
        usuario_id=usuario,
        agente_id=agente,
        turno_id=uuid4(),
        chamada_id="chamada-1",
        ferramenta="consultar",
        acao_hash="a" * 64,
    )
    assert (
        con.scalar(
            chamada.values(
                conversa_id=conversa,
                aprovacao_id=aprovacao,
                resultado={"texto": "dado da conversa"},
            ).returning(invocacoes.c.efeito)
        )
        == "incerto"
    )

    with pytest.raises(IntegrityError, match="ux_invocacoes_chamada"), con.begin_nested():
        con.execute(chamada)
    with pytest.raises(IntegrityError, match="ux_invocacoes_aprovacao"), con.begin_nested():
        con.execute(chamada.values(chamada_id="chamada-2", aprovacao_id=aprovacao))

    sem_conversa = [
        con.scalar(chamada.values(chamada_id=f"rotina-{n}").returning(invocacoes.c.id))
        for n in (1, 2)
    ]
    con.execute(conversas.delete().where(conversas.c.id == conversa))
    assert set(con.scalars(invocacoes.select().with_only_columns(invocacoes.c.id))) == set(
        sem_conversa
    )


def _conferir_politica_mcp(con: Connection, usuario: UUID) -> None:
    conectores = Conector.__table__
    politicas = PoliticaFerramentaMCP.__table__
    conector = con.scalar(
        conectores.insert()
        .values(usuario_id=usuario, nome="Agenda", url="https://example.com/mcp")
        .returning(conectores.c.id)
    )
    criada = con.execute(
        politicas.insert()
        .values(usuario_id=usuario, conector_id=conector, ferramenta="listar", assinatura="a" * 64)
        .returning(politicas.c.politica, politicas.c.confirmada_pelo_usuario)
    ).one()
    assert criada == ("revisor", False)


def test_ida_e_volta_da_0028_e_unicidade_dos_pendentes(monkeypatch: pytest.MonkeyPatch) -> None:
    with PostgresContainer("pgvector/pgvector:pg16", driver="asyncpg") as postgres:
        url = postgres.get_connection_url()
        monkeypatch.setenv("DATABASE_URL", url)
        config = Config(str(RAIZ / "alembic.ini"))
        config.set_main_option("script_location", str(RAIZ / "migrations"))
        command.upgrade(config, "0027")

        engine = create_engine(url.replace("+asyncpg", "+psycopg", 1))
        try:
            usuario, agente, legado, pendente = (uuid4() for _ in range(4))
            dados = {"usuario": usuario, "agente": agente}
            with engine.begin() as con:
                con.execute(
                    text(
                        "INSERT INTO usuarios (id, email, nome, senha_hash) "
                        "VALUES (:usuario, 'qa@example.com', 'QA', 'teste')"
                    ),
                    dados,
                )
                con.execute(
                    text(
                        "INSERT INTO agentes (id, usuario_id, tipo, nome) "
                        "VALUES (:agente, :usuario, 'sora', 'Sora')"
                    ),
                    dados,
                )
                con.execute(
                    text(
                        "INSERT INTO aprovacoes "
                        "(id, usuario_id, agente_id, acao, avaliacao, expira_em) "
                        "VALUES (:id, :usuario, :agente, '{}', '{}', now() + interval '1 hour')"
                    ),
                    dados | {"id": legado},
                )

            command.upgrade(config, "head")
            com_hash = text(
                "INSERT INTO aprovacoes "
                "(id, usuario_id, agente_id, acao, avaliacao, expira_em, acao_hash) "
                "VALUES (:id, :usuario, :agente, '{}', '{}', now() + interval '1 hour', :hash)"
            )
            dados |= {"hash": "a" * 64}
            with engine.begin() as con:
                _conferir_0028(con, legado)
                con.execute(com_hash, dados | {"id": pendente})
                assert (
                    con.execute(
                        text(
                            com_hash.text
                            + " ON CONFLICT (usuario_id, acao_hash) WHERE status = 'pendente' "
                            "DO NOTHING RETURNING id"
                        ),
                        dados | {"id": uuid4()},
                    ).first()
                    is None
                )
                with pytest.raises(IntegrityError, match="ux_aprovacoes_acao_hash_pendente"):
                    with con.begin_nested():
                        con.execute(com_hash, dados | {"id": uuid4()})
                con.execute(com_hash, dados | {"id": uuid4(), "hash": None})
                con.execute(
                    text("UPDATE aprovacoes SET status = 'negada' WHERE id = :id"),
                    {"id": pendente},
                )
                con.execute(com_hash, dados | {"id": uuid4()})
                assert con.scalars(
                    text("SELECT status FROM aprovacoes WHERE acao_hash = :hash ORDER BY status"),
                    dados,
                ).all() == ["pendente", "negada"]
                _conferir_invocacoes(con, usuario, agente, legado)
                _conferir_politica_mcp(con, usuario)

            command.downgrade(config, "0027")
            with engine.connect() as con:
                _conferir_0027(con)
            command.upgrade(config, "head")
            with engine.connect() as con:
                _conferir_0028(con, legado)
        finally:
            engine.dispose()
