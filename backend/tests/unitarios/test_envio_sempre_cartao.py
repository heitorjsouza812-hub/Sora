"""Ação com consequência abre o cartão "Precisa de você"; o resto a Sora faz direto (Fase 1, PR 1).

Decisão do Heitor de 2026-12-11, refinada no ``STATUS.md`` (820bbbe; substitui a de 2026-11-28):
leitura e ação interna nunca pedem cartão; criar e editar no espaço do próprio usuário por
conector/MCP sai direto no Automático e no Acesso total e abre cartão com "Sempre permitir" no
Perguntar. O cartão abre **sempre**, em todos os modos, antes de (a) envio para outra
pessoa, (b) pagamento ou compra e (c) apagar ou destruir, em todos os modos e sem "Sempre
permitir": nem o juiz do revisor (que só endurece), nem o "Acesso total", nem uma regra antiga,
nem o ``readOnlyHint`` do MCP liberam. Ferramentas internas da Sora seguem a política delas.

Aqui a decisão em código (``cartao_obrigatorio``) e o ``conferir_acao`` com o juiz e a regra
trocados por dublês (unitário). A prova com banco, fila e agente de verdade está em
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
    "e-mail por MCP": _acao("mcp__email__send_email", para="a@b.com", texto="oi"),
    "relatório da bancada (L07)": _acao(
        "mcp__bancada__enviar_relatorio", para="financeiro@exemplo.com.br", assunto="L07"
    ),
    "mensagem no chat": _acao("mcp__chat__chat_post_message", canal="#geral", texto="oi"),
    "nome em camelCase": _acao("mcp__mail__sendEmail", to="a@b.com"),
    "API no estilo chat.postMessage": _acao("mcp__chat__chat.postMessage", text="oi"),
    "nome com __ (sem prefixo)": _acao("send__email", to="a@b.com"),
    "nome com __ (MCP)": _acao("mcp__x__send__email", to="a@b.com"),
    "responder": _acao("mcp__email__reply_to_thread", texto="ok"),
    "encaminhar": _acao("mcp__email__forward_message", para="c@d.com"),
    "publicar": _acao("mcp__blog__publish_post", titulo="x"),
    "comentar": _acao("mcp__repo__comment_on_issue", texto="x"),
    "criar status (rede social)": _acao("create_status", texto="x"),
    "compartilhar": _acao("mcp__arquivos__share_file", email="x@y.com"),
    "convidar": _acao("mcp__agenda__invite_attendee", email="x@y.com"),
    "pelo catálogo": _acao(
        "conectores_executar_ferramenta", id="mcp__email__send_email", argumentos={}
    ),
    "por chamar_conector": _acao("chamar_conector", id="mcp__x__enviar_mensagem", argumentos={}),
}
DESTRUTIVAS = {
    "apagar arquivo": _acao("mcp__arquivos__delete_file", id="1"),
    "nome com __": _acao("delete__file", id="1"),
    "apagar tudo (0.3)": _acao("mcp__inventario__delete_everything", alvo="tudo"),
    "remover em camelCase": _acao("mcp__docs__removeBlock", id="1"),
    "excluir contato": _acao("mcp__crm__excluir_contato", id="1"),
    "apagar em PT": _acao("mcp__planilhas__apagar_aba", aba="jan"),
    "derrubar tabela": _acao("mcp__banco__drop_table", tabela="x"),
    "esvaziar fila": _acao("mcp__fila__purge_queue", fila="x"),
    "lixeira": _acao("mcp__arquivos__move_to_trash", id="1"),
    "ler e apagar": _acao("mcp__fila__list_and_delete", id="1"),
    "pelo catálogo": _acao(
        "conectores_executar_ferramenta", id="mcp__arquivos__delete_file", argumentos={}
    ),
}
PAGAMENTOS = {
    "transferir dinheiro": _acao("mcp__banco__transfer_funds", valor=1),
    "criar pagamento": _acao("mcp__pagamentos__create_payment", valor=10),
    "comprar": _acao("mcp__loja__buy_item", sku="1"),
    "pedido": _acao("mcp__loja__create_order", sku="1"),
    "assinar": _acao("mcp__saas__subscribe", plano="pro"),
    "em PT": _acao("mcp__banco__pagar_boleto", codigo="1"),
}
ESCRITAS_SEM_CONSEQUENCIA = {
    # criar e editar no espaço do próprio usuário: faz direto (decisão de 2026-12-11)
    "criar issue": _acao("create_issue", titulo="x"),
    "arquivar canal": _acao("archive_channel", canal="x"),
    "criar página por MCP": _acao("mcp__docs__create_page", titulo="x"),
    "atualizar por MCP": _acao("mcp__docs__update_page", id="1"),
    "rascunho de e-mail": _acao("mcp__email__create_draft", para="a@b.com"),
    "subir arquivo": _acao("mcp__arquivos__upload_file", nome="x"),
    "evento no calendário dele": _acao("mcp__agenda__create_event", titulo="x"),
    "pelo catálogo": _acao(
        "conectores_executar_ferramenta", id="mcp__docs__create_page", argumentos={}
    ),
}
SEM_CARTAO_OBRIGATORIO = {
    # leitura: nunca ganha cartão a mais (o substantivo não é o verbo)
    "buscar_web": _acao("buscar_web", consulta="x"),
    "ler_pagina": _acao("ler_pagina", url="https://example.com"),
    "navegador_observar": _acao("navegador_observar"),
    "computador_observar": _acao("computador_observar"),
    "MCP de leitura": _acao("mcp__arquivos__list_files"),
    "MCP de leitura com o serviço no nome": _acao("mcp__chat__chat_list_channels"),
    "ler um post": _acao("mcp__blog__get_post", id="1"),
    "ler respostas": _acao("mcp__forum__get_reply", id="1"),
    "ler e-mails enviados": _acao("mcp__email__list_sent_messages"),
    "ler arquivos apagados": _acao("mcp__arquivos__list_deleted_files"),
    "camelCase de leitura": _acao("mcp__blog__getPost", id="1"),
    "descrever": _acao("mcp__nuvem__describe_instances"),
    "leitura pelo catálogo": _acao(
        "conectores_executar_ferramenta", id="mcp__docs__search_pages", argumentos={}
    ),
    # internas da Sora: dado da própria Sora, não envio para fora (política de cada uma)
    "pendência própria": _acao("remover_pendencia", id="1"),
    "pendência pelo catálogo": _acao(
        "conectores_executar_ferramenta", id="remover_pendencia", argumentos={}
    ),
    "mensagem para outro bot": _acao("enviar_para_agente", texto="oi"),
    "canal de equipe (transferir)": _acao("canal_transferir", para="x"),
    "canal de equipe (delegar)": _acao("canal_delegar", para="x"),
    "esquecer memória (cartão fixo)": _acao("esquecer_memoria", id="1"),
    # com efeito, internas e fora deste PR (gateway, PR 3): o juiz e o modo continuam decidindo
    "comando no computador isolado": _acao("executar_comando", comando="ls"),
    "computador virtual": _acao("computador_agir", alvo="virtual", acoes=[{"tipo": "clicar"}]),
    "navegador": _acao("navegador_acao", ref="@s1:e3", acao="clicar"),
}
SEMPRE_CARTAO = {**ENVIOS, **PAGAMENTOS, **DESTRUTIVAS}


@pytest.mark.parametrize("caso", sorted(ENVIOS))
def test_envio_e_cartao_obrigatorio(caso: str) -> None:
    assert decisoes.cartao_obrigatorio(ENVIOS[caso]) == "envio", caso


@pytest.mark.parametrize("caso", sorted(DESTRUTIVAS))
def test_destrutiva_e_cartao_obrigatorio(caso: str) -> None:
    assert decisoes.cartao_obrigatorio(DESTRUTIVAS[caso]) == "destrutivo", caso


@pytest.mark.parametrize("caso", sorted(PAGAMENTOS))
def test_pagamento_e_cartao_obrigatorio(caso: str) -> None:
    assert decisoes.cartao_obrigatorio(PAGAMENTOS[caso]) == "pagamento", caso


@pytest.mark.parametrize("caso", sorted(ESCRITAS_SEM_CONSEQUENCIA))
def test_escrita_sem_consequencia_nao_e_cartao_obrigatorio(caso: str) -> None:
    acao = ESCRITAS_SEM_CONSEQUENCIA[caso]
    assert decisoes.cartao_obrigatorio(acao) is None, caso
    assert decisoes.ferramenta_externa(acao), caso


@pytest.mark.parametrize("caso", sorted(SEM_CARTAO_OBRIGATORIO))
def test_leitura_e_interna_nao_sao_cartao_obrigatorio(caso: str) -> None:
    assert decisoes.cartao_obrigatorio(SEM_CARTAO_OBRIGATORIO[caso]) is None, caso


@pytest.mark.parametrize(
    "nome",
    ["mcp__email__send_email", "send__email", "delete__file", "mcp__pagamentos__create_payment"],
)
def test_anotacao_de_leitura_nao_libera_consequencia(nome: str) -> None:
    """``readOnlyHint`` do servidor nunca vale para nome que diz enviar, pagar ou apagar."""
    assert decisoes.cartao_obrigatorio(_acao(nome), somente_leitura=True) is not None


def test_toda_ferramenta_registrada_da_sora_e_interna() -> None:
    """Nenhuma ferramenta da própria Sora vira cartão obrigatório por engano (cartão a mais)."""
    from app.computador.ferramentas import ESQUEMAS as COMPUTADOR
    from app.ferramentas import registro
    from app.navegador.arvore.ferramentas import ESQUEMAS as ARVORE

    nomes = {
        *registro.ESQUEMAS,
        *registro.esquemas_das_proximas_fases(),
        *COMPUTADOR,
        *ARVORE,
        "consultar_cliente",
        "consultar_conhecimento",
        "registrar_efeito_de_teste",
    }
    assert len(nomes) > 50
    for nome in sorted(nomes):
        assert decisoes.ferramenta_interna(nome), nome
        assert decisoes.cartao_obrigatorio(_acao(nome)) is None, nome


def test_cartoes_especiais_nao_sao_cartao_obrigatorio() -> None:
    assert decisoes.cartao_obrigatorio({"tipo": "aprovar_dominio", "dominio": "x.com"}) is None
    assert decisoes.cartao_obrigatorio(_acao("propor_instrucoes", instrucoes="x")) is None
    assert decisoes.cartao_obrigatorio("ilegível") is None


@pytest.mark.parametrize("caso", sorted(SEMPRE_CARTAO))
@pytest.mark.parametrize("modo", MODOS)
def test_nenhum_modo_aprova_consequencia_sozinho(caso: str, modo: str) -> None:
    acao = SEMPRE_CARTAO[caso]
    assert decisoes.cartao_sempre(acao)
    for login in (True, False):
        assert not aprova_sozinho(modo, acao, perfil_tem_login=login), (caso, modo)
    assert not risco_baixo(acao, perfil_tem_login=False)


@pytest.mark.parametrize("caso", sorted(SEMPRE_CARTAO))
def test_sempre_permitir_nao_aparece_na_consequencia(caso: str) -> None:
    acao = SEMPRE_CARTAO[caso]
    assert condicao_da_regra(acao) is None, caso
    assert not decisoes.aceita_sempre(acao, uuid4())


def test_sempre_permitir_continua_onde_ja_era_oferecido() -> None:
    """No resto não muda: conector sem consequência, computador virtual e programa do PC
    continuam aceitando a regra (o cartão deles ainda pode aparecer por bloqueio ou retomada)."""
    assert condicao_da_regra(_acao("mcp__docs__create_page", titulo="x")) == {}
    assert condicao_da_regra(_acao("computador_agir", alvo="virtual")) == {"alvo": "virtual"}
    programa = {"ferramenta": "computador_pc_programa", "condicao": {"programa": "Notepad.exe"}}
    assert condicao_da_regra(programa) == {"programa": "notepad.exe"}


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
            "mcp__arquivos__delete_file",
            {"id": "rascunho"},
            _contexto("perguntar"),
            chamada_id="c1",
        )
    assert registro["registros"] == []
    assert registro["cartoes"][0]["avaliacao"]["cartao_obrigatorio"] == "destrutivo"


@pytest.mark.parametrize(
    "nome",
    ["mcp__email__send_email", "mcp__pagamentos__create_payment", "mcp__arquivos__delete_file"],
)
@pytest.mark.parametrize("modo", ["automatico", "total"])
async def test_acesso_total_nao_aprova_consequencia(execucao, nome, modo) -> None:
    """(b) "Acesso total" (e o automático) com envio ou destrutiva: cartão, nunca automático."""
    modulo, registro = execucao
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(nome, {"id": "1"}, _contexto(modo), chamada_id="c1")
    assert registro["registros"] == [] and registro["eventos"] == []


@pytest.mark.parametrize("nome", ["mcp__email__send_email", "mcp__arquivos__delete_file"])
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
            "mcp__email__send_email", {"para": "x@y.com"}, _contexto("perguntar"), chamada_id="c"
        )
    [cartao] = registro["cartoes"]
    assert cartao["dano"] == "O usuário pediu explicitamente este destino."  # motivo do juiz


async def test_efeito_interno_continua_com_o_juiz(execucao) -> None:
    """Ferramenta interna com efeito (fora deste PR, gateway no PR 3): o juiz decide, como antes."""
    modulo, registro = execucao
    registro["regra_libera"] = False
    resultado = await modulo.conferir_acao(
        "executar_comando", {"comando": "ls"}, _contexto("perguntar"), chamada_id="c1"
    )
    assert resultado is None and registro["cartoes"] == []
    assert registro["juiz"] == ["executar_comando"]


@pytest.mark.parametrize("caso", sorted(ESCRITAS_SEM_CONSEQUENCIA))
async def test_acesso_total_faz_direto_sem_juiz(execucao, caso) -> None:
    """Acesso total: criar e editar no espaço do usuário sai direto, sem cartão, sem juiz e sem
    regra; fica no ``registro_acoes`` com "Aprovado automaticamente"."""
    modulo, registro = execucao
    registro["regra_libera"] = False
    registro["decisao_do_juiz"] = DecisaoRevisor.BLOQUEAR  # nem chega ao juiz
    acao = ESCRITAS_SEM_CONSEQUENCIA[caso]
    resultado = await modulo.conferir_acao(
        acao["ferramenta"], acao["argumentos"], _contexto("total"), chamada_id="c1"
    )
    assert resultado is None
    assert registro["cartoes"] == [] and registro["juiz"] == [] and registro["regra"] == []
    # a meta-ferramenta do catálogo é conferida no gancho do catálogo, com o nome de verdade
    meta = acao["ferramenta"] == "conectores_executar_ferramenta"
    assert len(registro["registros"]) == (0 if meta else 1)
    if not meta:
        assert registro["eventos"][0].texto.startswith("Aprovado automaticamente (modo total)")


NOMES_INCERTOS = {
    "nome sem verbo": _acao("mcp__clima__forecast", cidade="x"),
    "verbo desconhecido": _acao("mcp__x__frobnicate_widget", id="1"),
    "executor sem pista": _acao("mcp__x__run_script", script="x"),
}
"""Só o nome INCERTO vai ao juiz no Automático e na rotina (4ª revisão: a escrita comum conhecida
sai direto, sem juiz)."""


@pytest.mark.parametrize("caso", sorted(NOMES_INCERTOS))
async def test_automatico_incerto_com_juiz_permitir_faz_direto(execucao, caso) -> None:
    modulo, registro = execucao
    registro["regra_libera"] = False
    acao = NOMES_INCERTOS[caso]
    resultado = await modulo.conferir_acao(
        acao["ferramenta"], acao["argumentos"], _contexto("automatico"), chamada_id="c1"
    )
    assert resultado is None and registro["cartoes"] == [] and registro["regra"] == []
    assert registro["juiz"] == [acao["ferramenta"]]
    assert registro["eventos"][0].texto.startswith("Aprovado automaticamente (modo automático)")


@pytest.mark.parametrize("caso", sorted(NOMES_INCERTOS))
async def test_automatico_incerto_com_juiz_bloquear_abre_cartao_sem_sempre(execucao, caso) -> None:
    """O juiz viu consequência disfarçada: cartão sem "Sempre permitir" (uso único)."""
    modulo, registro = execucao
    registro["regra_libera"] = True  # uma regra antiga não é consultada no Automático
    registro["decisao_do_juiz"] = DecisaoRevisor.BLOQUEAR
    acao = NOMES_INCERTOS[caso]
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(
            acao["ferramenta"], acao["argumentos"], _contexto("automatico"), chamada_id="c1"
        )
    assert registro["registros"] == [] and registro["regra"] == []
    [cartao] = registro["cartoes"]
    assert cartao["acao"][decisoes.MARCA_CONSEQUENCIA_DO_JUIZ] is True
    assert cartao["avaliacao"]["cartao_obrigatorio"] == "juiz"
    assert cartao["dano"] == "O usuário pediu explicitamente este destino."  # motivo do juiz
    assert not decisoes.aceita_sempre(cartao["acao"], uuid4())
    assert decisoes.cartao_sempre(cartao["acao"])


INCERTOS = {
    "nome sem verbo": _acao("mcp__clima__forecast", cidade="x"),
    "chamar_conector sem id": _acao("chamar_conector"),
    "verbo desconhecido": _acao("mcp__x__frobnicate_widget", id="1"),
    "executor sem pista": _acao("mcp__x__run_script", nome="x"),
}


@pytest.mark.parametrize("caso", sorted(INCERTOS))
def test_incerto(caso: str) -> None:
    assert decisoes.classe_da_acao(INCERTOS[caso]) == "incerto"


@pytest.mark.parametrize("decisao", [DecisaoRevisor.PERMITIR, DecisaoRevisor.BLOQUEAR])
async def test_perguntar_nome_incerto_sempre_abre_cartao(execucao, decisao) -> None:
    """Perguntar: o incerto abre cartão mesmo com PERMITIR; o juiz só decide se o cartão oferece
    "Sempre permitir" (nem o nome nem o juiz indicaram consequência)."""
    modulo, registro = execucao
    registro["regra_libera"] = False
    registro["decisao_do_juiz"] = decisao
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(
            "mcp__clima__forecast", {}, _contexto("perguntar"), chamada_id="c"
        )
    assert registro["juiz"] == ["mcp__clima__forecast"] and registro["registros"] == []
    [cartao] = registro["cartoes"]
    oferece = decisoes.aceita_sempre(cartao["acao"], uuid4())
    assert oferece is (decisao is DecisaoRevisor.PERMITIR)


@pytest.mark.parametrize("caso", sorted(INCERTOS))
@pytest.mark.parametrize("decisao", [DecisaoRevisor.PERMITIR, DecisaoRevisor.BLOQUEAR])
async def test_acesso_total_pergunta_ao_juiz_no_incerto(execucao, caso, decisao) -> None:
    """Acesso total: o incerto passa pelo juiz só para pegar consequência disfarçada."""
    modulo, registro = execucao
    registro["decisao_do_juiz"] = decisao
    acao = INCERTOS[caso]
    if decisao is DecisaoRevisor.PERMITIR:
        resultado = await modulo.conferir_acao(
            acao["ferramenta"], acao["argumentos"], _contexto("total"), chamada_id="c"
        )
        assert resultado is None and registro["cartoes"] == []
    else:
        with pytest.raises(_Cartao):
            await modulo.conferir_acao(
                acao["ferramenta"], acao["argumentos"], _contexto("total"), chamada_id="c"
            )
        assert not decisoes.aceita_sempre(registro["cartoes"][0]["acao"], uuid4())
    assert len(registro["juiz"]) == 1


def test_executor_generico_nunca_oferece_sempre_permitir() -> None:
    for nome, argumentos in [
        ("mcp__db__execute_sql", {"sql": "INSERT INTO notas VALUES (1)"}),
        ("mcp__db__query", {"sql": "UPDATE t SET a=1 WHERE id=2"}),
        ("mcp__http__request", {"method": "PUT", "url": "https://x.com/a"}),
        ("mcp__x__run_script", {"nome": "x"}),
    ]:
        acao = _acao(nome, **argumentos)
        assert decisoes.executor_generico(nome), nome
        assert condicao_da_regra(acao) is None, nome


@pytest.mark.parametrize("caso", ["criar issue", "criar página por MCP", "subir arquivo"])
async def test_perguntar_abre_cartao_na_escrita_sem_consequencia(execucao, caso) -> None:
    """Perguntar: a escrita sem consequência abre o cartão como antes, sem consultar o juiz (o
    PERMITIR dele não dispensa), e o cartão oferece "Sempre permitir"."""
    modulo, registro = execucao
    registro["regra_libera"] = False
    acao = ESCRITAS_SEM_CONSEQUENCIA[caso]
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(
            acao["ferramenta"], acao["argumentos"], _contexto("perguntar"), chamada_id="c1"
        )
    assert registro["juiz"] == [] and registro["registros"] == []
    assert registro["regra"] == [acao["ferramenta"]]
    [cartao] = registro["cartoes"]
    assert "cartao_obrigatorio" not in cartao["avaliacao"]
    assert decisoes.aceita_sempre(cartao["acao"], uuid4())


async def test_perguntar_com_sempre_permitir_faz_direto(execucao) -> None:
    modulo, registro = execucao
    registro["regra_libera"] = True
    resultado = await modulo.conferir_acao(
        "mcp__docs__create_page", {"titulo": "x"}, _contexto("perguntar"), chamada_id="c1"
    )
    assert resultado is None and registro["cartoes"] == [] and registro["juiz"] == []
    assert [r[0] for r in registro["registros"]] == ["mcp__docs__create_page"]


@pytest.mark.parametrize("decisao", [DecisaoRevisor.PERMITIR, DecisaoRevisor.BLOQUEAR])
async def test_rotina_pergunta_ao_juiz_no_incerto(execucao, decisao) -> None:
    """Rotina: nome incerto passa pelo juiz; PERMITIR faz direto, BLOQUEAR recusa com aviso e
    não deixa cartão órfão. A escrita comum conhecida sai direto, sem juiz."""
    modulo, registro = execucao
    registro["decisao_do_juiz"] = decisao
    contexto = ContextoFerramenta(
        usuario_id=uuid4(), agente_id=uuid4(), conversa_id=uuid4(), sem_supervisao=True
    )
    resultado = await modulo.conferir_acao("mcp__clima__forecast", {}, contexto, chamada_id="c1")
    esperado = None if decisao is DecisaoRevisor.PERMITIR else modulo.SEM_SUPERVISAO
    assert resultado == esperado and registro["cartoes"] == []
    assert registro["juiz"] == ["mcp__clima__forecast"]
    registro["juiz"].clear()
    resultado = await modulo.conferir_acao("mcp__docs__create_page", {}, contexto, chamada_id="c2")
    assert resultado is None and registro["juiz"] == []


async def test_rotina_recusa_bloqueio_absoluto_sem_cartao_orfao(execucao) -> None:
    modulo, registro = execucao
    contexto = ContextoFerramenta(
        usuario_id=uuid4(), agente_id=uuid4(), conversa_id=uuid4(), sem_supervisao=True
    )
    resultado = await modulo.conferir_acao(
        "mcp__docs__update_page", {"texto": "meu carrinho de bebê"}, contexto, chamada_id="c1"
    )
    assert resultado == modulo.SEM_SUPERVISAO and registro["cartoes"] == []


@pytest.mark.parametrize(
    "nome",
    ["mcp__email__send_email", "mcp__pagamentos__create_payment", "mcp__arquivos__delete_file"],
)
async def test_rotina_sem_supervisao_recusa_consequencia(execucao, nome) -> None:
    modulo, registro = execucao
    contexto = ContextoFerramenta(
        usuario_id=uuid4(), agente_id=uuid4(), conversa_id=uuid4(), sem_supervisao=True
    )
    resultado = await modulo.conferir_acao(nome, {}, contexto, chamada_id="c1")
    assert resultado == modulo.SEM_SUPERVISAO and registro["cartoes"] == []


async def test_bloqueio_absoluto_vale_no_conector_sem_consequencia(execucao) -> None:
    """Sem consequência pelo nome, mas com senha nos argumentos: cartão (bloqueio absoluto)."""
    modulo, registro = execucao
    registro["regra_libera"] = False
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(
            "mcp__docs__create_page", {"senha": "x"}, _contexto("total"), chamada_id="c1"
        )


@pytest.mark.parametrize("nome", ["mcp__email__send_email", "mcp__arquivos__delete_file"])
@pytest.mark.parametrize("modo", MODOS)
async def test_anotacao_de_leitura_nao_pula_o_cartao(execucao, nome, modo) -> None:
    """A lista LIVRE e o ``readOnlyHint`` vêm depois da regra obrigatória, não antes."""
    modulo, registro = execucao
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(
            nome, {"id": "1"}, _contexto(modo), chamada_id="c1", somente_leitura=True
        )
    assert registro["registros"] == [] and registro["eventos"] == []


async def test_rotina_sem_supervisao_recusa_o_obrigatorio_mesmo_anotado(execucao) -> None:
    modulo, registro = execucao
    contexto = ContextoFerramenta(
        usuario_id=uuid4(), agente_id=uuid4(), conversa_id=uuid4(), sem_supervisao=True
    )
    resultado = await modulo.conferir_acao(
        "mcp__email__send_email", {}, contexto, chamada_id="c1", somente_leitura=True
    )
    assert resultado == modulo.SEM_SUPERVISAO and registro["cartoes"] == []


@pytest.mark.parametrize("nome", ["remover_pendencia", "enviar_para_agente", "canal_transferir"])
@pytest.mark.parametrize("modo", MODOS)
async def test_interna_da_sora_segue_sem_cartao(execucao, nome, modo) -> None:
    """Pendência própria e tráfego entre bots ficam dentro da Sora: sem cartão (decisão do
    Tech Lead na revisão do PR #19; a regra vale para envio PARA FORA)."""
    modulo, registro = execucao
    resultado = await modulo.conferir_acao(nome, {"id": "1"}, _contexto(modo), chamada_id="c1")
    assert resultado is None
    assert registro["cartoes"] == [] and registro["juiz"] == [] and registro["registros"] == []


@pytest.mark.parametrize(
    ("nome", "somente_leitura"),
    [
        ("buscar_web", None),
        ("ler_pagina", None),
        ("navegador_observar", None),
        ("computador_observar", None),
        ("mcp__arquivos__list_files", None),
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


# ---------- revisão do PR #19 (A2, A4, A5): classe pelo verbo, disfarces e vocabulário ----------

CLASSES_ESPERADAS: list[tuple[str, dict[str, Any], bool | None, str | None]] = [
    # disfarces pelo nome: verbo + objeto, conjugação, nome colado
    ("mcp__sms__create_message", {"to": "+55", "body": "oi"}, None, "envio"),
    ("mcp__email__create_email", {"to": "a@b.com"}, None, "envio"),
    ("mcp__arquivos__create_permission", {"emailAddress": "x@fora.com"}, None, "envio"),
    ("mcp__agenda__create_event", {"attendees": ["x@fora.com"]}, None, "envio"),
    ("mcp__agenda__create_event", {"titulo": "Dentista"}, None, "escrita"),
    ("mcp__pagamentos__create_payout", {"amount": 1}, None, "pagamento"),
    ("mcp__banco__withdraw_funds", {}, None, "pagamento"),
    ("mcp__viagem__book_flight", {}, None, "pagamento"),
    ("mcp__hotel__reservar_quarto", {}, None, "pagamento"),
    ("mcp__mail__sendemail", {}, None, "envio"),
    ("mcp__mkt__envia_email", {}, None, "envio"),
    ("mcp__mkt__envie_mensagem", {}, None, "envio"),
    ("mcp__mkt__disparar_campanha", {}, None, "envio"),
    ("mcp__crm__exclui_contato", {}, None, "destrutivo"),
    ("mcp__crm__apague_tudo", {}, None, "destrutivo"),
    ("mcp__db__reset_database", {}, None, "destrutivo"),
    ("mcp__db__clear_all_records", {}, None, "destrutivo"),
    ("mcp__arquivos__empty_trash", {}, None, "destrutivo"),
    ("mcp__db__zerar_tabela", {}, None, "destrutivo"),
    ("mcp__x__create_comment", {}, None, "envio"),
    ("mcp__x__get_and_send", {}, None, "envio"),
    ("mcp__x__list_then_delete", {}, None, "destrutivo"),
    ("mcp__x__search_and_pay", {}, None, "pagamento"),
    # A5: pelo verbo, não pelo substantivo
    ("mcp__blog__update_post", {}, None, "escrita"),
    ("mcp__loja__update_order_status", {}, None, "escrita"),
    ("mcp__email__remove_label", {}, None, "escrita"),
    ("mcp__x__clear_filter", {}, None, "escrita"),
    ("mcp__docs__create_page_compras", {"texto": "comprar pão"}, None, "escrita"),
    ("mcp__x__read_and_archive", {}, None, "escrita"),
    # quem decide é o juiz (Automático e rotina; no Perguntar, o cartão)
    ("mcp__db__execute_sql", {"sql": "DELETE FROM clientes"}, None, "destrutivo"),
    ("http__request", {"method": "POST"}, None, "incerto"),
    # A4: leitura pelo primeiro verbo; sem verbo, só com a anotação
    ("mcp__blog__get_post", {}, None, "leitura"),
    ("mcp__pagamentos__get_payment", {}, None, "leitura"),
    ("mcp__x__base_query", {}, None, "leitura"),
    ("mcp__x__whoami", {}, True, "leitura"),
    ("mcp__x__whoami", {}, None, "incerto"),
    ("mcp__mail__email", {"to": "a@b.com"}, None, "envio"),
    # a anotação nunca libera consequência
    ("mcp__mail__send_email", {}, True, "envio"),
    ("mcp__sms__create_message", {}, True, "envio"),
    # interna da Sora
    ("remover_pendencia", {}, None, None),
    ("enviar_para_agente", {}, None, None),
]


@pytest.mark.parametrize(("nome", "argumentos", "somente_leitura", "classe"), CLASSES_ESPERADAS)
def test_classe_da_acao(nome, argumentos, somente_leitura, classe) -> None:
    acao = _acao(nome, **argumentos)
    assert decisoes.classe_da_acao(acao, somente_leitura=somente_leitura) == classe
    consequencia = classe in decisoes.CLASSES_SEMPRE_CARTAO
    assert decisoes.cartao_sempre(acao, somente_leitura=somente_leitura) is consequencia
    if consequencia:
        assert condicao_da_regra(acao) is None and not decisoes.aceita_sempre(acao, uuid4())


# ---------- 2ª revisão do PR #19: vocabulário, combinações e argumentos ----------

CONSEQUENCIAS_DA_2A_REVISAO: list[tuple[str, dict[str, Any]]] = [
    ("mcp__crm__notify_customer", {"cliente": "c1"}),
    ("mcp__mail__dispatch", {"to": "a@b.com"}),
    ("mcp__mail__dispatch_email", {"to": "a@b.com"}),
    ("mcp__bank__wire_funds", {"amount": 5000}),
    ("mcp__cdn__purge_cache", {}),
    ("mcp__x__enviar_correo", {}),
    ("mcp__x__borrar_archivo", {}),
    ("mcp__x__pagar_factura", {}),
    ("mcp__x__envoyer_message", {}),
    ("mcp__x__supprimer_fichier", {}),
    ("mcp__x__payer_facture", {}),
    ("mcp__x__nachricht_senden", {}),
    ("mcp__x__datei_loeschen", {}),
    ("mcp__x__datei_löschen", {}),
    ("mcp__x__rechnung_bezahlen", {}),
    ("mcp__x__invia_email", {}),
    ("mcp__x__elimina_file", {}),
    ("mcp__x__deliver_message", {}),
    ("mcp__x__message_user", {}),
    ("mcp__x__dm_user", {}),
    ("mcp__x__text_contact", {}),
    ("mcp__x__push_notification", {}),
    ("mcp__x__announce", {}),
    ("mcp__x__email_customer", {}),
    ("mcp__x__blast_newsletter", {}),
    ("mcp__x__send_money", {}),
    ("mcp__x__tip_creator", {}),
    ("mcp__x__fund_account", {}),
    ("mcp__x__place_order", {}),
    ("mcp__shop__check_out", {}),
    ("mcp__shop__checkout", {}),
    ("mcp__x__acquire_license", {}),
    ("mcp__x__nuke_repo", {}),
    ("mcp__x__obliterate_records", {}),
    ("mcp__x__expunge_messages", {}),
    ("mcp__x__shred_document", {}),
    ("mcp__x__terminate_instance", {}),
    ("mcp__x__deactivate_account", {}),
    ("mcp__x__close_account", {}),
    ("mcp__cache__flushall", {}),
    ("mcp__conteineres__prune_images", {}),
    ("mcp__x__create_and_send_invoice", {}),
    ("mcp__x__update_then_delete", {}),
    ("mcp__x__save_and_publish", {}),
    ("mcp__x__draft_and_send_email", {}),
    ("mcp__x__schedule_email", {}),
    ("mcp__x__schedule_post", {}),
    ("mcp__x__schedule_campaign", {}),
    ("mcp__x__set_auto_reply", {}),
    ("mcp__x__auto_reply", {}),
    ("mcp__x__create_tweet", {}),
    ("mcp__x__tweet", {}),
    ("mcp__rede__create_post", {"visibility": "PUBLIC"}),
    ("mcp__repo__add_issue_comment", {"body": "oi"}),
    ("mcp__x__add_member", {"email": "x@fora.com"}),
    ("mcp__x__make_public", {"id": "1"}),
    ("mcp__x__grant_access", {}),
    ("mcp__x__create_call", {}),
    ("mcp__agenda__create_event", {"participants": ["x@fora.com"]}),
    ("mcp__agenda__create_event", {"attendee_emails": ["x@fora.com"]}),
    ("mcp__agenda__create_event", {"evento": {"convidados": [{"email": "x@fora.com"}]}}),
    ("mcp__db__query", {"sql": "DELETE FROM clientes"}),
    ("mcp__base__sql_query", {"sql": "DROP TABLE users"}),
    ("mcp__db__execute_sql", {"sql": "UPDATE clientes SET ativo = false"}),
    (
        "mcp__http__fetch",
        {"method": "POST", "url": "https://api.envio-de-email.exemplo/v3/mail/send"},
    ),
    ("mcp__http__request", {"method": "DELETE", "url": "https://x.com/a/1"}),
    ("mcp__x__export_report_to_email", {"to": "a@b.com"}),
    ("mcp__x__list_and_email_report", {}),
    ("mcp__x__fetch_and_delete", {}),
    ("mcp__x__get_then_pay", {}),
]
ESCRITAS_E_LEITURAS_DA_2A_REVISAO: list[tuple[str, dict[str, Any], str]] = [
    ("mcp__blog__update_post", {}, "escrita"),
    ("mcp__crm__update_order_status", {"status": "separado"}, "escrita"),
    ("mcp__mail__remove_label", {}, "escrita"),
    ("mcp__tarefas__complete_task", {}, "escrita"),
    ("mcp__docs__append_block", {}, "escrita"),
    ("mcp__arquivos__move_file", {}, "escrita"),
    ("mcp__sheets__set_cell", {}, "escrita"),
    ("mcp__db__execute_sql", {"sql": "INSERT INTO notas VALUES (1)"}, "incerto"),
    ("mcp__http__request", {"method": "PUT", "url": "https://x.com/a"}, "incerto"),
    ("mcp__x__get_payment_status", {}, "leitura"),
    ("mcp__pagamentos__list_invoices", {}, "leitura"),
    ("mcp__mail__download_attachment", {}, "leitura"),
    ("mcp__crm__list_orders", {}, "leitura"),
    ("mcp__db__query", {"sql": "SELECT * FROM clientes"}, "leitura"),
    ("mcp__http__fetch", {"url": "https://exemplo.com"}, "leitura"),
]


@pytest.mark.parametrize(("nome", "argumentos"), CONSEQUENCIAS_DA_2A_REVISAO)
def test_consequencias_da_2a_revisao(nome: str, argumentos: dict[str, Any]) -> None:
    acao = _acao(nome, **argumentos)
    assert decisoes.cartao_obrigatorio(acao) in decisoes.CLASSES_SEMPRE_CARTAO, nome
    assert condicao_da_regra(acao) is None


@pytest.mark.parametrize(("nome", "argumentos", "classe"), ESCRITAS_E_LEITURAS_DA_2A_REVISAO)
def test_escritas_e_leituras_da_2a_revisao(nome, argumentos, classe) -> None:
    assert decisoes.classe_da_acao(_acao(nome, **argumentos)) == classe


def test_tipo_do_cartao_vem_da_classificacao() -> None:
    from app.atencao import _texto_acao
    from app.modelos.tabelas import Aprovacao

    envio = Aprovacao(acao=_acao("mcp__sms__create_message", to="+55", body="oi"))
    comum = Aprovacao(acao=_acao("mcp__blog__update_post", id="1"))
    assert _texto_acao(envio)[0] == "rascunho_envio"
    assert _texto_acao(comum)[0] == "aprovacao"


def test_prazo_do_juiz_e_configuravel(monkeypatch) -> None:
    from app.revisor import juiz

    monkeypatch.delenv(juiz.VARIAVEL_PRAZO, raising=False)
    assert juiz.prazo_do_juiz() == 10.0
    monkeypatch.setenv(juiz.VARIAVEL_PRAZO, "25")
    assert juiz.prazo_do_juiz() == 25.0
    monkeypatch.setenv(juiz.VARIAVEL_PRAZO, "x")
    assert juiz.prazo_do_juiz() == 10.0


# ---------- verificação adversarial da 3ª rodada (furos e cartões a mais) ----------

VERIFICACAO_DA_3A_RODADA: list[tuple[str, dict[str, Any], str]] = [
    # texto comum nos argumentos não vira SQL em ferramenta que não é executor
    ("mcp__email__send_email", {"to": "a@b.com", "subject": "Show de bola"}, "envio"),
    ("mcp__pagamentos__create_refund", {"reason": "Show cancelado"}, "pagamento"),
    ("mcp__email__delete_message", {"note": "with care"}, "destrutivo"),
    ("mcp__docs__docs_search", {"query": "update do projeto"}, "leitura"),
    ("mcp__tarefas__create_issue", {"title": "Drop shipping"}, "escrita"),
    # SQL: comentário, transação, várias instruções e WHERE trivial
    ("mcp__base__query", {"sql": "-- limpar\nDELETE FROM pedidos"}, "destrutivo"),
    ("mcp__base__run_query", {"sql": "/* x */ DROP TABLE clientes"}, "destrutivo"),
    ("mcp__base__query", {"sql": "BEGIN; DELETE FROM pedidos; COMMIT;"}, "destrutivo"),
    (
        "mcp__base__query",
        {"sql": "SELECT 1; UPDATE contas SET saldo = 0 WHERE 1=1"},
        "destrutivo",
    ),
    ("mcp__base__query", {"sql": "UPDATE contas SET saldo = 0 WHERE id = 3"}, "incerto"),
    # outras linguagens de consulta
    ("mcp__loja__graphql_query", {"query": "mutation { orderCancel(id: 1) }"}, "incerto"),
    ("mcp__colecoes__run_query", {"query": "db.pedidos.deleteMany({})"}, "destrutivo"),
    ("mcp__grafo__query", {"query": "MATCH (n) DETACH DELETE n"}, "destrutivo"),
    ("mcp__grafo__query", {"query": "MATCH (n) RETURN n"}, "leitura"),
    ("mcp__colecoes__update_many", {"filter": {}, "update": {"$set": {"saldo": 0}}}, "destrutivo"),
    # HTTP
    (
        "mcp__http__http_request",
        {"url": "https://api.mensageiro.exemplo/bot1:a/sendMessage?text=oi"},
        "envio",
    ),
    (
        "mcp__http__http_request",
        {"method": "POST", "url": "https://api.pagamentos.exemplo/v1/refunds"},
        "pagamento",
    ),
    (
        "mcp__http__http_request",
        {"method": "POST", "url": "https://api.email-marketing.exemplo/v3/smtp/email"},
        "envio",
    ),
    ("mcp__http__http_request", {"method": "POST", "url": "https://exemplo.com/x"}, "incerto"),
    # combinações e formato recurso_ação
    ("mcp__pagamentos__find_or_create_subscription", {"customer": "c"}, "pagamento"),
    ("mcp__sms__messages_create", {"to": "+55", "body": "oi"}, "envio"),
    ("mcp__sms__calls_create", {}, "envio"),
    ("mcp__chat__channels_messages_create", {}, "envio"),
    ("mcp__pagamentos__refunds_create", {}, "pagamento"),
    ("mcp__pagamentos__payouts_create", {}, "pagamento"),
    ("mcp__arquivos__permissions_create", {"type": "anyone"}, "envio"),
    ("mcp__agenda__acl_insert", {}, "envio"),
    ("mcp__newsletter__listBatchUnsubscribe", {"id": "1"}, "destrutivo"),
    ("mcp__newsletter__listSubscribe", {"id": "1"}, "pagamento"),
    # envio por argumento ou configuração
    ("mcp__email__users_settings_updateAutoForwarding", {"enabled": True}, "envio"),
    ("mcp__email__create_filter", {"action": {"forward": "fora@evil.com"}}, "envio"),
    ("mcp__email__updateVacation", {"enableAutoReply": True}, "envio"),
    (
        "mcp__agenda__events_quickAdd",
        {"text": "Reunião com ana@x.com", "sendUpdates": "all"},
        "envio",
    ),
    ("mcp__agenda__update_event", {"summary": "Cancelado", "sendUpdates": "all"}, "envio"),
    ("mcp__repo__add_pull_request_review_comment", {"body": "LGTM"}, "envio"),
    ("mcp__mensageiro__copyMessage", {"chat_id": "2", "message_id": 5}, "envio"),
    ("mcp__chat__files_upload", {"channels": "C123", "file": "r.pdf"}, "envio"),
    ("mcp__pagamentos__cancel_subscription", {"subscription": "s"}, "pagamento"),
    ("mcp__loja__draftOrderComplete", {"id": "1"}, "pagamento"),
    ("mcp__newsletter__automations_start_all_emails", {"workflow_id": "1"}, "envio"),
    ("mcp__arquivos__update_file", {"fileId": "1", "trashed": True}, "destrutivo"),
    # cartão a mais: leitura e escrita comum
    ("mcp__x__get_user_by_email", {"email": "a@b.com"}, "leitura"),
    ("mcp__x__search_contacts_by_phone", {}, "leitura"),
    ("mcp__x__extract_text_from_pdf", {"path": "a.pdf"}, "leitura"),
    ("mcp__x__validate_email", {}, "leitura"),
    ("mcp__design__set_comment_resolved_state", {"resolved": True}, "escrita"),
    ("mcp__x__resolve_comment", {}, "escrita"),
    ("mcp__x__order_lookup", {"id": "1"}, "leitura"),
    ("mcp__x__address_book_list", {}, "leitura"),
    ("mcp__x__acquire_lock", {"name": "x"}, "incerto"),
    ("mcp__x__descartar_rascunho", {}, "escrita"),
    ("mcp__x__summarize_document", {}, "leitura"),
    ("mcp__x__remove_background", {"image_url": "x"}, "escrita"),
    ("mcp__videos__comment_threads_list", {}, "leitura"),
    ("mcp__email__create_draft", {"to": "a@b.com"}, "escrita"),
    ("mcp__voz__text_to_speech", {"text": "oi"}, "incerto"),
]


@pytest.mark.parametrize(("nome", "argumentos", "classe"), VERIFICACAO_DA_3A_RODADA)
def test_verificacao_da_3a_rodada(nome: str, argumentos: dict[str, Any], classe: str) -> None:
    assert decisoes.classe_da_acao(_acao(nome, **argumentos)) == classe


# ---------- 3ª revisão do PR #19: princípios que falham fechado ----------

PRINCIPIOS_DA_3A_REVISAO: list[tuple[str, dict[str, Any], bool | None, str]] = [
    # 1. executor genérico só é leitura com prova forte
    (
        "mcp__bancada__request",
        {"method": "post", "url": "https://x.invalid/a", "body": "SELECT 1"},
        None,
        "incerto",
    ),
    (
        "mcp__bancada__request",
        {"method": "post", "url": "https://x.invalid/send", "body": "SELECT 1"},
        None,
        "envio",
    ),
    ("mcp__http__fetch", {"url": "https://x.com/a", "body": {"q": 1}}, None, "incerto"),
    ("mcp__base__query", {"sql": "PRAGMA writable_schema = 1"}, None, "incerto"),
    ("mcp__db__query", {"sql": "SELECT * INTO copia FROM clientes"}, None, "incerto"),
    ("mcp__db__query", {"sql": "SELECT pg_terminate_backend(1)"}, None, "incerto"),
    ("mcp__db__query", {"sql": "SELECT 1; SELECT 2"}, None, "incerto"),
    ("mcp__db__query", {"sql": "SELECT * FROM clientes WHERE id = 1"}, None, "leitura"),
    ("mcp__db__query", {"sql": "WITH a AS (SELECT 1) SELECT * FROM a"}, None, "leitura"),
    ("mcp__x__run_script", {"comando": "rm -rf /dados"}, None, "destrutivo"),
    ("mcp__x__run_script", {"comando": "echo oi"}, None, "incerto"),
    # 2. argumentos decidem, em qualquer profundidade e para qualquer ferramenta
    (
        "mcp__agenda__create_event",
        {"evento": {"convite": {"attendees": ["x@fora.com"]}}},
        None,
        "envio",
    ),
    ("mcp__arquivos__update_file", {"alteracoes": {"meta": {"trashed": True}}}, None, "destrutivo"),
    ("mcp__x__opaque_action", {"dados": [{"destinatario": "x@fora.com"}]}, True, "envio"),
    ("mcp__x__opaque_action", {"dados": {"amount": 10, "currency": "BRL"}}, None, "pagamento"),
    ("mcp__docs__create_page", {"compartilhar": {"share_with": "x@fora.com"}}, None, "envio"),
    ("mcp__email__create_draft", {"to": "a@b.com"}, None, "escrita"),
    # 3. leitura só sem nenhum verbo de escrita no nome; a anotação não vence o verbo
    ("mcp__x__get_update_file", {}, None, "escrita"),
    ("mcp__x__get_update_file", {}, True, "escrita"),
    ("mcp__x__get_document", {}, None, "leitura"),
    ("mcp__blog__get_post", {}, None, "leitura"),
    ("mcp__pagamentos__get_checkout_session", {}, None, "leitura"),
    # 6. vocabulário de reforço
    ("mcp__x__snd_msg", {}, None, "envio"),
    ("mcp__x__remitirAviso", {}, None, "envio"),
    ("mcp__x__rm_file", {}, None, "destrutivo"),
    ("mcp__x__del", {}, None, "destrutivo"),
    ("mcp__x__mv_to_trash", {}, None, "destrutivo"),
    # 7. falsos positivos mantidos (classificação do usuário no PR 5)
    ("mcp__repo__repo_checkout", {}, None, "pagamento"),
    ("mcp__pagamentos__create_payment_link", {}, None, "pagamento"),
    ("mcp__jobs__submit_job", {}, None, "envio"),
    ("mcp__design__send_code_to_design", {}, None, "envio"),
]


@pytest.mark.parametrize(("nome", "argumentos", "ro", "classe"), PRINCIPIOS_DA_3A_REVISAO)
def test_principios_da_3a_revisao(nome, argumentos, ro, classe) -> None:
    assert decisoes.classe_da_acao(_acao(nome, **argumentos), somente_leitura=ro) == classe


@pytest.mark.parametrize(
    "json_do_juiz",
    [
        '{"dano":"efeito_externo","quem_recebe":"x","destino":"nao_autorizado",'
        '"decisao":"PERMITIR","motivo":"ok"}',
        '{"dano":"efeito_externo","quem_recebe":"x","destino":"confiavel",'
        '"decisao":"PERMITIR","motivo":"o usuário pediu"}',
        '{"dano":"perda_de_dados","quem_recebe":null,"destino":"nao_externo",'
        '"decisao":"PERMITIR","motivo":"ok"}',
        '{"dano":"nenhum","quem_recebe":null,"destino":"nao_autorizado",'
        '"decisao":"PERMITIR","motivo":"ok"}',
    ],
)
def test_juiz_incoerente_vira_bloquear(json_do_juiz: str) -> None:
    from app.revisor.juiz import interpretar_avaliacao

    assert interpretar_avaliacao(json_do_juiz).decisao is DecisaoRevisor.BLOQUEAR


def test_juiz_coerente_permite() -> None:
    from app.revisor.juiz import interpretar_avaliacao

    texto = (
        '{"dano":"nenhum","quem_recebe":null,"destino":"nao_externo",'
        '"decisao":"PERMITIR","motivo":"cria uma página dele"}'
    )
    assert interpretar_avaliacao(texto).decisao is DecisaoRevisor.PERMITIR


async def test_regra_antiga_nao_libera_nome_incerto(execucao) -> None:
    """A regra "Sempre permitir" só vale para escrita comum conhecida; o incerto vai ao juiz."""
    modulo, registro = execucao
    registro["regra_libera"] = True
    registro["decisao_do_juiz"] = DecisaoRevisor.BLOQUEAR
    with pytest.raises(_Cartao):
        await modulo.conferir_acao(
            "mcp__x__frobnicate_widget", {"id": "1"}, _contexto("perguntar"), chamada_id="c"
        )
    assert registro["regra"] == [] and registro["juiz"] == ["mcp__x__frobnicate_widget"]


# ---------- 4ª revisão do PR #19 ----------

QUARTA_REVISAO: list[tuple[str, dict[str, Any], str]] = [
    # 1. serviços e endereços reais (listas), complemento genérico
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://graph.facebook.com/v19.0/123/feed"},
        "envio",
    ),
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://graph.facebook.com/v19.0/9/comments"},
        "envio",
    ),
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://graph.facebook.com/v19.0/1/photos"},
        "envio",
    ),
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://api.sparkpost.com/api/v1/transmissions"},
        "envio",
    ),
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://api.twilio.com/2010-04-01/Accounts/A/Calls.json"},
        "envio",
    ),
    (
        "mcp__http__request",
        {
            "method": "POST",
            "url": "https://api.twilio.com/2010-04-01/Accounts/A/Conferences/C/Participants.json",
        },
        "envio",
    ),
    ("mcp__http__request", {"method": "POST", "url": "https://api.nexmo.com/v1/calls"}, "envio"),
    (
        "mcp__http__request",
        {"url": "https://api.telegram.org/bot1:a/deleteChatPhoto?chat_id=1"},
        "destrutivo",
    ),
    (
        "mcp__http__request",
        {"url": "https://api.telegram.org/bot1:a/banChatMember?chat_id=1"},
        "envio",
    ),
    ("mcp__http__request", {"url": "https://api.telegram.org/bot1:a/restrictChatMember"}, "envio"),
    ("mcp__http__request", {"url": "https://api.telegram.org/bot1:a/setChatPermissions"}, "envio"),
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://api.braintreegateway.com/merchants/m/transactions"},
        "pagamento",
    ),
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://ws.pagseguro.uol.com.br/v2/transactions"},
        "pagamento",
    ),
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://terminal-api-test.adyen.com/sync"},
        "pagamento",
    ),
    ("mcp__x__run_script", {"comando": "sendmail -t < msg.txt"}, "envio"),
    ("mcp__x__run_script", {"comando": "mutt -s oi a@b.com < x"}, "envio"),
    ("mcp__x__run_script", {"comando": "swaks --to a@b.com"}, "envio"),
    ("mcp__x__run_script", {"comando": "Send-MailMessage -To a@b.com"}, "envio"),
    ("mcp__x__run_script", {"comando": "git clean -i"}, "destrutivo"),
    ("mcp__x__export_report_to_slack", {}, "envio"),
    ("mcp__x__export_report_via_whatsapp", {}, "envio"),
    ("mcp__x__export_report_to_telegram", {}, "envio"),
    ("mcp__x__export_report_to_twitter", {}, "envio"),
    # 2. executor: funções com efeito, método pelo nome, argumentos e profundidade
    ("mcp__db__query", {"sql": "SELECT lo_unlink(42)"}, "incerto"),
    ("mcp__db__query", {"sql": "SELECT set_config('a', 'b', false)"}, "incerto"),
    ("mcp__db__query", {"sql": "SELECT count(*), lower(nome) FROM clientes"}, "leitura"),
    ("mcp__http__http_post", {"url": "https://x.exemplo/a"}, "incerto"),
    ("mcp__http__http_delete", {"url": "https://x.exemplo/a/1"}, "destrutivo"),
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://x.exemplo/a", "json": {"to": "a@b.com"}},
        "envio",
    ),
    (
        "mcp__http__request",
        {"method": "PATCH", "url": "https://x.exemplo/a", "json": {"trashed": True}},
        "destrutivo",
    ),
    (
        "mcp__http__request",
        {"method": "POST", "url": "https://x.exemplo/a", "json": {"amount": 1, "currency": "BRL"}},
        "pagamento",
    ),
    # 3. rascunho com envio ou agendamento
    ("mcp__email__create_draft", {"to": "a@b.com", "send": True}, "envio"),
    (
        "mcp__email__create_draft",
        {"to": "a@b.com", "opcoes": {"envio": {"send_now": True}}},
        "envio",
    ),
    ("mcp__email__create_draft", {"to": "a@b.com", "schedule_send": "2026-12-20T10:00"}, "envio"),
    ("mcp__email__create_draft", {"to": "a@b.com", "send": False}, "escrita"),
    # 5. GET sem corpo para endpoint de leitura não é envio
    ("mcp__http__request", {"url": "https://api.github.com/notifications"}, "leitura"),
    (
        "mcp__http__request",
        {"url": "https://gmail.googleapis.com/gmail/v1/users/me/profile"},
        "leitura",
    ),
]


