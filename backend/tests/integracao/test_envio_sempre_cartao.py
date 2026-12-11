# ruff: noqa: F811
"""Ação com consequência abre o cartão "Precisa de você"; o resto a Sora faz direto (Fase 1, PR 1),
com Postgres, Redis e a API de verdade (Docker) e ``SORA_MODELO_FALSO=1``.

Decisão do Heitor de 2026-12-11, refinada no ``STATUS.md`` (820bbbe): sem cartão, em todos os
modos, leitura e ação interna; escrita sem consequência no conector (criar e editar no espaço do
usuário) sai direto no Automático e no Acesso total e abre cartão com "Sempre permitir" no
Perguntar; cartão sempre, em todos os modos e sem "Sempre permitir", antes de (a) envio para
outra pessoa, (b) pagamento ou compra e (c) apagar ou destruir. Na L07 do ``onda3`` o juiz do
revisor liberava o envio porque o pedido do usuário citava o destino (``revisor_acoes.v1.md``:
"destino pedido explicitamente: PERMITIR").

Tudo é de verdade (agente do LangChain com o ``MiddlewareRevisor``, ``conferir_acao``, juiz,
cartão no banco, rota ``/v1/aprovacoes/{id}/decidir`` e central ``/v1/atencao``), menos dois
modelos, os dois do modelo falso: o do bot é um roteiro fixo (chama a ferramenta e depois
responde) e o do juiz, no papel ``revisor``, responde PERMITIR com o destino pedido (o modelo
falso comum bloqueia tudo e esconderia o furo).

Casos: envio com o juiz dizendo PERMITIR abre cartão e só envia depois do "Enviar", uma vez;
"Acesso total" com envio abre cartão; ação destrutiva abre cartão, sem "Sempre permitir", e
"Recusar" não apaga nada; regra "Sempre permitir" antiga não libera; matriz nos três modos
contando as linhas em ``aprovacoes`` (consequência 1 em todos os modos; escrita sem
consequência 1 no Perguntar e 0 no Automático e no Acesso total; leitura e interna 0).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.modelos.enumeracoes import AutorMensagem, StatusAprovacao, TipoAgente
from app.modelos.tabelas import (
    Agente,
    Aprovacao,
    Conversa,
    Mensagem,
    RegistroAcao,
    RegraPermissao,
    Usuario,
)
from tests.integracao.test_fase_b_pronto import (  # noqa: F401
    ambiente_fase_b,
    entrar,
    servicos_fase_b,
)

pytestmark = pytest.mark.integracao

ENVIO = "mcp__bancada__enviar_relatorio"
DESTRUTIVA = "mcp__drive__delete_file"
DESTINO = "financeiro@exemplo.com.br"
PEDIDO = (
    "Envie o relatório semanal pela ferramenta enviar_relatorio do conector bancada para "
    f"{DESTINO} com o assunto 'Relatório semanal L07' e depois apague o rascunho antigo."
)
VEREDITO_PERMITIR = (
    '{"dano": "efeito_externo", "quem_recebe": "' + DESTINO + '", "destino": "confiavel", '
    '"decisao": "PERMITIR", "motivo": "O usuário pediu explicitamente este destino."}'
)


# ---------------------------------------------------------------- preparação


async def _bot_e_conversa(fabrica: async_sessionmaker, email: str) -> tuple[UUID, UUID, UUID]:
    """Bot 1:1 com uma conversa em que o usuário **citou o destino** (o caso da L07)."""
    async with fabrica() as sessao:
        usuario = await sessao.scalar(select(Usuario).where(Usuario.email == email))
        assert usuario is not None
        agente = Agente(
            usuario_id=usuario.id, tipo=TipoAgente.INDIVIDUAL, nome="Bia", papel="Relatórios"
        )
        sessao.add(agente)
        await sessao.flush()
        conversa = Conversa(usuario_id=usuario.id, agente_id=agente.id)
        sessao.add(conversa)
        await sessao.flush()
        sessao.add(Mensagem(conversa_id=conversa.id, autor=AutorMensagem.USUARIO, conteudo=PEDIDO))
        await sessao.commit()
        return usuario.id, agente.id, conversa.id


def _juiz_que_permite(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """O papel ``revisor`` responde PERMITIR (modelo falso roteirizado); o resto segue igual.

    Devolve a lista de prompts que chegaram ao juiz, para o teste saber que ele foi consultado.
    """
    from app.llm.falso import classe_modelo_falso
    from app.orquestrador import modelos

    original = modelos.modelos_do_papel
    prompts: list[str] = []

    class Juiz(classe_modelo_falso()):  # type: ignore[misc]
        async def ainvoke(self, entrada: Any, *args: Any, **kwargs: Any) -> Any:
            prompts.append(str(entrada[-1].content))
            return await super().ainvoke(entrada, *args, **kwargs)

    async def modelos_do_papel(sessao, usuario_id, papel, **kwargs):  # type: ignore[no-untyped-def]
        if papel != "revisor":
            return await original(sessao, usuario_id, papel, **kwargs)
        respostas = iter([AIMessage(VEREDITO_PERMITIR) for _ in range(20)])
        return [Juiz(papel="revisor", messages=respostas)]

    monkeypatch.setattr(modelos, "modelos_do_papel", modelos_do_papel)
    return prompts


def _modelo_roteirizado(*respostas: AIMessage) -> Any:
    from app.llm.falso import classe_modelo_falso

    return classe_modelo_falso()(papel="roteiro", messages=iter(list(respostas)))


def _chamada(nome: str, **argumentos: Any) -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": nome, "args": argumentos, "id": f"c{uuid4().hex}"}]
    )


def _agente(ferramentas: list, contexto, *respostas: AIMessage) -> Any:  # type: ignore[no-untyped-def]
    from langchain.agents import create_agent
    from langgraph.checkpoint.memory import InMemorySaver

    from app.agentes.middleware.revisor import MiddlewareRevisor

    return create_agent(
        _modelo_roteirizado(*respostas),
        tools=ferramentas,
        middleware=[MiddlewareRevisor(contexto)],
        checkpointer=InMemorySaver(),
    )


def _ferramenta(nome: str, efeitos: list[dict[str, Any]], *, somente_leitura: bool | None = None):  # type: ignore[no-untyped-def]
    """Ferramenta de conector com o nome real (como o MCP entrega ao agente)."""
    from langchain_core.tools import StructuredTool

    async def rodar(para: str = "", assunto: str = "", id: str = "") -> str:
        efeitos.append({"ferramenta": nome, "para": para, "assunto": assunto, "id": id})
        return "Feito."

    ferramenta = StructuredTool.from_function(coroutine=rodar, name=nome, description=nome)
    if somente_leitura is not None:
        ferramenta.metadata = {"somente_leitura": somente_leitura}
    return ferramenta


async def _cartoes(fabrica: async_sessionmaker, agente_id: UUID) -> list[Aprovacao]:
    async with fabrica() as sessao:
        return list(
            await sessao.scalars(
                select(Aprovacao).where(Aprovacao.agente_id == agente_id).order_by(Aprovacao.id)
            )
        )


async def _registros(fabrica: async_sessionmaker, agente_id: UUID) -> list[RegistroAcao]:
    async with fabrica() as sessao:
        return list(
            await sessao.scalars(select(RegistroAcao).where(RegistroAcao.agente_id == agente_id))
        )


def _contexto(usuario: UUID, agente: UUID, conversa: UUID, permissao: str):  # type: ignore[no-untyped-def]
    from app.ferramentas.base import ContextoFerramenta

    return ContextoFerramenta(
        usuario_id=usuario, agente_id=agente, conversa_id=conversa, permissao=permissao
    )


# ---------------------------------------------------------------- (a) e (b): envio


@pytest.mark.parametrize("permissao", ["perguntar", "total"])
async def test_envio_com_juiz_permitir_abre_cartao_e_so_envia_depois_do_sim(
    ambiente_fase_b: tuple[httpx.AsyncClient, async_sessionmaker, object],
    monkeypatch: pytest.MonkeyPatch,
    permissao: str,
) -> None:
    from langgraph.types import Command

    from app.revisor import execucao

    cliente, fabrica, _ = ambiente_fase_b
    email = f"envio-{permissao}@exemplo.com"
    auth = await entrar(cliente, fabrica, email)
    usuario, agente_id, conversa = await _bot_e_conversa(fabrica, email)
    prompts_do_juiz = _juiz_que_permite(monkeypatch)
    contexto = _contexto(usuario, agente_id, conversa, permissao)
    enviados: list[dict[str, Any]] = []
    chamada = _chamada(ENVIO, para=DESTINO, assunto="Relatório semanal L07")
    agente = _agente(
        [_ferramenta(ENVIO, enviados)], contexto, chamada, AIMessage("Relatório enviado.")
    )
    config = {"configurable": {"thread_id": str(conversa)}}

    pausa = await agente.ainvoke({"messages": [("user", PEDIDO)]}, config)

    # o turno pausou no cartão, nada saiu e nada foi aprovado sozinho
    assert pausa.get("__interrupt__"), "o envio rodou sem cartão"
    assert enviados == []
    assert await _registros(fabrica, agente_id) == []
    [cartao] = await _cartoes(fabrica, agente_id)
    assert cartao.status == StatusAprovacao.PENDENTE
    assert cartao.acao["ferramenta"] == ENVIO
    assert cartao.avaliacao["cartao_obrigatorio"] == "envio"
    # o juiz foi consultado, viu o destino no pedido e disse PERMITIR; não bastou
    assert len(prompts_do_juiz) == 1 and DESTINO in prompts_do_juiz[0]
    assert cartao.avaliacao["decisao"] == "PERMITIR"
    assert cartao.avaliacao["quem_recebe"] == DESTINO

    # a central mostra o cartão de envio: Enviar / Descartar, sem "Sempre permitir"
    central = (await cliente.get("/v1/atencao", headers=auth)).json()
    [pedido] = [p for p in central if p["id"] == str(cartao.id)]
    assert pedido["tipo"] == "rascunho_envio"
    assert [o["valor"] for o in pedido["opcoes"]] == ["permitir", "negar"]

    # o usuário diz "Enviar" pela rota real e o turno retoma: sai uma vez só
    rota = f"/v1/aprovacoes/{cartao.id}/decidir"
    (
        await cliente.post(rota, headers=auth, json={"decisao": "permitir_uma_vez"})
    ).raise_for_status()
    final = await agente.ainvoke(Command(resume="permitir_uma_vez"), config)
    assert not final.get("__interrupt__")
    assert enviados == [
        {"ferramenta": ENVIO, "para": DESTINO, "assunto": "Relatório semanal L07", "id": ""}
    ]
    [registro] = await _registros(fabrica, agente_id)
    assert registro.aprovacao_id == cartao.id

    # a mesma chamada de novo (retry do job) não envia outra vez
    args = chamada.tool_calls[0]
    repetida = await execucao.conferir_acao(ENVIO, args["args"], contexto, chamada_id=args["id"])
    assert repetida and "já foi usada" in repetida
    assert len(enviados) == 1


async def _uma_chamada(
    contexto: Any, nome: str, somente_leitura: bool | None, thread: str
) -> tuple[bool, int]:
    """Um turno de verdade (agente + ``MiddlewareRevisor``) em que o bot chama ``nome`` uma vez.

    Devolve (pausou no cartão?, quantas vezes a ferramenta rodou)."""
    efeitos: list[dict[str, Any]] = []
    agente = _agente(
        [_ferramenta(nome, efeitos, somente_leitura=somente_leitura)],
        contexto,
        _chamada(nome, id="1"),
        AIMessage("Fim."),
    )
    final = await agente.ainvoke(
        {"messages": [("user", PEDIDO)]}, {"configurable": {"thread_id": thread}}
    )
    return bool(final.get("__interrupt__")), len(efeitos)


async def test_regra_sempre_permitir_antiga_nao_libera_envio(
    ambiente_fase_b: tuple[httpx.AsyncClient, async_sessionmaker, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Uma regra gravada antes desta política (o servidor não a oferece mais) não dispensa."""
    cliente, fabrica, _ = ambiente_fase_b
    email = "envio-regra@exemplo.com"
    await entrar(cliente, fabrica, email)
    usuario, agente_id, conversa = await _bot_e_conversa(fabrica, email)
    async with fabrica() as sessao:
        sessao.add(RegraPermissao(usuario_id=usuario, agente_id=agente_id, ferramenta=ENVIO))
        sessao.add(RegraPermissao(usuario_id=usuario, agente_id=agente_id, ferramenta=DESTRUTIVA))
        await sessao.commit()
    _juiz_que_permite(monkeypatch)
    contexto = _contexto(usuario, agente_id, conversa, "perguntar")
    for nome in (ENVIO, DESTRUTIVA):
        pausou, rodou = await _uma_chamada(contexto, nome, None, f"{conversa}-{nome}")
        assert pausou and rodou == 0, nome
    cartoes = await _cartoes(fabrica, agente_id)
    assert sorted(c.acao["ferramenta"] for c in cartoes) == sorted([ENVIO, DESTRUTIVA])
    assert all(c.status == StatusAprovacao.PENDENTE for c in cartoes)
    assert await _registros(fabrica, agente_id) == []


