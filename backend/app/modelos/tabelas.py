"""Tabelas SQLAlchemy 2 da fase 1 e memória futura; especificação §§1 e 8.2."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from app.modelos.base import Base
from app.modelos.enumeracoes import (
    AutorMensagem,
    EfeitoFerramenta,
    Movimento,
    OrigemMemoria,
    PoliticaFerramentaMcp,
    Prioridade,
    StatusAprovacao,
    StatusCadeia,
    StatusEtapa,
    TipoAgente,
    TipoConversa,
    TipoEntrega,
    TipoMemoria,
    TipoPasso,
    TipoProvedor,
)


class Vetor(UserDefinedType[Any]):
    """Tipo pgvector parametrizado pela dimensão do embedding."""

    cache_ok = True

    def __init__(self, dimensoes: int) -> None:
        self.dimensoes = dimensoes

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dimensoes})"


def enum_bd(tipo: type[Any], nome: str) -> Enum:
    """Cria um enum PostgreSQL com os valores textuais da especificação."""
    return Enum(tipo, name=nome, values_callable=lambda itens: [item.value for item in itens])


class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(Text, unique=True)
    nome: Mapped[str] = mapped_column(Text)
    idioma: Mapped[str] = mapped_column(Text, default="pt-BR", server_default="pt-BR")
    plano: Mapped[str] = mapped_column(Text, default="gratis", server_default="gratis")
    senha_hash: Mapped[str] = mapped_column(Text)
    email_verificado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    prioridade: Mapped[Prioridade] = mapped_column(
        enum_bd(Prioridade, "prioridade"),
        default=Prioridade.CUSTO,
        server_default="custo",
    )
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # 0025 (Onda 3): relê a conversa a cada N mensagens do usuário (0 = desligado).
    aprender_a_cada: Mapped[int] = mapped_column(Integer, default=20, server_default="20")


# Login e cadastro procuram por lower(email): sem este índice a consulta varre a tabela.
Index("ix_usuarios_email_minusculo", func.lower(Usuario.email), unique=True)


class Agente(Base):
    __tablename__ = "agentes"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    tipo: Mapped[TipoAgente] = mapped_column(enum_bd(TipoAgente, "tipo_agente"))
    nome: Mapped[str] = mapped_column(Text)
    funcao: Mapped[str] = mapped_column(Text, default="", server_default="")
    papel: Mapped[str] = mapped_column(Text, default="", server_default="")
    cor: Mapped[str] = mapped_column(Text, default="#E2ECFF", server_default="#E2ECFF")
    movimento: Mapped[Movimento] = mapped_column(
        enum_bd(Movimento, "movimento"), default=Movimento.GIRA, server_default="gira"
    )
    nivel_padrao: Mapped[str] = mapped_column(Text, default="N2", server_default="N2")
    modelo_padrao: Mapped[str | None] = mapped_column(Text)
    ferramentas: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default=text("'{}'")
    )
    cadeia_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("cadeias.id", use_alter=True, name="agentes_cadeia_id_fkey")
    )
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    apagado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 0005: fila (app/filas) e navegador persistente (app/navegador/perfis.py)
    fila_pausada: Mapped[bool] = mapped_column(default=False, server_default="false")
    limite_tarefas: Mapped[int] = mapped_column(default=2, server_default="2")
    # Farol (C1): bot novo nasce com o navegador só dele; os existentes mantêm a escolha. O
    # padrão do banco não muda (sem migração): toda criação de agente passa pelo ORM.
    perfil_navegador: Mapped[str] = mapped_column(
        Text, default="agente", server_default="compartilhado"
    )
    perfil_navegador_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("perfis_navegador.id", use_alter=True, name="agentes_perfil_navegador_id_fkey")
    )
    # 0008: instruções próprias aprovadas pelo usuário (``propor_instrucoes``)
    instrucoes: Mapped[str] = mapped_column(Text, default="", server_default="")
    # 0015: padrão do bot no seletor do campo de mensagem (``app/preferencias_conversa.py``).
    # ``modelo_padrao`` (acima) só vale com ``provedor_padrao_id``; sem ele, o seletor de sempre.
    provedor_padrao_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("provedores.id", ondelete="SET NULL")
    )
    raciocinio_padrao: Mapped[str] = mapped_column(Text, default="auto", server_default="auto")
    permissao_padrao: Mapped[str] = mapped_column(
        Text, default="perguntar", server_default="perguntar"
    )


class Conversa(Base):
    __tablename__ = "conversas"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    tipo: Mapped[TipoConversa] = mapped_column(
        enum_bd(TipoConversa, "tipo_conversa"),
        default=TipoConversa.CHAT,
        server_default="chat",
    )
    titulo: Mapped[str | None] = mapped_column(Text)
    aprovada_versao: Mapped[int | None]
    privada: Mapped[bool] = mapped_column(default=False, server_default="false")
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # 0004: compactação do histórico (app/memoria/compactacao.py)
    resumo_compactado: Mapped[str | None] = mapped_column(Text)
    compactado_ate: Mapped[int | None]
    # 0025: até onde "aprender com correções" já releu (``app/memoria/aprendizado.py``)
    aprendizado_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Mensagem(Base):
    __tablename__ = "mensagens"
    __table_args__ = (Index("ix_mensagens_conversa_id_criada_em", "conversa_id", "criada_em"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    conversa_id: Mapped[UUID] = mapped_column(ForeignKey("conversas.id"))
    autor: Mapped[AutorMensagem] = mapped_column(enum_bd(AutorMensagem, "autor_msg"))
    agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    conteudo: Mapped[str] = mapped_column(Text)
    anexos: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    visivel: Mapped[bool] = mapped_column(default=True, server_default="true")
    responde_a: Mapped[UUID | None] = mapped_column(ForeignKey("mensagens.id"))
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # 0004: salto da corrente de mensagens entre agentes (app/orquestrador/saltos.py)
    estado: Mapped[str] = mapped_column(Text, default="concluida", server_default="concluida")
    fontes: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    avaliacao: Mapped[int | None] = mapped_column(Integer)
    salto: Mapped[int] = mapped_column(default=0, server_default="0")


class Roteamento(Base):
    __tablename__ = "roteamentos"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    mensagem_id: Mapped[UUID] = mapped_column(ForeignKey("mensagens.id"))
    saida: Mapped[dict[str, Any]] = mapped_column(JSONB)
    modelo: Mapped[str] = mapped_column(Text)
    confianca: Mapped[float] = mapped_column(Float)
    escalou: Mapped[bool] = mapped_column(default=False, server_default="false")
    latencia_ms: Mapped[int]
    rotulo: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    fonte_rotulo: Mapped[str | None] = mapped_column(Text)
    laya_saida: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    laya_latencia_ms: Mapped[int | None]
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Cadeia(Base):
    __tablename__ = "cadeias"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    conversa_id: Mapped[UUID] = mapped_column(ForeignKey("conversas.id"))
    pedido_id: Mapped[UUID] = mapped_column(ForeignKey("mensagens.id"))
    status: Mapped[StatusCadeia] = mapped_column(
        enum_bd(StatusCadeia, "status_cadeia"),
        default=StatusCadeia.PLANEJANDO,
        server_default="planejando",
    )
    plano: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    versao: Mapped[int] = mapped_column(default=1, server_default="1")
    rodada: Mapped[int] = mapped_column(default=0, server_default="0")
    passos: Mapped[int] = mapped_column(default=0, server_default="0")
    orcamento_tokens: Mapped[int]
    tokens_usados: Mapped[int] = mapped_column(default=0, server_default="0")
    custo_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0, server_default="0")
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    concluida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Etapa(Base):
    __tablename__ = "etapas"
    __table_args__ = (UniqueConstraint("cadeia_id", "ordem", "tentativa"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    cadeia_id: Mapped[UUID] = mapped_column(ForeignKey("cadeias.id"))
    ordem: Mapped[int]
    depende_de: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), default=list, server_default=text("'{}'")
    )
    especialista: Mapped[str] = mapped_column(Text)
    agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    titulo: Mapped[str] = mapped_column(Text, default="", server_default="")
    nivel: Mapped[str] = mapped_column(Text)
    modelo: Mapped[str | None] = mapped_column(Text)
    tarefa: Mapped[str] = mapped_column(Text)
    saida: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[StatusEtapa] = mapped_column(
        enum_bd(StatusEtapa, "status_etapa"),
        default=StatusEtapa.PENDENTE,
        server_default="pendente",
    )
    tentativa: Mapped[int] = mapped_column(default=1, server_default="1")
    tokens: Mapped[int] = mapped_column(default=0, server_default="0")
    custo_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0, server_default="0")
    erro: Mapped[str | None] = mapped_column(Text)
    iniciada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    concluida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Passo(Base):
    __tablename__ = "passos"
    __table_args__ = (Index("ix_passos_etapa_id_iniciado_em", "etapa_id", "iniciado_em"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    etapa_id: Mapped[UUID] = mapped_column(ForeignKey("etapas.id"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    tipo: Mapped[TipoPasso] = mapped_column(enum_bd(TipoPasso, "tipo_passo"))
    texto: Mapped[str] = mapped_column(Text)
    ferramenta: Mapped[str | None] = mapped_column(Text)
    acao: Mapped[str | None] = mapped_column(Text)
    parametros: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    resultado: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    para_agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    status: Mapped[str] = mapped_column(Text, default="executando", server_default="executando")
    iniciado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Entrega(Base):
    __tablename__ = "entregas"
    __table_args__ = (Index("ix_entregas_conversa_id_versao", "conversa_id", "versao"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    conversa_id: Mapped[UUID] = mapped_column(ForeignKey("conversas.id"))
    cadeia_id: Mapped[UUID] = mapped_column(ForeignKey("cadeias.id"))
    etapa_id: Mapped[UUID | None] = mapped_column(ForeignKey("etapas.id"))
    agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    versao: Mapped[int]
    tipo: Mapped[TipoEntrega] = mapped_column(enum_bd(TipoEntrega, "tipo_entrega"))
    titulo: Mapped[str] = mapped_column(Text)
    resumo: Mapped[str] = mapped_column(Text)
    conteudo: Mapped[dict[str, Any] | list[Any] | str] = mapped_column(JSONB)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Anexo(Base):
    __tablename__ = "anexos"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    nome: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    tamanho: Mapped[int]
    caminho: Mapped[str] = mapped_column(Text)
    origem: Mapped[str] = mapped_column(Text, default="usuario", server_default="usuario")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # 0022: Biblioteca de arquivos
    pasta_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("pastas_biblioteca.id", ondelete="SET NULL")
    )
    favorito: Mapped[bool] = mapped_column(default=False, server_default="false")


Index("ix_anexos_usuario_criado", Anexo.usuario_id, Anexo.criado_em)


class PastaBiblioteca(Base):
    """Pasta da Biblioteca de arquivos (migração 0022). Apagar a pasta não apaga os arquivos."""

    __tablename__ = "pastas_biblioteca"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    nome: Mapped[str] = mapped_column(Text)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


Index(
    "ux_pastas_biblioteca_nome",
    PastaBiblioteca.usuario_id,
    func.lower(PastaBiblioteca.nome),
    unique=True,
)


class Provedor(Base):
    __tablename__ = "provedores"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    tipo: Mapped[TipoProvedor] = mapped_column(enum_bd(TipoProvedor, "tipo_provedor"))
    base_url: Mapped[str | None] = mapped_column(Text)
    chave_cifrada: Mapped[bytes | None] = mapped_column(LargeBinary)
    chave_final: Mapped[str | None] = mapped_column(Text)
    teto_mensal_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    falhas_seguidas: Mapped[int] = mapped_column(default=0, server_default="0")
    pausado_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    apagado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChaveProvedor(Base):
    """Chave extra de uma conexão (migração 0019): quando a principal bate no limite, o mesmo
    modelo continua com a próxima chave. Cifrada como a principal (AAD com o id desta linha)."""

    __tablename__ = "chaves_provedor"
    __table_args__ = (Index("ix_chaves_provedor_provedor", "provedor_id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    provedor_id: Mapped[UUID] = mapped_column(ForeignKey("provedores.id", ondelete="CASCADE"))
    chave_cifrada: Mapped[bytes] = mapped_column(LargeBinary)
    chave_final: Mapped[str | None] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModeloReserva(Base):
    """Modelos reserva da conta (migração 0019): só valem quando há um modelo fixo escolhido e
    ele falha; a troca aparece na conversa."""

    __tablename__ = "modelos_reserva"
    __table_args__ = (UniqueConstraint("usuario_id", "provedor_id", "modelo"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    provedor_id: Mapped[UUID] = mapped_column(ForeignKey("provedores.id", ondelete="CASCADE"))
    modelo: Mapped[str] = mapped_column(Text)
    ordem: Mapped[int] = mapped_column(default=0, server_default="0")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModeloDisponivel(Base):
    __tablename__ = "modelos_disponiveis"
    __table_args__ = (UniqueConstraint("provedor_id", "modelo"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    provedor_id: Mapped[UUID] = mapped_column(ForeignKey("provedores.id"))
    modelo: Mapped[str] = mapped_column(Text)
    nivel: Mapped[str] = mapped_column(Text)
    capacidades: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default=text("'{}'")
    )
    contexto: Mapped[int]
    preco_entrada: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    preco_saida: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    velocidade_tps: Mapped[int | None]
    origem: Mapped[str] = mapped_column(Text, default="catalogo", server_default="catalogo")
    ativo: Mapped[bool] = mapped_column(default=True, server_default="true")


class ChamadaModelo(Base):
    __tablename__ = "chamadas_modelo"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    cadeia_id: Mapped[UUID | None] = mapped_column(ForeignKey("cadeias.id"))
    etapa_id: Mapped[UUID | None] = mapped_column(ForeignKey("etapas.id"))
    provedor_id: Mapped[UUID | None] = mapped_column(ForeignKey("provedores.id"))
    papel: Mapped[str] = mapped_column(Text)
    modelo: Mapped[str] = mapped_column(Text)
    nivel: Mapped[str] = mapped_column(Text)
    tokens_entrada: Mapped[int]
    tokens_saida: Mapped[int]
    custo_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6))
    latencia_ms: Mapped[int]
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Pergunta(Base):
    __tablename__ = "perguntas"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    conversa_id: Mapped[UUID] = mapped_column(ForeignKey("conversas.id"))
    cadeia_id: Mapped[UUID | None] = mapped_column(ForeignKey("cadeias.id"))
    grupo_id: Mapped[UUID | None] = mapped_column(ForeignKey("canais_equipe.id", use_alter=True))
    texto: Mapped[str] = mapped_column(Text)
    opcoes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    resposta_livre: Mapped[bool] = mapped_column(default=False, server_default="false")
    resposta: Mapped[str | None] = mapped_column(Text)
    respondida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Aprovacao(Base):
    __tablename__ = "aprovacoes"
    __table_args__ = (
        Index("ix_aprovacoes_acao_hash", "usuario_id", "acao_hash"),
        Index(
            "ux_aprovacoes_acao_hash_pendente",
            "usuario_id",
            "acao_hash",
            unique=True,
            postgresql_where=text("status = 'pendente'"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    etapa_id: Mapped[UUID | None] = mapped_column(ForeignKey("etapas.id"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    grupo_id: Mapped[UUID | None] = mapped_column(ForeignKey("canais_equipe.id", use_alter=True))
    acao: Mapped[dict[str, Any]] = mapped_column(JSONB)
    acao_hash: Mapped[str | None] = mapped_column(String(64))
    avaliacao: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[StatusAprovacao] = mapped_column(
        enum_bd(StatusAprovacao, "status_aprovacao"),
        default=StatusAprovacao.PENDENTE,
        server_default="pendente",
    )
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decidida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InvocacaoFerramenta(Base):
    __tablename__ = "invocacoes_ferramenta"
    __table_args__ = (
        Index("ux_invocacoes_chamada", "usuario_id", "turno_id", "chamada_id", unique=True),
        Index(
            "ux_invocacoes_aprovacao",
            "aprovacao_id",
            unique=True,
            postgresql_where=text("aprovacao_id IS NOT NULL"),
        ),
        Index("ix_invocacoes_acao_hash", "usuario_id", "acao_hash"),
        Index("ix_invocacoes_conversa_id", "conversa_id"),
        Index(
            "ix_invocacoes_incertas",
            "usuario_id",
            "criado_em",
            postgresql_where=text("efeito = 'incerto'"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"))
    conversa_id: Mapped[UUID | None] = mapped_column(ForeignKey("conversas.id", ondelete="CASCADE"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id", ondelete="CASCADE"))
    turno_id: Mapped[UUID]
    chamada_id: Mapped[str] = mapped_column(Text)
    ferramenta: Mapped[str] = mapped_column(Text)
    acao_hash: Mapped[str] = mapped_column(String(64))
    aprovacao_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("aprovacoes.id", ondelete="SET NULL")
    )
    efeito: Mapped[EfeitoFerramenta] = mapped_column(
        enum_bd(EfeitoFerramenta, "efeito_ferramenta"), server_default="incerto"
    )
    id_externo: Mapped[str | None] = mapped_column(Text)
    resultado: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    tentativas: Mapped[int] = mapped_column(server_default="1")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    terminado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RegraPermissao(Base):
    __tablename__ = "regras_permissao"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    ferramenta: Mapped[str] = mapped_column(Text)
    condicao: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RegistroAcao(Base):
    __tablename__ = "registro_acoes"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    etapa_id: Mapped[UUID | None] = mapped_column(ForeignKey("etapas.id"))
    ferramenta: Mapped[str] = mapped_column(Text)
    resumo: Mapped[str] = mapped_column(Text)
    aprovacao_id: Mapped[UUID | None] = mapped_column(ForeignKey("aprovacoes.id"))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Evidencia(Base):
    __tablename__ = "evidencias"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    pergunta: Mapped[str] = mapped_column(Text)
    resposta: Mapped[str] = mapped_column(Text)
    ocorreu_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    processada: Mapped[bool] = mapped_column(default=False, server_default="false")


class Memoria(Base):
    __tablename__ = "memorias"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    tipo: Mapped[TipoMemoria] = mapped_column(enum_bd(TipoMemoria, "tipo_memoria"))
    conteudo: Mapped[str] = mapped_column(String(500))
    origem: Mapped[OrigemMemoria] = mapped_column(enum_bd(OrigemMemoria, "origem_memoria"))
    travada: Mapped[bool] = mapped_column(default=False, server_default="false")
    evidencias: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    data_referencia: Mapped[date | None] = mapped_column(Date)
    embedding: Mapped[Any | None] = mapped_column(Vetor(768))
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    apagada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Sessao(Base):
    __tablename__ = "sessoes"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    __table_args__ = (
        Index("ix_sessoes_anterior_hash", "anterior_hash"),
        Index("ix_sessoes_historico_hashes", "historico_hashes", postgresql_using="gin"),
        Index("ix_sessoes_usuario_id", "usuario_id"),
    )
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    anterior_hash: Mapped[str | None] = mapped_column(Text)
    anterior_rotacionado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    par_atual_cifrado: Mapped[bytes | None] = mapped_column(LargeBinary)
    historico_hashes: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    reemissoes: Mapped[int] = mapped_column(default=0, server_default="0")
    """Reemissões seguidas a partir do mesmo token anterior (`contas.classificar_token`)."""
    cliente: Mapped[str] = mapped_column(Text, default="web", server_default="web")
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    encerrada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(INET)
    agente_usuario: Mapped[str | None] = mapped_column(Text)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Convite(Base):
    __tablename__ = "convites"
    codigo: Mapped[str] = mapped_column(Text, primary_key=True)
    usos_restantes: Mapped[int] = mapped_column(default=1, server_default="1")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TokenEmail(Base):
    __tablename__ = "tokens_email"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    tipo: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    usado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Relato(Base):
    """ "Relatar problema" (migração 0018): texto do usuário e diagnóstico, já mascarados."""

    __tablename__ = "relatos"
    __table_args__ = (Index("ix_relatos_usuario_criado", "usuario_id", "criado_em"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    texto: Mapped[str] = mapped_column(Text)
    diagnostico: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------- 0004: peças adaptadas do Rakazo (docs/referencias/rakazo.md) ----------


class Rotina(Base):
    """Lembretes e pedidos agendados (``app/rotinas``)."""

    __tablename__ = "rotinas"
    __table_args__ = (Index("ix_rotinas_ativa_proxima_execucao", "ativa", "proxima_execucao"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    conversa_id: Mapped[UUID | None] = mapped_column(ForeignKey("conversas.id"))
    titulo: Mapped[str] = mapped_column(Text)
    pedido: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    expressao: Mapped[str | None] = mapped_column(Text)
    fuso: Mapped[str] = mapped_column(
        Text, default="America/Sao_Paulo", server_default="America/Sao_Paulo"
    )
    proxima_execucao: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultima_execucao: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    silencioso: Mapped[bool] = mapped_column(default=False, server_default="false")
    ativa: Mapped[bool] = mapped_column(default=True, server_default="true")
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # 0024 (Onda 3): o resultado segue para outro bot (``workers/rotinas.py``, repasse).
    seguinte_agente_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("agentes.id", ondelete="SET NULL")
    )
    seguinte_pedido: Mapped[str | None] = mapped_column(Text)
    seguinte_conversa_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("conversas.id", ondelete="SET NULL")
    )


class Pendencia(Base):
    """Trabalho aberto do agente (``app/pendencias``)."""

    __tablename__ = "pendencias"
    __table_args__ = (Index("ix_pendencias_agente_id_status", "agente_id", "status"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    titulo: Mapped[str] = mapped_column(Text)
    notas: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(Text, default="aberta", server_default="aberta")
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Habilidade(Base):
    """Receitas SKILL.md do usuário (``app/habilidades``)."""

    __tablename__ = "habilidades"
    __table_args__ = (UniqueConstraint("usuario_id", "nome"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    nome: Mapped[str] = mapped_column(Text)
    descricao: Mapped[str] = mapped_column(Text)
    conteudo: Mapped[str] = mapped_column(Text)
    origem: Mapped[str] = mapped_column(Text, default="usuario", server_default="usuario")
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Conector(Base):
    """Servidores MCP do usuário (``app/conectores``). Cabeçalhos cifrados com a chave mestra."""

    __tablename__ = "conectores"
    __table_args__ = (UniqueConstraint("usuario_id", "nome"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    nome: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    cabecalhos_cifrados: Mapped[bytes | None] = mapped_column(LargeBinary)
    ativo: Mapped[bool] = mapped_column(default=True, server_default="true")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ConectorOAuth(Base):
    """Login OAuth de um conector do catálogo de apps (Onda 3, migração 0027;
    ``app/conectores/oauth.py``). Tudo cifrado; apagar o conector apaga o login."""

    __tablename__ = "conectores_oauth"
    conector_id: Mapped[UUID] = mapped_column(
        ForeignKey("conectores.id", ondelete="CASCADE"), primary_key=True
    )
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    app: Mapped[str] = mapped_column(Text)
    dados_cifrados: Mapped[bytes] = mapped_column(LargeBinary)
    expira_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PoliticaFerramentaMCP(Base):
    __tablename__ = "politicas_ferramenta_mcp"
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"), primary_key=True)
    conector_id: Mapped[UUID] = mapped_column(
        ForeignKey("conectores.id", ondelete="CASCADE"), primary_key=True
    )
    ferramenta: Mapped[str] = mapped_column(Text, primary_key=True)
    politica: Mapped[PoliticaFerramentaMcp] = mapped_column(
        enum_bd(PoliticaFerramentaMcp, "politica_ferramenta_mcp"), server_default="revisor"
    )
    sugestao: Mapped[str | None] = mapped_column(Text)
    assinatura: Mapped[str] = mapped_column(String(64))
    confirmada_pelo_usuario: Mapped[bool] = mapped_column(server_default="false")
    visto_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CanalVinculado(Base):
    """Chat de um aplicativo de mensagens ligado à conta (``app/canais``)."""

    __tablename__ = "canais_vinculados"
    __table_args__ = (UniqueConstraint("canal", "chat_id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    canal: Mapped[str] = mapped_column(Text)
    chat_id: Mapped[str] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------- 0005: peças inspiradas no OpenBot, escritas pela Sora ----------
# (docs/referencias/openbot.md)


class FilaMensagem(Base):
    """Fila FIFO de cada agente (``app/filas``). Sobrevive a quedas do worker."""

    __tablename__ = "fila_mensagens"
    __table_args__ = (
        UniqueConstraint("agente_id", "seq"),
        UniqueConstraint("agente_id", "chave"),
        Index("ix_fila_mensagens_agente_id_status", "agente_id", "status"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    seq: Mapped[int]
    pista: Mapped[str] = mapped_column(Text, default="principal", server_default="principal")
    origem: Mapped[str] = mapped_column(Text)
    texto: Mapped[str] = mapped_column(Text)
    anexos: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    de_agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    responde_a: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    salto: Mapped[int] = mapped_column(default=0, server_default="0")
    chave: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="na_fila", server_default="na_fila")
    em_edicao_por: Mapped[str | None] = mapped_column(Text)
    motivo: Mapped[str | None] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    iniciado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terminado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Reacao(Base):
    """Reações em mensagens de conversa ou de canal (``app/correio/reacoes.py``)."""

    __tablename__ = "reacoes"
    __table_args__ = (
        UniqueConstraint(
            "mensagem_id", "autor", "agente_id", "emoji", postgresql_nulls_not_distinct=True
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    mensagem_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    autor: Mapped[str] = mapped_column(Text)
    agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    emoji: Mapped[str] = mapped_column(Text)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TransferenciaArquivo(Base):
    """Arquivo passado de um agente para outro, com cópia e hash (``app/correio``)."""

    __tablename__ = "transferencias_arquivo"
    __table_args__ = (Index("ix_transferencias_arquivo_para_agente_id", "para_agente_id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    anexo_id: Mapped[UUID] = mapped_column(ForeignKey("anexos.id"))
    de_agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    para_agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    nome: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    tamanho: Mapped[int] = mapped_column(BigInteger)
    imagem: Mapped[bool] = mapped_column(default=False, server_default="false")
    status: Mapped[str] = mapped_column(Text, default="pendente", server_default="pendente")
    sha256: Mapped[str | None] = mapped_column(Text)
    novo_anexo_id: Mapped[UUID | None] = mapped_column(ForeignKey("anexos.id"))
    erro: Mapped[str | None] = mapped_column(Text)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CanalEquipe(Base):
    """Chat compartilhado entre o usuário e vários agentes (``app/canais_equipe``)."""

    __tablename__ = "canais_equipe"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    nome: Mapped[str] = mapped_column(Text)
    proposito: Mapped[str] = mapped_column(Text, default="", server_default="")
    instrucoes: Mapped[str] = mapped_column(Text, default="", server_default="")
    lider_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    resumo: Mapped[str | None] = mapped_column(Text)
    resumo_ate_seq: Mapped[int | None]
    pedidos_sem_lider: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    arquivado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MembroCanal(Base):
    __tablename__ = "membros_canal"
    canal_id: Mapped[UUID] = mapped_column(ForeignKey("canais_equipe.id"), primary_key=True)
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"), primary_key=True)
    ordem: Mapped[int] = mapped_column(default=0, server_default="0")
    entrou_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MensagemCanalTabela(Base):
    __tablename__ = "mensagens_canal"
    __table_args__ = (UniqueConstraint("canal_id", "seq"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    canal_id: Mapped[UUID] = mapped_column(ForeignKey("canais_equipe.id"))
    seq: Mapped[int]
    autor: Mapped[str] = mapped_column(Text)
    agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    tipo: Mapped[str] = mapped_column(Text, default="mensagem", server_default="mensagem")
    texto: Mapped[str] = mapped_column(Text)
    responde_a: Mapped[UUID | None] = mapped_column(ForeignKey("mensagens_canal.id"))
    tarefa_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tarefas_canal.id", use_alter=True, name="mensagens_canal_tarefa_id_fkey")
    )
    anexos: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TarefaCanalTabela(Base):
    __tablename__ = "tarefas_canal"
    __table_args__ = (Index("ix_tarefas_canal_canal_id_status", "canal_id", "status"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    canal_id: Mapped[UUID] = mapped_column(ForeignKey("canais_equipe.id"))
    pedido_id: Mapped[UUID] = mapped_column(ForeignKey("mensagens_canal.id"))
    dono_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    instrucao: Mapped[str] = mapped_column(Text)
    raiz_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    pai_id: Mapped[UUID | None] = mapped_column(ForeignKey("tarefas_canal.id"))
    delegada_por: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    status: Mapped[str] = mapped_column(Text, default="na_fila", server_default="na_fila")
    motivo: Mapped[str | None] = mapped_column(Text)
    revisao: Mapped[int] = mapped_column(default=1, server_default="1")
    turno_seq: Mapped[int] = mapped_column(default=0, server_default="0")
    fim_no_turno_do_pai: Mapped[int] = mapped_column(default=0, server_default="0")
    seguimentos: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    resultado: Mapped[str | None] = mapped_column(Text)
    erro: Mapped[str | None] = mapped_column(Text)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RascunhoBot(Base):
    __tablename__ = "rascunhos_bot"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    conversa_id: Mapped[UUID | None] = mapped_column(ForeignKey("conversas.id"))
    dados: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, default="rascunho", server_default="rascunho")
    agente_id: Mapped[UUID | None] = mapped_column(ForeignKey("agentes.id"))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolvido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PropostaGrupo(Base):
    __tablename__ = "propostas_grupo"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    conversa_id: Mapped[UUID | None] = mapped_column(ForeignKey("conversas.id"))
    nome: Mapped[str] = mapped_column(Text)
    pedido: Mapped[str] = mapped_column(Text)
    bots_reaproveitados: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), default=list, server_default=text("'{}'")
    )
    bots_novos: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    status: Mapped[str] = mapped_column(Text, default="proposta", server_default="proposta")
    grupo_id: Mapped[UUID | None] = mapped_column(ForeignKey("canais_equipe.id"))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolvido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PerfilNavegador(Base):
    """Perfil nomeado do navegador persistente (``app/navegador/perfis.py``)."""

    __tablename__ = "perfis_navegador"
    __table_args__ = (UniqueConstraint("usuario_id", "nome"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    nome: Mapped[str] = mapped_column(Text)
    cor: Mapped[str] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EstadoNavegador(Base):
    """Cookies e ``localStorage`` de uma partição, cifrados com a chave mestra."""

    __tablename__ = "estados_navegador"
    particao: Mapped[str] = mapped_column(Text, primary_key=True)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    estado_cifrado: Mapped[bytes] = mapped_column(LargeBinary)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AbaNavegador(Base):
    """Abas abertas, para voltarem depois de reiniciar (``app/navegador/abas.py``)."""

    __tablename__ = "abas_navegador"
    __table_args__ = (Index("ix_abas_navegador_agente_id", "agente_id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id"))
    particao: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text, default="about:blank", server_default="about:blank")
    titulo: Mapped[str] = mapped_column(Text, default="", server_default="")
    aberta_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    usada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------- 0007r: histórico das execuções de rotina (Relógio, etapa 4) ----------


class RotinaExecucao(Base):
    """Uma execução de rotina (agendada ou "executar agora"). Mostra as últimas no app."""

    __tablename__ = "rotina_execucoes"
    __table_args__ = (
        Index("ix_rotina_execucoes_rotina_id_iniciada_em", "rotina_id", "iniciada_em"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    rotina_id: Mapped[UUID] = mapped_column(ForeignKey("rotinas.id", ondelete="CASCADE"))
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    iniciada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    concluida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, default="executando", server_default="executando")
    origem: Mapped[str] = mapped_column(Text, default="agenda", server_default="agenda")
    """``agenda``, ``manual`` (Rodar agora) ou ``webhook`` (migração 0020)."""
    resumo: Mapped[str | None] = mapped_column(Text)
    erro: Mapped[str | None] = mapped_column(Text)
    mensagem_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("mensagens.id", ondelete="SET NULL")
    )
    # 0024: repasse do resultado para o bot seguinte (``aguardando``, ``enviada``, ``silenciosa``
    # ou ``falhou``; vazio = a rotina não repassa ou não houve resultado).
    repasse_status: Mapped[str | None] = mapped_column(Text)
    repasse_erro: Mapped[str | None] = mapped_column(Text)
    repasse_mensagem_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("mensagens.id", ondelete="SET NULL")
    )


class GanchoRotina(Base):
    """Webhook de uma rotina (migração 0020): outro serviço chama ``/v1/ganchos/{rota}`` com a
    assinatura do segredo e a rotina roda com os dados recebidos (``app/rotinas/ganchos.py``)."""

    __tablename__ = "ganchos_rotina"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    rotina_id: Mapped[UUID] = mapped_column(
        ForeignKey("rotinas.id", ondelete="CASCADE"), unique=True
    )
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    rota: Mapped[str] = mapped_column(Text, unique=True)
    segredo_cifrado: Mapped[bytes] = mapped_column(LargeBinary)
    tipos_evento: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, server_default=text("'{}'")
    )
    ativo: Mapped[bool] = mapped_column(default=True, server_default="true")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ultimo_recebido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InscricaoPush(Base):
    """Aparelho que recebe notificação do "Precisa de você" (Web Push, migração 0023)."""

    __tablename__ = "inscricoes_push"
    __table_args__ = (Index("ix_inscricoes_push_usuario", "usuario_id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh: Mapped[str] = mapped_column(Text)
    auth: Mapped[str] = mapped_column(Text)
    aparelho: Mapped[str | None] = mapped_column(Text)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ultimo_envio_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FeedAgenda(Base):
    """Endereço secreto do feed ``.ics`` das rotinas (migração 0021). Só o hash fica aqui."""

    __tablename__ = "feeds_agenda"
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"), primary_key=True)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EntregaGancho(Base):
    """Cada chamada recebida (sem o corpo): serve para recusar repetidas e para o histórico."""

    __tablename__ = "entregas_gancho"
    __table_args__ = (
        UniqueConstraint("gancho_id", "mensagem_id"),
        Index("ix_entregas_gancho_recebida", "gancho_id", "recebida_em"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    gancho_id: Mapped[UUID] = mapped_column(ForeignKey("ganchos_rotina.id", ondelete="CASCADE"))
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    mensagem_id: Mapped[str] = mapped_column(Text)
    tipo_evento: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    """``aceita`` (a rotina rodou) ou ``ignorada`` (tipo de evento fora do filtro)."""
    tamanho: Mapped[int] = mapped_column(default=0, server_default="0")
    execucao_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    recebida_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# ---------- 0015: seletor de modelo e permissão por conversa (Âncora-9) ----------


class PreferenciaConversa(Base):
    """Modelo, raciocínio e permissão escolhidos no campo de mensagem de uma conversa (Sora ou bot
    1:1) ou de um grupo. ``alvo_id`` é o id da conversa ou do grupo (``canais_equipe``), por isso
    sem chave estrangeira; ``tipo`` diz qual. Sem linha, vale o padrão do bot ou o automático."""

    __tablename__ = "preferencias_conversa"
    alvo_id: Mapped[UUID] = mapped_column(primary_key=True)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"))
    tipo: Mapped[str] = mapped_column(Text)
    provedor_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("provedores.id", ondelete="SET NULL")
    )
    modelo: Mapped[str | None] = mapped_column(Text)
    raciocinio: Mapped[str] = mapped_column(Text, default="auto", server_default="auto")
    permissao: Mapped[str] = mapped_column(Text, default="perguntar", server_default="perguntar")
    atualizada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class BotCompartilhado(Base):
    """Link público de um bot (Onda 3, migração 0026; ``app/api/compartilhar.py``).

    ``retrato`` é o que foi compartilhado no momento do link (nunca arquivos, memória, conversas
    nem chaves). Um link ativo por bot (índice parcial em ``revogado_em IS NULL``)."""

    __tablename__ = "bots_compartilhados"
    __table_args__ = (
        Index(
            "ix_bots_compartilhados_agente_ativo",
            "agente_id",
            unique=True,
            postgresql_where=text("revogado_em IS NULL"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    usuario_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"))
    agente_id: Mapped[UUID] = mapped_column(ForeignKey("agentes.id", ondelete="CASCADE"))
    codigo: Mapped[str] = mapped_column(Text, unique=True)
    retrato: Mapped[dict[str, Any]] = mapped_column(JSONB)
    imagem: Mapped[bytes | None] = mapped_column(LargeBinary)
    usos: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revogado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Canais da empresa (Ponte, migração 0012): só registra as tabelas no mesmo metadata.
from app.canais_empresa import tabelas as _tabelas_canais_empresa  # noqa: E402, F401
