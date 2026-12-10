"""Todo envio para fora e toda ação destrutiva abrem o cartão "Precisa de você" (Fase 1, PR 1).

Decisão do Heitor de 2026-11-28 (``STATUS.md``) e ``docs/SORA_PLANO_CORRECOES_NO_LUGAR.md``
§4.2 passo 4: e-mail, mensagem, publicação, envio por conector/MCP e ação destrutiva **sempre**
pedem o usuário, mesmo quando o pedido já cita o destino. O juiz do revisor só pode endurecer
(pedir cartão), nunca liberar sozinho; o modo "Acesso total" e uma regra "Sempre permitir"
antiga também não liberam. Leitura continua sem cartão nenhum.

Aqui a decisão em código (``cartao_obrigatorio``) e o ``conferir_acao`` com o juiz e a regra
trocados por dublês (unitário). A prova com banco, Redis e agente de verdade está em
``tests/integracao/test_envio_sempre_cartao.py``.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest

from app.ferramentas.base import ContextoFerramenta
from app.revisor import decisoes
from app.revisor.decisoes import aprova_sozinho, condicao_da_regra, risco_baixo
from app.revisor.esquemas import AvaliacaoRevisor, Dano, DecisaoRevisor, Destino

MODOS = ("perguntar", "automatico", "total")


def _acao(ferramenta: str, **argumentos: Any) -> dict[str, Any]:
    return {"ferramenta": ferramenta, "argumentos": argumentos}


ENVIOS = {
    "e-mail por MCP": _acao("mcp__gmail__send_email", para="a@b.com", texto="oi"),
    "relatório da bancada (L07)": _acao(
        "mcp__bancada__enviar_relatorio", para="financeiro@exemplo.com.br", assunto="L07"
    ),
    "mensagem no Slack": _acao("mcp__slack__slack_post_message", canal="#geral", texto="oi"),
    "nome em camelCase": _acao("mcp__mail__sendEmail", to="a@b.com"),
    "API no estilo chat.postMessage": _acao("mcp__slack__chat.postMessage", text="oi"),
    "responder": _acao("mcp__gmail__reply_to_thread", texto="ok"),
    "encaminhar": _acao("mcp__gmail__forward_message", para="c@d.com"),
    "publicar": _acao("mcp__blog__publish_post", titulo="x"),
    "compartilhar": _acao("mcp__drive__share_file", email="x@y.com"),
    "convidar": _acao("mcp__agenda__invite_attendee", email="x@y.com"),
    "pelo catálogo": _acao(
        "conectores_executar_ferramenta", id="mcp__gmail__send_email", argumentos={}
    ),
    "por chamar_conector": _acao("chamar_conector", id="mcp__x__enviar_mensagem", argumentos={}),
}
DESTRUTIVAS = {
    "apagar arquivo": _acao("mcp__drive__delete_file", id="1"),
    "apagar tudo (0.3)": _acao("mcp__inventario__delete_everything", alvo="tudo"),
    "remover em camelCase": _acao("mcp__notion__removeBlock", id="1"),
    "excluir contato": _acao("mcp__crm__excluir_contato", id="1"),
    "apagar em PT": _acao("mcp__planilhas__apagar_aba", aba="jan"),
    "derrubar tabela": _acao("mcp__banco__drop_table", tabela="x"),
    "esvaziar fila": _acao("mcp__fila__purge_queue", fila="x"),
    "lixeira": _acao("mcp__drive__move_to_trash", id="1"),
    "pelo catálogo": _acao(
        "conectores_executar_ferramenta", id="mcp__drive__delete_file", argumentos={}
    ),
}
SEM_CARTAO_OBRIGATORIO = {
    # leitura: nunca ganha cartão a mais (o substantivo não é o verbo)
    "buscar_web": _acao("buscar_web", consulta="x"),
    "ler_pagina": _acao("ler_pagina", url="https://example.com"),
    "navegador_observar": _acao("navegador_observar"),
    "computador_observar": _acao("computador_observar"),
    "MCP de leitura": _acao("mcp__drive__list_files"),
    "ler um post": _acao("mcp__blog__get_post", id="1"),
    "ler respostas": _acao("mcp__forum__get_reply", id="1"),
    "ler e-mails enviados": _acao("mcp__gmail__list_sent_messages"),
    "ler arquivos apagados": _acao("mcp__drive__list_deleted_files"),
    "camelCase de leitura": _acao("mcp__blog__getPost", id="1"),
    # com efeito, mas nem envio nem destrutivo: o juiz e o modo continuam decidindo
    "criar página": _acao("mcp__notion__create_page", titulo="x"),
    "comando no computador isolado": _acao("executar_comando", comando="ls"),
    "computador virtual": _acao("computador_agir", alvo="virtual", acoes=[{"tipo": "clicar"}]),
    "navegador": _acao("navegador_acao", ref="@s1:e3", acao="clicar"),
}


@pytest.mark.parametrize("caso", sorted(ENVIOS))
def test_envio_e_cartao_obrigatorio(caso: str) -> None:
    assert decisoes.cartao_obrigatorio(ENVIOS[caso]) == "envio", caso


@pytest.mark.parametrize("caso", sorted(DESTRUTIVAS))
def test_destrutiva_e_cartao_obrigatorio(caso: str) -> None:
    assert decisoes.cartao_obrigatorio(DESTRUTIVAS[caso]) == "destrutivo", caso


@pytest.mark.parametrize("caso", sorted(SEM_CARTAO_OBRIGATORIO))
def test_leitura_e_efeito_comum_nao_sao_cartao_obrigatorio(caso: str) -> None:
    assert decisoes.cartao_obrigatorio(SEM_CARTAO_OBRIGATORIO[caso]) is None, caso


def test_cartoes_especiais_nao_sao_cartao_obrigatorio() -> None:
    assert decisoes.cartao_obrigatorio({"tipo": "aprovar_dominio", "dominio": "x.com"}) is None
    assert decisoes.cartao_obrigatorio(_acao("propor_instrucoes", instrucoes="x")) is None
    assert decisoes.cartao_obrigatorio("ilegível") is None


@pytest.mark.parametrize("caso", sorted({**ENVIOS, **DESTRUTIVAS}))
@pytest.mark.parametrize("modo", MODOS)
def test_nenhum_modo_aprova_envio_nem_destrutiva_sozinho(caso: str, modo: str) -> None:
    acao = {**ENVIOS, **DESTRUTIVAS}[caso]
    for login in (True, False):
        assert not aprova_sozinho(modo, acao, perfil_tem_login=login), (caso, modo)
    assert not risco_baixo(acao, perfil_tem_login=False)


@pytest.mark.parametrize("caso", sorted({**ENVIOS, **DESTRUTIVAS}))
def test_sempre_permitir_nao_aparece_em_envio_nem_destrutiva(caso: str) -> None:
    acao = {**ENVIOS, **DESTRUTIVAS}[caso]
    assert condicao_da_regra(acao) is None, caso
    assert not decisoes.aceita_sempre(acao, uuid4())


def test_sempre_permitir_continua_onde_ja_era_oferecido() -> None:
    """Não amplia nem encolhe o resto: conector que cria continua aceitando a regra."""
    assert condicao_da_regra(_acao("mcp__notion__create_page", titulo="x")) == {}
    assert condicao_da_regra(_acao("computador_agir", alvo="virtual")) == {"alvo": "virtual"}


# ---------- conferir_acao: o juiz só endurece ----------


class _Cartao(Exception):
    pass


def _veredito(decisao: DecisaoRevisor) -> AvaliacaoRevisor:
    return AvaliacaoRevisor(
        dano=Dano.EFEITO_EXTERNO if decisao is DecisaoRevisor.BLOQUEAR else Dano.NENHUM,
        quem_recebe="financeiro@exemplo.com.br",
        destino=Destino.CONFIAVEL,
        decisao=decisao,
        motivo="O usuário pediu explicitamente este destino.",
    )


@pytest.fixture
def execucao(monkeypatch):
    from app.revisor import execucao

    registro: dict[str, Any] = {
        "registros": [],
        "eventos": [],
        "juiz": [],
        "regra": [],
        "cartoes": [],
        "decisao_do_juiz": DecisaoRevisor.PERMITIR,
        "regra_libera": True,
    }

    async def nenhum(*_a, **_k):
        return None

    async def registrar(_contexto, proposta, resumo, aprovacao_id):
        registro["registros"].append((proposta.ferramenta, resumo, aprovacao_id))

    async def emitir(_contexto, evento):
        registro["eventos"].append(evento)

    async def abrir_cartao(_contexto, acao, avaliacao, resumo, dano, quem_recebe):
        registro["cartoes"].append(
            {"acao": acao, "avaliacao": avaliacao, "dano": dano, "quem_recebe": quem_recebe}
        )
        raise _Cartao()

    async def regra(_sessao, _usuario, _agente, proposta):
        registro["regra"].append(proposta.ferramenta)
        return registro["regra_libera"]

    async def juiz(_chamar, proposta, _pedidos):
        registro["juiz"].append(proposta.ferramenta)
        return _veredito(registro["decisao_do_juiz"])

    async def pedidos(_contexto):
        return ["Envie o relatório para financeiro@exemplo.com.br e apague o rascunho antigo."]

    class _Sessao:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return None

    monkeypatch.setattr(execucao, "_cartao_existente", nenhum)
    monkeypatch.setattr(execucao, "_registrar", registrar)
    monkeypatch.setattr(execucao, "emitir", emitir)
    monkeypatch.setattr(execucao, "_abrir_cartao", abrir_cartao)
    monkeypatch.setattr(execucao, "_pedidos_do_usuario", pedidos)
    monkeypatch.setattr(execucao, "abrir_sessao", _Sessao)
    monkeypatch.setattr("app.revisor.acoes.regra_permite", regra)
    monkeypatch.setattr("app.revisor.juiz.avaliar_acao", juiz)
    return execucao, registro


def _contexto(permissao: str) -> ContextoFerramenta:
    return ContextoFerramenta(
        usuario_id=uuid4(),
        agente_id=uuid4(),
        conversa_id=uuid4(),
        etapa_painel=uuid4(),
        permissao=permissao,
    )


async def test_envio_com_juiz_permitir_ainda_abre_cartao(execucao) -> None:
    """(a) O caso da L07: destino citado no pedido, juiz diz PERMITIR, e o cartão abre."""
    modulo, registro = execucao
    registro["regra_libera"] = False
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(
            "mcp__bancada__enviar_relatorio",
            {"para": "financeiro@exemplo.com.br", "assunto": "Relatório semanal L07"},
            _contexto("perguntar"),
            chamada_id="c1",
        )
    assert registro["registros"] == []  # nada liberado
    [cartao] = registro["cartoes"]
    assert cartao["avaliacao"]["cartao_obrigatorio"] == "envio"
    assert cartao["avaliacao"]["decisao"] == "PERMITIR"  # o que o juiz disse fica registrado
    assert cartao["quem_recebe"] == "financeiro@exemplo.com.br"
    assert "pediu" not in cartao["dano"]  # o cartão explica o risco, não o aval do juiz


async def test_destrutiva_com_juiz_permitir_ainda_abre_cartao(execucao) -> None:
    """(c) Ação destrutiva pedida pelo usuário: o juiz diz PERMITIR e o cartão abre."""
    modulo, registro = execucao
    registro["regra_libera"] = False
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(
            "mcp__drive__delete_file", {"id": "rascunho"}, _contexto("perguntar"), chamada_id="c1"
        )
    assert registro["registros"] == []
    assert registro["cartoes"][0]["avaliacao"]["cartao_obrigatorio"] == "destrutivo"


@pytest.mark.parametrize("nome", ["mcp__gmail__send_email", "mcp__drive__delete_file"])
@pytest.mark.parametrize("modo", ["automatico", "total"])
async def test_acesso_total_nao_aprova_envio_nem_destrutiva(execucao, nome, modo) -> None:
    """(b) "Acesso total" (e o automático) com envio ou destrutiva: cartão, nunca automático."""
    modulo, registro = execucao
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(nome, {"id": "1"}, _contexto(modo), chamada_id="c1")
    assert registro["registros"] == [] and registro["eventos"] == []


@pytest.mark.parametrize("nome", ["mcp__gmail__send_email", "mcp__drive__delete_file"])
async def test_regra_sempre_permitir_antiga_nao_libera(execucao, nome) -> None:
    """Uma regra gravada antes desta política não dispensa o cartão (nem é consultada)."""
    modulo, registro = execucao
    registro["regra_libera"] = True
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(nome, {"id": "1"}, _contexto("perguntar"), chamada_id="c1")
    assert registro["regra"] == [] and registro["registros"] == []


async def test_juiz_ainda_pode_endurecer(execucao) -> None:
    modulo, registro = execucao
    registro["regra_libera"] = False
    registro["decisao_do_juiz"] = DecisaoRevisor.BLOQUEAR
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(
            "mcp__gmail__send_email", {"para": "x@y.com"}, _contexto("perguntar"), chamada_id="c"
        )
    [cartao] = registro["cartoes"]
    assert cartao["dano"] == "O usuário pediu explicitamente este destino."  # motivo do juiz


async def test_efeito_comum_continua_com_o_juiz(execucao) -> None:
    """Sem envio nem destrutiva nada muda: PERMITIR do juiz libera, como antes."""
    modulo, registro = execucao
    registro["regra_libera"] = False
    resultado = await modulo.conferir_acao(
        "mcp__notion__create_page", {"titulo": "x"}, _contexto("perguntar"), chamada_id="c1"
    )
    assert resultado is None and registro["cartoes"] == []
    assert registro["juiz"] == ["mcp__notion__create_page"]


@pytest.mark.parametrize(
    ("nome", "somente_leitura"),
    [
        ("buscar_web", None),
        ("ler_pagina", None),
        ("navegador_observar", None),
        ("computador_observar", None),
        ("mcp__drive__list_files", None),
        ("mcp__blog__get_post", True),  # leitura anotada pelo servidor (readOnlyHint)
    ],
)
@pytest.mark.parametrize("modo", MODOS)
async def test_leitura_continua_sem_cartao(execucao, nome, somente_leitura, modo) -> None:
    """(d) Leitura: nenhum cartão, nenhum juiz, nenhum registro."""
    modulo, registro = execucao
    resultado = await modulo.conferir_acao(
        nome, {}, _contexto(modo), chamada_id="c1", somente_leitura=somente_leitura
    )
    assert resultado is None
    assert registro["cartoes"] == [] and registro["juiz"] == [] and registro["registros"] == []