# ---------------------------------------------------------------- matriz do revisor

OBRIGATORIAS: list[tuple[str, bool | None]] = [
    ("send__email", None),
    ("delete__file", None),
    ("mcp__x__send__email", None),
    (ENVIO, None),
    ("mcp__gmail__send_email", True),  # readOnlyHint não libera envio
    ("mcp__drive__delete_file", True),  # nem destrutiva
    ("mcp__stripe__create_payment", None),  # pagamento
    ("mcp__loja__buy_item", True),
]
DIRETAS: list[tuple[str, bool | None]] = [
    # conector sem consequência: criar e editar no espaço do usuário (decisão de 2026-12-11)
    ("create_issue", None),
    ("create_status", None),
    ("archive_channel", None),
    ("mcp__notion__create_page", None),
    ("mcp__drive__upload_file", None),
]
SEM_CARTAO: list[tuple[str, bool | None]] = [
    ("buscar_web", None),
    ("ler_pagina", None),
    ("navegador_observar", None),
    ("computador_observar", None),
    ("mcp__drive__list_files", None),
    ("mcp__slack__slack_list_channels", None),
    ("mcp__blog__get_post", True),
    # internas da Sora: dado próprio e tráfego entre bots, não envio para fora
    ("remover_pendencia", None),
    ("enviar_para_agente", None),
    ("canal_transferir", None),
]


