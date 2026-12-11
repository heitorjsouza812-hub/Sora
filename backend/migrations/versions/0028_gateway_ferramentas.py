"""Hash das aprovações, registro de invocações e políticas por ferramenta MCP."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

efeito_ferramenta = sa.Enum("nenhum", "confirmado", "incerto", name="efeito_ferramenta")
politica_ferramenta_mcp = sa.Enum(
    "revisor", "leitura", "precisa_de_voce", "liberada_em_rotina", name="politica_ferramenta_mcp"
)


def upgrade() -> None:
    # Cartões legados e cartões próprios podem continuar sem hash.
    op.add_column("aprovacoes", sa.Column("acao_hash", sa.String(64), nullable=True))
    op.create_index("ix_aprovacoes_acao_hash", "aprovacoes", ["usuario_id", "acao_hash"])
    op.create_index(
        "ux_aprovacoes_acao_hash_pendente",
        "aprovacoes",
        ["usuario_id", "acao_hash"],
        unique=True,
        postgresql_where=sa.text("status = 'pendente'"),
    )

    op.create_table(
        "invocacoes_ferramenta",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "usuario_id",
            sa.Uuid(),
            sa.ForeignKey("usuarios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("conversa_id", sa.Uuid(), sa.ForeignKey("conversas.id", ondelete="CASCADE")),
        sa.Column(
            "agente_id", sa.Uuid(), sa.ForeignKey("agentes.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("turno_id", sa.Uuid(), nullable=False),
        sa.Column("chamada_id", sa.Text(), nullable=False),
        sa.Column("ferramenta", sa.Text(), nullable=False),
        sa.Column("acao_hash", sa.String(64), nullable=False),
        sa.Column("aprovacao_id", sa.Uuid(), sa.ForeignKey("aprovacoes.id", ondelete="SET NULL")),
        sa.Column("efeito", efeito_ferramenta, nullable=False, server_default="incerto"),
        sa.Column("id_externo", sa.Text()),
        sa.Column("resultado", JSONB(none_as_null=True)),
        sa.Column("tentativas", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("terminado_em", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "ux_invocacoes_chamada",
        "invocacoes_ferramenta",
        ["usuario_id", "turno_id", "chamada_id"],
        unique=True,
    )
    op.create_index(
        "ux_invocacoes_aprovacao",
        "invocacoes_ferramenta",
        ["aprovacao_id"],
        unique=True,
        postgresql_where=sa.text("aprovacao_id IS NOT NULL"),
    )
    op.create_index("ix_invocacoes_acao_hash", "invocacoes_ferramenta", ["usuario_id", "acao_hash"])
    op.create_index("ix_invocacoes_conversa_id", "invocacoes_ferramenta", ["conversa_id"])
    op.create_index(
        "ix_invocacoes_incertas",
        "invocacoes_ferramenta",
        ["usuario_id", "criado_em"],
        postgresql_where=sa.text("efeito = 'incerto'"),
    )

    op.create_table(
        "politicas_ferramenta_mcp",
        sa.Column("usuario_id", sa.Uuid(), sa.ForeignKey("usuarios.id"), primary_key=True),
        sa.Column(
            "conector_id",
            sa.Uuid(),
            sa.ForeignKey("conectores.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("ferramenta", sa.Text(), primary_key=True),
        sa.Column("politica", politica_ferramenta_mcp, nullable=False, server_default="revisor"),
        sa.Column("sugestao", sa.Text()),
        sa.Column("assinatura", sa.String(64), nullable=False),
        sa.Column(
            "confirmada_pelo_usuario", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column(
            "visto_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("politicas_ferramenta_mcp")
    politica_ferramenta_mcp.drop(op.get_bind(), checkfirst=False)
    op.drop_table("invocacoes_ferramenta")
    efeito_ferramenta.drop(op.get_bind(), checkfirst=False)
    op.drop_index("ux_aprovacoes_acao_hash_pendente", table_name="aprovacoes")
    op.drop_index("ix_aprovacoes_acao_hash", table_name="aprovacoes")
    op.drop_column("aprovacoes", "acao_hash")
