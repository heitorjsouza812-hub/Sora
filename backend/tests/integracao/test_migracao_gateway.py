"""A 0028 é reversível e o PostgreSQL só impede duplicatas pendentes."""

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from testcontainers.postgres import PostgresContainer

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
                with pytest.raises(IntegrityError, match="ux_aprovacoes_acao_hash_pendente"):
                    with con.begin_nested():
                        con.execute(com_hash, dados | {"id": uuid4()})
                con.execute(
                    text("UPDATE aprovacoes SET status = 'negada' WHERE id = :id"),
                    {"id": pendente},
                )
                con.execute(com_hash, dados | {"id": uuid4()})
                assert con.scalars(
                    text("SELECT status FROM aprovacoes WHERE acao_hash = :hash ORDER BY status"),
                    dados,
                ).all() == ["pendente", "negada"]

            command.downgrade(config, "0027")
            with engine.connect() as con:
                _conferir_0027(con)
            command.upgrade(config, "head")
            with engine.connect() as con:
                _conferir_0028(con, legado)
        finally:
            engine.dispose()