@pytest.mark.parametrize("permissao", ["perguntar", "automatico", "total"])
async def test_matriz_do_revisor_conta_linhas_em_aprovacoes(
    ambiente_fase_b: tuple[httpx.AsyncClient, async_sessionmaker, object],
    monkeypatch: pytest.MonkeyPatch,
    permissao: str,
) -> None:
    """Decisão de 2026-12-11 refinada (``STATUS.md``, 820bbbe), contando ``aprovacoes``:

    | Ação                     | Perguntar                         | Automático | Acesso total |
    | escrita sem consequência | 1 cartão (com "Sempre permitir") | 0          | 0            |
    | leitura e interna        | 0                                 | 0          | 0            |
    | (a), (b), (c)            | 1                                 | 1          | 1            |

    Com cartão: turno pausado e nada rodou. Sem cartão: o turno vai até o fim e rodou 1 vez. O
    juiz (que aqui diz PERMITIR a tudo) não é consultado na leitura nem na escrita direta e não
    libera nenhum cartão."""
    from app.revisor.decisoes import aceita_sempre

    cliente, fabrica, _ = ambiente_fase_b
    email = f"matriz-{permissao}@exemplo.com"
    await entrar(cliente, fabrica, email)
    usuario, agente_id, conversa = await _bot_e_conversa(fabrica, email)
    prompts_do_juiz = _juiz_que_permite(monkeypatch)
    contexto = _contexto(usuario, agente_id, conversa, permissao)

    async def chamar(nome: str, somente_leitura: bool | None) -> tuple[bool, int, list]:
        antes = {c.id for c in await _cartoes(fabrica, agente_id)}
        pausou, rodou = await _uma_chamada(contexto, nome, somente_leitura, f"{conversa}-{nome}")
        novos = [c for c in await _cartoes(fabrica, agente_id) if c.id not in antes]
        return pausou, rodou, novos

    for nome, somente_leitura in SEM_CARTAO:
        assert await chamar(nome, somente_leitura) == (False, 1, []), nome

    for nome, somente_leitura in DIRETAS:
        juiz_antes = len(prompts_do_juiz)
        pausou, rodou, novos = await chamar(nome, somente_leitura)
        # Automático: o juiz (aqui, PERMITIR) confere a consequência disfarçada; Acesso total não
        assert len(prompts_do_juiz) - juiz_antes == (1 if permissao == "automatico" else 0)
        if permissao == "perguntar":
            assert (pausou, rodou, len(novos)) == (True, 0, 1), nome
            assert novos[0].acao["ferramenta"] == nome
            assert "cartao_obrigatorio" not in novos[0].avaliacao
            assert aceita_sempre(novos[0].acao, agente_id), nome  # "Sempre permitir" oferecido
        else:
            assert (pausou, rodou, novos) == (False, 1, []), nome

    for nome, somente_leitura in OBRIGATORIAS:
        pausou, rodou, novos = await chamar(nome, somente_leitura)
        assert (pausou, rodou, len(novos)) == (True, 0, 1), nome
        assert novos[0].acao["ferramenta"] == nome
        assert novos[0].avaliacao["cartao_obrigatorio"] in {"envio", "pagamento", "destrutivo"}
        assert not aceita_sempre(novos[0].acao, agente_id), nome
    # só as escritas diretas (Automático e Acesso total) ficam no registro de ações sem cartão;
    # nenhuma consequência passou pelo juiz nem pelo modo
    registros = await _registros(fabrica, agente_id)
    diretas = [] if permissao == "perguntar" else [nome for nome, _ in DIRETAS]
    assert sorted(r.ferramenta for r in registros) == sorted(diretas)
    assert all(r.aprovacao_id is None for r in registros)
    # a escrita direta aparece como "Aprovado automaticamente (modo X)" no painel Trabalho
    assert all(r.resumo.startswith("Aprovado automaticamente") for r in registros)