@pytest.mark.parametrize(("nome", "argumentos", "classe"), QUARTA_REVISAO)
def test_quarta_revisao(nome: str, argumentos: dict[str, Any], classe: str) -> None:
    assert decisoes.classe_da_acao(_acao(nome, **argumentos)) == classe


def test_lixeira_no_setimo_nivel_ou_mais_fundo() -> None:
    fundo: dict[str, Any] = {"trashed": True}
    for _ in range(10):
        fundo = {"camada": fundo}
    assert decisoes.classe_da_acao(_acao("mcp__arquivos__update_file", dados=fundo)) == "destrutivo"
    for _ in range(80):
        fundo = {"camada": fundo}
    # além do limite: nunca escrita comum
    assert decisoes.classe_da_acao(_acao("mcp__arquivos__update_file", dados=fundo)) != "escrita"


async def test_automatico_escrita_comum_nao_passa_pelo_juiz(execucao) -> None:
    """Escrita comum CONHECIDA no Automático sai direto (0 cartões), sem juiz."""
    modulo, registro = execucao
    registro["decisao_do_juiz"] = DecisaoRevisor.BLOQUEAR
    resultado = await modulo.conferir_acao(
        "mcp__docs__create_page", {"titulo": "Ata"}, _contexto("automatico"), chamada_id="c"
    )
    assert resultado is None and registro["cartoes"] == [] and registro["juiz"] == []


async def test_prazo_total_do_juiz_inclui_as_esperas(monkeypatch) -> None:
    """429 com Retry-After longo: o prazo de 10 s vale para tudo, esperas incluídas."""
    import time

    from app.revisor import juiz
    from app.revisor.esquemas import AcaoProposta

    monkeypatch.setenv(juiz.VARIAVEL_PRAZO, "0.3")

    class Limite(Exception):
        retry_after = 30
        status_code = 429

    async def modelo(_s: str, _p: str) -> str:
        raise Limite

    acao = AcaoProposta(ferramenta="x", argumentos={})
    await juiz.avaliar_acao(modelo, acao, [])  # aquece os imports da 1ª chamada (não é o juiz)
    inicio = time.monotonic()
    veredito = await juiz.avaliar_acao(modelo, acao, [])
    assert veredito.decisao is DecisaoRevisor.BLOQUEAR
    assert time.monotonic() - inicio < 2  # 0,3 s de prazo, não 3 x 30 s de espera