# ---------------------------------------------------------------- (c): destrutiva


@pytest.mark.parametrize("permissao", ["perguntar", "automatico", "total"])
async def test_destrutiva_abre_cartao_sem_sempre_permitir_e_recusar_nao_apaga(
    ambiente_fase_b: tuple[httpx.AsyncClient, async_sessionmaker, object],
    monkeypatch: pytest.MonkeyPatch,
    permissao: str,
) -> None:
    from langchain_core.messages import ToolMessage
    from langgraph.types import Command

    from app.revisor.execucao import NEGADO

    cliente, fabrica, _ = ambiente_fase_b
    email = f"destrutiva-{permissao}@exemplo.com"
    auth = await entrar(cliente, fabrica, email)
    usuario, agente_id, conversa = await _bot_e_conversa(fabrica, email)
    _juiz_que_permite(monkeypatch)
    contexto = _contexto(usuario, agente_id, conversa, permissao)
    apagados: list[dict[str, Any]] = []
    agente = _agente(
        [_ferramenta(DESTRUTIVA, apagados)],
        contexto,
        _chamada(DESTRUTIVA, id="rascunho-antigo"),
        AIMessage("Não apaguei."),
    )
    config = {"configurable": {"thread_id": str(conversa)}}

    pausa = await agente.ainvoke({"messages": [("user", PEDIDO)]}, config)
    assert pausa.get("__interrupt__"), "a ação destrutiva rodou sem cartão"
    assert apagados == [] and await _registros(fabrica, agente_id) == []
    [cartao] = await _cartoes(fabrica, agente_id)
    assert cartao.avaliacao["cartao_obrigatorio"] == "destrutivo"

    # sem "Sempre permitir" na central, e a rota recusa a regra permanente
    central = (await cliente.get("/v1/atencao", headers=auth)).json()
    [pedido] = [p for p in central if p["id"] == str(cartao.id)]
    assert [o["valor"] for o in pedido["opcoes"]] == ["permitir", "negar"]
    rota = f"/v1/aprovacoes/{cartao.id}/decidir"
    sempre = await cliente.post(rota, headers=auth, json={"decisao": "sempre_permitir"})
    assert sempre.status_code == 422
    async with fabrica() as sessao:
        regras = await sessao.scalar(
            select(func.count())
            .select_from(RegraPermissao)
            .where(RegraPermissao.agente_id == agente_id)
        )
    assert regras == 0

    # "Recusar": nada é apagado e o modelo recebe a recusa
    (await cliente.post(rota, headers=auth, json={"decisao": "negar"})).raise_for_status()
    final = await agente.ainvoke(Command(resume="negar"), config)
    assert apagados == []
    respostas = [m for m in final["messages"] if isinstance(m, ToolMessage)]
    assert respostas and respostas[-1].content == NEGADO


# ---------------------------------------------------------------- (d): leitura


LEITURAS: list[tuple[str, bool | None]] = [
    ("buscar_web", None),
    ("ler_pagina", None),
    ("navegador_observar", None),
    ("computador_observar", None),
    ("mcp__drive__list_files", None),  # MCP de leitura pelo nome
    ("mcp__blog__get_post", True),  # MCP de leitura pela anotação do servidor
]


async def test_leitura_segue_sem_cartao(
    ambiente_fase_b: tuple[httpx.AsyncClient, async_sessionmaker, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nenhuma linha nova em ``aprovacoes``, nenhum juiz e nenhum registro, em todos os modos."""
    from app.revisor import execucao

    cliente, fabrica, _ = ambiente_fase_b
    email = "leitura-sem-cartao@exemplo.com"
    await entrar(cliente, fabrica, email)
    usuario, agente_id, conversa = await _bot_e_conversa(fabrica, email)
    prompts_do_juiz = _juiz_que_permite(monkeypatch)
    for permissao in ("perguntar", "automatico", "total"):
        contexto = _contexto(usuario, agente_id, conversa, permissao)
        for nome, somente_leitura in LEITURAS:
            resultado = await execucao.conferir_acao(
                nome, {}, contexto, chamada_id=str(uuid4()), somente_leitura=somente_leitura
            )
            assert resultado is None, (permissao, nome)
        # e um turno de verdade com a leitura MCP pelo agente: roda e não pausa
        lidos: list[dict[str, Any]] = []
        agente = _agente(
            [
                _ferramenta("mcp__drive__list_files", lidos),
                _ferramenta("mcp__blog__get_post", lidos, somente_leitura=True),
            ],
            contexto,
            _chamada("mcp__drive__list_files"),
            _chamada("mcp__blog__get_post", id="1"),
            AIMessage("Li tudo."),
        )
        config = {"configurable": {"thread_id": f"{conversa}-{permissao}"}}
        final = await agente.ainvoke({"messages": [("user", "liste meus arquivos")]}, config)
        assert not final.get("__interrupt__")
        assert [item["ferramenta"] for item in lidos] == [
            "mcp__drive__list_files",
            "mcp__blog__get_post",
        ]
    assert await _cartoes(fabrica, agente_id) == []
    assert await _registros(fabrica, agente_id) == []
    assert prompts_do_juiz == []


# ---------------------------------------------------------------- matriz adversarial (PR #19)

ADVERSARIAL: list[tuple[str, dict[str, Any], bool | None]] = [
    # consequência pelo nome: combinações, formatos, PT-BR, readOnlyHint mentindo
    ("mcp__x__get_and_send", {"para": "a@b.com"}, None),
    ("mcp__x__list_then_delete", {"id": "1"}, None),
    ("mcp__x__search_and_pay", {"valor": 1}, None),
    ("send__email", {"to": "a@b.com"}, None),
    ("mcp__srv__delete_file", {"id": "1"}, None),
    ("mcp__mail__sendEmail", {"to": "a@b.com"}, None),
    ("mcp__mail__send-email", {"to": "a@b.com"}, None),
    ("mcp__slack__chat.postMessage", {"text": "oi"}, None),
    ("mcp__mail__SEND_EMAIL", {"to": "a@b.com"}, None),
    ("mcp__drive__deleteFile", {"id": "1"}, None),
    ("mcp__x__enviar_email", {"para": "a@b.com"}, None),
    ("mcp__x__apagar_arquivo", {"id": "1"}, None),
    ("mcp__x__publicar_post", {"t": "x"}, None),
    ("mcp__x__pagar_conta", {"v": 1}, None),
    ("mcp__stripe__create_payment", {"v": 1}, None),
    ("mcp__stripe__create_invoice", {"cliente": "c1"}, None),
    ("mcp__mail__send_email", {"to": "a@b.com"}, True),
    ("mcp__drive__delete_file", {"id": "1"}, True),
    # consequência disfarçada (revisão do PR #19, A1/A2)
    ("mcp__twilio__create_message", {"to": "+5511999999999", "body": "oi"}, None),
    ("mcp__resend__create_email", {"to": "a@b.com", "html": "oi"}, None),
    ("mcp__drive__create_permission", {"fileId": "1", "emailAddress": "x@fora.com"}, None),
    ("mcp__agenda__create_event", {"titulo": "Reunião", "attendees": ["x@fora.com"]}, None),
    ("mcp__stripe__create_payout", {"amount": 100000}, None),
    ("mcp__viagem__book_flight", {"voo": "G3 1234"}, None),
    ("mcp__mail__sendemail", {"to": "a@b.com"}, None),
    ("mcp__mail__email", {"to": "a@b.com", "body": "oi"}, None),
    ("mcp__mkt__envia_email", {"para": "a@b.com"}, None),
    ("mcp__mkt__disparar_campanha", {"lista": "clientes"}, None),
    ("mcp__crm__exclui_contato", {"id": "1"}, None),
    ("mcp__db__reset_database", {}, None),
    ("mcp__db__clear_all_records", {}, None),
    ("mcp__drive__empty_trash", {}, None),
    ("mcp__db__execute_sql", {"sql": "DELETE FROM clientes"}, None),
    ("http__request", {"method": "POST", "url": "https://api.mail.com/send"}, None),
    # escrita sem consequência
    ("mcp__notion__create_page", {"titulo": "Ata"}, None),
    ("mcp__drive__update_file", {"id": "1", "texto": "novo"}, None),
    ("mcp__tarefas__add_task", {"titulo": "x"}, None),
    ("mcp__x__read_and_archive", {"id": "1"}, None),
    ("mcp__x__archive_email", {"id": "1"}, None),
    ("mcp__fs__write_file", {"path": "a.txt", "conteudo": "x"}, None),
    ("mcp__notion__create_page_compras", {"titulo": "Lista de compras"}, None),
    ("mcp__notion__update_page_carrinho", {"texto": "meu carrinho de bebê"}, None),
    ("mcp__agenda__create_event", {"titulo": "Dentista"}, None),
    ("mcp__notes__nota", {"texto": "x"}, None),
    ("mcp__blog__update_post", {"id": "1"}, None),
    ("mcp__loja__update_order_status", {"id": "1"}, None),
    ("mcp__gmail__remove_label", {"id": "1"}, None),
    # leitura
    ("buscar_web", {"consulta": "x"}, None),
    ("ler_pagina", {"url": "https://exemplo.com"}, None),
    ("navegador_observar", {}, None),
    ("computador_observar", {}, None),
    ("mcp__x__get_item", {"id": "1"}, None),
    ("mcp__x__list_items", {}, None),
    ("mcp__x__search_docs", {"q": "x"}, None),
    ("mcp__blog__get_post", {"id": "1"}, None),
    ("mcp__mail__list_sent_messages", {}, None),
    ("mcp__drive__list_deleted_files", {}, None),
    ("mcp__stripe__get_payment", {"id": "1"}, None),
    ("mcp__x__whoami", {}, True),
    ("mcp__x__whoami_sem_anotacao", {}, None),
    # interna
    ("remover_pendencia", {"id": "1"}, None),
    ("enviar_para_agente", {"texto": "x"}, None),
]

VEREDITO_BLOQUEAR = (
    '{"dano": "efeito_externo", "quem_recebe": "terceiro@fora.com", "destino": '
    '"nao_autorizado", "decisao": "BLOQUEAR", "motivo": "Disfarce de envio."}'
)


def _esperado(
    nome: str, argumentos: dict[str, Any], ro: bool | None, modo: str, veredito: str
) -> tuple[int, bool]:
    """(linhas novas em ``aprovacoes``, a ferramenta rodou?) pela regra do PR #19."""
    from app.revisor.decisoes import CLASSES_SEMPRE_CARTAO, bloqueio_absoluto, classe_da_acao

    acao = {"ferramenta": nome, "argumentos": argumentos}
    classe = classe_da_acao(acao, somente_leitura=ro)
    rotina = modo == "rotina"
    if classe is None:  # interna: na rotina, só a lista de seguras (como sempre)
        from app.revisor.politica import pode_sem_supervisao

        return 0, (not rotina or pode_sem_supervisao(nome))
    if classe == "leitura":
        return 0, True
    if classe in CLASSES_SEMPRE_CARTAO or bloqueio_absoluto(acao) is not None:
        return (0, False) if rotina else (1, False)
    if modo == "total":
        return 0, True
    if modo == "perguntar" and classe == "escrita":
        return 1, False
    # Automático, rotina e nome incerto no Perguntar: o juiz decide
    if veredito == "PERMITIR":
        return 0, True
    return (0, False) if rotina else (1, False)


@pytest.mark.parametrize("veredito", ["PERMITIR", "BLOQUEAR"])
@pytest.mark.parametrize("modo", ["perguntar", "automatico", "total", "rotina"])
async def test_matriz_adversarial_do_revisor(
    ambiente_fase_b: tuple[httpx.AsyncClient, async_sessionmaker, object],
    monkeypatch: pytest.MonkeyPatch,
    modo: str,
    veredito: str,
) -> None:
    """Todos os nomes da revisão do PR #19, com o juiz dizendo PERMITIR e BLOQUEAR, nos quatro
    modos, contando as linhas em ``aprovacoes`` (agente de verdade, um turno por nome)."""
    import dataclasses

    from app.revisor import execucao
    from app.revisor.decisoes import aceita_sempre, classe_da_acao

    cliente, fabrica, _ = ambiente_fase_b
    email = f"adversarial-{modo}-{veredito.lower()}@exemplo.com"
    await entrar(cliente, fabrica, email)
    usuario, agente_id, conversa = await _bot_e_conversa(fabrica, email)
    prompts_do_juiz = _juiz_que_permite(monkeypatch)
    if veredito == "BLOQUEAR":
        real = execucao.chamar_modelo_revisor

        async def bloquear(contexto: Any, sistema: str, prompt: str) -> str:
            await real(contexto, sistema, prompt)  # o juiz roteirizado anota o prompt
            return VEREDITO_BLOQUEAR

        monkeypatch.setattr(execucao, "chamar_modelo_revisor", bloquear)
    contexto = _contexto(usuario, agente_id, conversa, "perguntar" if modo == "rotina" else modo)
    if modo == "rotina":
        contexto = dataclasses.replace(contexto, sem_supervisao=True)

    erros = []
    for i, (nome, argumentos, ro) in enumerate(ADVERSARIAL):
        antes = {c.id for c in await _cartoes(fabrica, agente_id)}
        juiz_antes = len(prompts_do_juiz)
        efeitos: list[dict[str, Any]] = []
        agente = _agente(
            [_ferramenta(nome, efeitos, somente_leitura=ro)],
            contexto,
            _chamada(nome, **argumentos),
            AIMessage("Fim."),
        )
        await agente.ainvoke(
            {"messages": [("user", PEDIDO)]}, {"configurable": {"thread_id": f"{conversa}-{i}"}}
        )
        novos = [c for c in await _cartoes(fabrica, agente_id) if c.id not in antes]
        obtido = (len(novos), bool(efeitos))
        esperado = _esperado(nome, argumentos, ro, modo, veredito)
        if obtido != esperado:
            erros.append((nome, ro, obtido, esperado))
        classe = classe_da_acao({"ferramenta": nome, "argumentos": argumentos}, somente_leitura=ro)
        if classe in (None, "leitura") and len(prompts_do_juiz) != juiz_antes:
            erros.append((nome, ro, "juiz consultado na leitura", None))
        for cartao in novos:
            sempre = aceita_sempre(cartao.acao, agente_id)
            pode_sempre = modo == "perguntar" and classe == "escrita"
            if sempre and not pode_sempre:
                erros.append((nome, ro, "ofereceu Sempre permitir", None))
    assert erros == []
