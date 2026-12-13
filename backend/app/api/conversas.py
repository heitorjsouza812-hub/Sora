"""Rotas de conversas e mensagens; especificação §2."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.banco import obter_sessao
from app.core.config import obter_configuracao
from app.core.contas import tem_provedor_validado
from app.core.dependencias import obter_redis, usuario_atual
from app.eventos.streams import publicar_evento
from app.eventos.tipos import (
    ConversaAtualizada,
    MensagemDelta,
    MensagemFim,
    MensagemInicio,
    RoteamentoEvento,
)
from app.llm.custo import gravar_chamada
from app.llm.provedores import ConfigProvedor
from app.modelos.enumeracoes import (
    AutorMensagem,
    Nivel,
    TipoAgente,
    TipoConversa,
    TipoProvedor,
)
from app.modelos.esquemas import (
    AjusteEntrada,
    AprovacaoVersaoEntrada,
    AvaliacaoEntrada,
    ConversaCriacao,
    ConversaSaida,
    MensagemAceita,
    MensagemAgoraAceita,
    MensagemAgoraCriacao,
    MensagemCriacao,
    MensagemEdicao,
    MensagemSaida,
    RenomearConversaEntrada,
)
from app.modelos.tabelas import Agente, Cadeia, Conector, Conversa, Entrega, Mensagem, Roteamento
from app.preferencias_conversa import (
    ErroPreferencia,
    PreferenciaAtualizacao,
    PreferenciaSaida,
    aplicar_mudancas,
    escolha_efetiva,
    gravar_da_conversa,
)
from app.preferencias_conversa import alvo_do_usuario as _alvo_da_preferencia
from app.preferencias_conversa import saida as _saida_da_preferencia
from app.repositorios import conversas as repositorio
from app.seletor.repositorio import config_do_provedor, contexto_do_usuario
from app.seletor.tipos import Capacidade, ModeloCandidato, ProvedorSeletor
from app.sistema1.esquemas import ModoTriagem
from app.sistema1.triagem import AgenteIndividualResumo, ContextoTriagem, triar

PROVEDOR_FALSO_ID = UUID(int=0)

roteador = APIRouter(prefix="/conversas", tags=["conversas"])

Sessao = Annotated[AsyncSession, Depends(obter_sessao, scope="function")]
RedisDep = Annotated[Redis, Depends(obter_redis)]
Usuario = Annotated[UUID, Depends(usuario_atual)]


async def usuario_com_modelo(usuario_id: Usuario, sessao: Sessao) -> UUID:
    """No desenvolvimento, o modelo falso substitui uma API conectada sem criar segredo fake."""
    if obter_configuracao().sora_modelo_falso:
        return usuario_id
    if not await tem_provedor_validado(sessao, usuario_id):
        raise HTTPException(
            status.HTTP_412_PRECONDITION_FAILED,
            "Conecte uma API de modelos antes de fazer pedidos.",
        )
    return usuario_id


UsuarioComProvedor = Annotated[UUID, Depends(usuario_com_modelo)]


def obter_fila(redis: RedisDep) -> ArqRedis:
    """Adapta o pool Redis da API ao cliente ARQ, sem abrir outra conexão."""
    return ArqRedis(redis.connection_pool)


Fila = Annotated[ArqRedis, Depends(obter_fila)]


def _nao_encontrada() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Conversa não encontrada.")


async def _conferir_entrada(
    sessao: AsyncSession, usuario_id: UUID, texto: str, anexos: list[UUID]
) -> None:
    if not texto.strip() and not anexos:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Escreva uma mensagem.")
    if not await repositorio.conferir_anexos(sessao, usuario_id, anexos):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Anexo não encontrado.")


async def _contexto_triagem(
    sessao: AsyncSession, usuario_id: UUID, conversa_id: UUID
) -> ContextoTriagem:
    agentes = list(
        (
            await sessao.scalars(
                select(Agente).where(
                    Agente.usuario_id == usuario_id,
                    Agente.tipo == TipoAgente.INDIVIDUAL,
                    Agente.apagado_em.is_(None),
                )
            )
        ).all()
    )
    conectores = list(
        (
            await sessao.scalars(
                select(Conector.nome).where(
                    Conector.usuario_id == usuario_id,
                    Conector.ativo.is_(True),
                )
            )
        ).all()
    )
    ultimas = list(
        (
            await sessao.scalars(
                select(Mensagem.conteudo)
                .where(Mensagem.conversa_id == conversa_id, Mensagem.visivel.is_(True))
                .order_by(Mensagem.criada_em.desc())
                .limit(10)
            )
        ).all()
    )
    return ContextoTriagem(
        agentes_individuais=[
            AgenteIndividualResumo(id=str(a.id), nome=a.nome, funcao=a.funcao) for a in agentes
        ],
        conectores=conectores,
        ultimas_mensagens=list(reversed(ultimas)),
    )


registro = logging.getLogger(__name__)

PRAZO_TRIAGEM_S = 15.0
"""A triagem roda dentro do POST; provedor mudo não pode segurar a requisição (proxies cortam em
60 s). Estourou o prazo, cai no mesmo caminho do erro de provedor."""

MENSAGEM_FALHA_DO_PROVEDOR = (
    "Não consegui falar com o seu modelo de IA agora. Veja a chave e o limite do provedor em "
    "Configurações → Modelos de IA e envie o pedido de novo. Sua mensagem foi guardada."
)


def _texto_da_falha_da_triagem(erro: BaseException) -> str:
    """Limite, cota, chave recusada e provedor fora do ar têm cada um o seu texto."""
    from app.llm.limite import mensagem_da_falha_do_provedor

    especifica = mensagem_da_falha_do_provedor(erro, "")
    if not especifica:
        return MENSAGEM_FALHA_DO_PROVEDOR
    return f"{especifica} Sua mensagem foi guardada; envie o pedido de novo depois."


async def _publicar_primeira_resposta(
    redis: Redis,
    sessao: AsyncSession,
    *,
    usuario_id: UUID,
    conversa_id: UUID,
    texto: str,
    agente_id: UUID,
) -> None:
    conversa = await repositorio.obter(sessao, usuario_id, conversa_id)
    if conversa is None:
        return
    mensagem = await repositorio.criar_mensagem(
        sessao,
        conversa=conversa,
        texto=texto,
        anexos=[],
        agente_id=agente_id,
        autor=AutorMensagem.SORA,
    )
    await sessao.commit()
    await publicar_evento(
        redis,
        MensagemInicio(mensagem_id=mensagem.id, autor=AutorMensagem.SORA, agente_id=agente_id),
        conversa_id,
        usuario_id,
    )
    if texto:
        await publicar_evento(
            redis,
            MensagemDelta(mensagem_id=mensagem.id, texto=texto),
            conversa_id,
            usuario_id,
        )
    await publicar_evento(
        redis,
        MensagemFim(mensagem_id=mensagem.id),
        conversa_id,
        usuario_id,
    )


async def _encaminhar(
    sessao: AsyncSession,
    redis: Redis,
    fila: ArqRedis,
    *,
    usuario_id: UUID,
    conversa: Conversa,
    mensagem: Mensagem,
    agente: Agente,
) -> None:
    """Faz a triagem na requisição, confirma o banco e só então enfileira."""
    if agente.tipo == TipoAgente.INDIVIDUAL:
        await sessao.commit()
        await fila.enqueue_job(
            "responder_direto", str(mensagem.id), _job_id=f"responder:{mensagem.id}"
        )
        return

    seletor = await contexto_do_usuario(sessao, usuario_id, conversa_privada=conversa.privada)
    escolha = await escolha_efetiva(
        sessao, usuario_id, conversa_id=conversa.id, agente_id=agente.id
    )
    if escolha.modelo_fixo:
        # A triagem também respeita o modelo fixo; entra como apto ao JSON, que lê texto.
        fixo = [
            m.model_copy(
                update={
                    "capacidades": m.capacidades | {Capacidade.JSON},
                    "somente_se_escolhido": False,
                }
            )
            for m in seletor.modelos
            if m.provedor.id == escolha.provedor_id and m.modelo == escolha.modelo and m.ativo
        ]
        seletor = seletor.model_copy(update={"modelos": fixo})
    configs: dict[str, ConfigProvedor]
    if obter_configuracao().sora_modelo_falso and not seletor.modelos:
        provedor_falso = ProvedorSeletor(id=PROVEDOR_FALSO_ID, tipo=TipoProvedor.OLLAMA)
        seletor.modelos.append(
            ModeloCandidato(
                modelo="sora/falso",
                provedor=provedor_falso,
                nivel=Nivel.N1,
                capacidades=frozenset(
                    {
                        Capacidade.JSON,
                        Capacidade.FERRAMENTAS,
                        Capacidade.VISAO,
                        Capacidade.IMAGEM,
                    }
                ),
                contexto=1_000_000,
                preco_entrada=0,
                preco_saida=0,
            )
        )
        configs = {
            str(provedor_falso.id): ConfigProvedor(
                provedor_id=provedor_falso.id, tipo=provedor_falso.tipo
            )
        }
    else:
        configs = {
            str(provedor_id): await config_do_provedor(sessao, usuario_id, provedor_id)
            for provedor_id in {m.provedor.id for m in seletor.modelos}
        }
    contexto = await _contexto_triagem(sessao, usuario_id, conversa.id)
    contexto.tem_modelo_de_imagem = any("imagem" in m.capacidades for m in seletor.modelos)
    fabrica = None
    if escolha.raciocinio != "auto":
        from app.llm.fabrica import criar_chat_model
        from app.llm.raciocinio import nivel_mais_proximo
        from app.sistema1.triagem import MAX_TOKENS_TRIAGEM

        def fabrica(candidato, config):
            return criar_chat_model(
                candidato.modelo,
                config,
                papel="sistema1",
                max_tokens=MAX_TOKENS_TRIAGEM,
                timeout_s=PRAZO_TRIAGEM_S,
                raciocinio=nivel_mais_proximo(candidato.modelo, escolha.raciocinio),
            )

    try:
        resultado = await asyncio.wait_for(
            triar(
                mensagem.conteudo,
                contexto,
                seletor,
                configs,
                **({"fabrica_de_chat": fabrica} if fabrica is not None else {}),
            ),
            PRAZO_TRIAGEM_S,
        )
    except Exception as erro:
        # Provedor fora do ar, chave inválida, limite estourado ou resposta ilegível: o texto
        # do usuário não se perde. A conversa é criada e a Sora explica o que houve.
        registro.warning("triagem falhou (%s): %s", type(erro).__name__, str(erro)[:200])
        await sessao.commit()
        from app.sistema1.atalhos_equipe import intencao_de_equipe

        if intencao_de_equipe(mensagem.conteudo) is not None:
            # Pedido de bot ou de grupo: o cartão sai mesmo sem a triagem (a Sora, ou a rede de
            # segurança do worker, prepara o rascunho ou a proposta; nada nasce sem o aceite).
            await fila.enqueue_job(
                "responder_direto", str(mensagem.id), _job_id=f"responder:{mensagem.id}"
            )
            return
        texto_falha = _texto_da_falha_da_triagem(erro)
        if escolha.modelo_fixo:
            from app.preferencias_conversa import texto_da_falha_do_escolhido

            texto_falha = (
                texto_da_falha_do_escolhido(escolha.modelo or "", erro)
                + " Sua mensagem foi guardada."
            )
        await _publicar_primeira_resposta(
            redis,
            sessao,
            usuario_id=usuario_id,
            conversa_id=conversa.id,
            texto=texto_falha,
            agente_id=agente.id,
        )
        return
    sessao.add(
        Roteamento(
            mensagem_id=mensagem.id,
            saida=resultado.saida.model_dump(mode="json"),
            modelo=resultado.modelo,
            confianca=resultado.saida.confianca,
            escalou=resultado.escalou,
            latencia_ms=resultado.latencia_ms,
        )
    )
    for chamada in resultado.chamadas:
        if chamada.provedor_id == PROVEDOR_FALSO_ID:
            continue  # o modelo falso não tem linha em `provedores` nem custa nada
        await gravar_chamada(sessao, usuario_id, chamada)

    candidato = next((m for m in seletor.modelos if m.provedor.id == resultado.provedor_id), None)
    if candidato is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Modelo de triagem indisponível.")
    await sessao.flush()
    await sessao.commit()
    await publicar_evento(
        redis,
        RoteamentoEvento(
            modo="cadeia" if resultado.saida.modo == ModoTriagem.CADEIA else "direto",
            dificuldade=resultado.saida.dificuldade,
            especialistas=[e.value for e in resultado.saida.especialistas],
            nivel=Nivel(f"N{resultado.saida.dificuldade}"),
            provedor=candidato.provedor.tipo,
            modelo=resultado.modelo,
        ),
        conversa.id,
        usuario_id,
    )
    if resultado.saida.modo == ModoTriagem.CADEIA:
        # Só a cadeia precisa do aviso de que o trabalho começou; no modo direto a própria
        # resposta chega logo em seguida, e o aviso viraria uma segunda bolha (Vitral-9).
        await _publicar_primeira_resposta(
            redis,
            sessao,
            usuario_id=usuario_id,
            conversa_id=conversa.id,
            texto=resultado.saida.primeira_resposta,
            agente_id=agente.id,
        )

    if resultado.saida.modo == ModoTriagem.CADEIA:
        versao = (
            await sessao.scalar(
                select(func.coalesce(func.max(Cadeia.versao), 0)).where(
                    Cadeia.conversa_id == conversa.id
                )
            )
        ) + 1
        cadeia = Cadeia(
            usuario_id=usuario_id,
            conversa_id=conversa.id,
            pedido_id=mensagem.id,
            orcamento_tokens=200_000,
            versao=versao,
        )
        conversa.tipo = TipoConversa.PROJETO
        sessao.add(cadeia)
        await sessao.flush()
        await sessao.commit()
        await fila.enqueue_job("planejar_cadeia", str(cadeia.id), _job_id=f"planejar:{cadeia.id}")
    else:
        await fila.enqueue_job(
            "responder_direto", str(mensagem.id), _job_id=f"responder:{mensagem.id}"
        )


@roteador.get("")
async def listar_conversas(usuario_id: Usuario, sessao: Sessao) -> list[ConversaSaida]:
    return [ConversaSaida.model_validate(c) for c in await repositorio.listar(sessao, usuario_id)]


@roteador.post("", status_code=status.HTTP_201_CREATED)
async def criar_conversa(
    dados: ConversaCriacao,
    usuario_id: UsuarioComProvedor,
    sessao: Sessao,
    redis: RedisDep,
    fila: Fila,
) -> ConversaSaida:
    await _conferir_entrada(sessao, usuario_id, dados.texto, dados.anexos)
    agente = await repositorio.obter_agente(sessao, usuario_id, dados.agente_id)
    if agente is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bot não encontrado.")
    conversa, mensagem = await repositorio.criar(
        sessao,
        usuario_id=usuario_id,
        agente=agente,
        texto=dados.texto,
        anexos=dados.anexos,
    )
    conversa.titulo = dados.texto.strip()[:120] or None
    await _encaminhar(
        sessao,
        redis,
        fila,
        usuario_id=usuario_id,
        conversa=conversa,
        mensagem=mensagem,
        agente=agente,
    )
    return ConversaSaida.model_validate(conversa)


@roteador.patch("/{conversa_id}")
async def renomear_conversa(
    conversa_id: UUID, dados: RenomearConversaEntrada, usuario_id: Usuario, sessao: Sessao
) -> ConversaSaida:
    conversa = await repositorio.renomear(sessao, usuario_id, conversa_id, dados.titulo)
    if conversa is None:
        raise _nao_encontrada()
    return ConversaSaida.model_validate(conversa)


@roteador.delete("/{conversa_id}", status_code=status.HTTP_204_NO_CONTENT)
async def apagar_conversa(
    conversa_id: UUID,
    usuario_id: Usuario,
    sessao: Sessao,
    redis: RedisDep,
    manter_agentes: bool = False,
) -> None:
    from app.atencao import encerrar_pendentes, publicar_encerrados

    conversa = await repositorio.obter(sessao, usuario_id, conversa_id)
    if conversa is None:
        raise _nao_encontrada()
    dono = conversa.agente_id
    # Pedidos "Precisa de você" da conversa fecham junto (as perguntas o repositório apaga).
    afetados = await encerrar_pendentes(sessao, usuario_id, conversa_id=conversa_id)
    if not await repositorio.apagar(sessao, usuario_id, conversa_id, manter_agentes=manter_agentes):
        raise _nao_encontrada()
    await sessao.commit()
    await publicar_encerrados(redis, sessao, usuario_id, afetados | {(dono, None)})


# ---------- seletor do campo de mensagem (Âncora-9) ----------


@roteador.get("/{conversa_id}/preferencias")
async def obter_preferencias(
    conversa_id: UUID, usuario_id: Usuario, sessao: Sessao
) -> PreferenciaSaida:
    """Modelo, raciocínio e permissão desta conversa (Sora, bot 1:1) ou grupo (id do grupo).

    Sem escolha gravada, devolve o padrão do bot (``origem: "bot"``) ou o automático."""
    alvo = await _alvo_da_preferencia(sessao, usuario_id, conversa_id)
    if alvo is None:
        raise _nao_encontrada()
    tipo, agente = alvo
    escolha = await escolha_efetiva(
        sessao, usuario_id, conversa_id=conversa_id, agente_id=agente.id if agente else None
    )
    return _saida_da_preferencia(escolha, tipo)


@roteador.patch("/{conversa_id}/preferencias")
async def atualizar_preferencias(
    conversa_id: UUID, dados: PreferenciaAtualizacao, usuario_id: Usuario, sessao: Sessao
) -> PreferenciaSaida:
    """Grava a escolha desta conversa ou grupo (PATCH parcial). A primeira gravação parte do que
    valia (padrão do bot ou automático). Escolha inválida = 422 em PT-BR; ``total`` exige
    ``confirmar_total: true``."""
    alvo = await _alvo_da_preferencia(sessao, usuario_id, conversa_id)
    if alvo is None:
        raise _nao_encontrada()
    tipo, agente = alvo
    atual = await escolha_efetiva(
        sessao, usuario_id, conversa_id=conversa_id, agente_id=agente.id if agente else None
    )
    try:
        nova = await aplicar_mudancas(sessao, usuario_id, atual, dados)
    except ErroPreferencia as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(erro)) from erro
    gravada = await gravar_da_conversa(sessao, usuario_id, conversa_id, tipo, nova)
    await sessao.commit()
    return _saida_da_preferencia(gravada, tipo)


@roteador.get("/{conversa_id}/mensagens")
async def listar_mensagens(
    conversa_id: UUID,
    usuario_id: Usuario,
    sessao: Sessao,
    antes: datetime | None = None,
    limite: int = 50,
) -> list[MensagemSaida]:
    if not 1 <= limite <= 100:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Limite deve ficar entre 1 e 100."
        )
    mensagens = await repositorio.listar_mensagens(
        sessao, usuario_id, conversa_id, antes=antes, limite=limite
    )
    if mensagens is None:
        raise _nao_encontrada()
    return [MensagemSaida.model_validate(m) for m in mensagens]


@roteador.post("/{conversa_id}/mensagens", status_code=status.HTTP_202_ACCEPTED)
async def enviar_mensagem(
    conversa_id: UUID,
    dados: MensagemCriacao,
    usuario_id: UsuarioComProvedor,
    sessao: Sessao,
    redis: RedisDep,
    fila: Fila,
) -> MensagemAceita:
    await _conferir_entrada(sessao, usuario_id, dados.texto, dados.anexos)
    conversa = await repositorio.obter(sessao, usuario_id, conversa_id)
    if conversa is None:
        raise _nao_encontrada()
    agente = await repositorio.obter_agente(sessao, usuario_id, conversa.agente_id)
    if agente is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "O agente desta conversa não está disponível."
        )
    if dados.para_agente_id is not None:
        especialista = await repositorio.obter_agente(sessao, usuario_id, dados.para_agente_id)
        if especialista is None or especialista.tipo != TipoAgente.ESPECIALISTA:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Especialista não encontrado.")
        etapa = await repositorio.etapa_ativa_do_agente(
            sessao, usuario_id, conversa_id, dados.para_agente_id
        )
        if etapa is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Esse especialista não tem uma etapa ativa nesta conversa.",
            )
    mensagem = await repositorio.criar_mensagem(
        sessao,
        conversa=conversa,
        texto=dados.texto,
        anexos=dados.anexos,
        agente_id=dados.para_agente_id,
    )
    if dados.para_agente_id is not None:
        await sessao.commit()
        await fila.enqueue_job(
            "executar_etapa",
            str(etapa.id),
            {
                "tipo": "mensagem_usuario",
                "texto": dados.texto,
                "anexos": [str(anexo) for anexo in dados.anexos],
            },
            _job_id=f"retomar:{mensagem.id}",
        )
        return MensagemAceita(mensagem_id=mensagem.id)
    await _encaminhar(
        sessao,
        redis,
        fila,
        usuario_id=usuario_id,
        conversa=conversa,
        mensagem=mensagem,
        agente=agente,
    )
    return MensagemAceita(mensagem_id=mensagem.id)


@roteador.post("/{conversa_id}/mensagens/agora", status_code=status.HTTP_202_ACCEPTED)
async def mandar_agora(
    conversa_id: UUID,
    dados: MensagemAgoraCriacao,
    usuario_id: UsuarioComProvedor,
    sessao: Sessao,
    redis: RedisDep,
    fila: Fila,
) -> MensagemAgoraAceita:
    """ "Mandar agora": a mensagem entra na resposta que está rodando (antes da próxima chamada ao
    modelo). Sem resposta rodando, segue pelo caminho normal: nada se perde."""
    from app.ferramentas.ambiente import entregar_no_turno

    await _conferir_entrada(sessao, usuario_id, dados.texto, [])
    conversa = await repositorio.obter(sessao, usuario_id, conversa_id)
    if conversa is None:
        raise _nao_encontrada()
    agente = await repositorio.obter_agente(sessao, usuario_id, conversa.agente_id)
    if agente is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "O agente desta conversa não está disponível."
        )
    mensagem = await repositorio.criar_mensagem(
        sessao, conversa=conversa, texto=dados.texto, anexos=[], agente_id=None
    )
    await sessao.commit()
    if await entregar_no_turno(conversa.id, mensagem.id, dados.texto, redis=redis):
        return MensagemAgoraAceita(mensagem_id=mensagem.id, no_turno=True)
    await _encaminhar(
        sessao,
        redis,
        fila,
        usuario_id=usuario_id,
        conversa=conversa,
        mensagem=mensagem,
        agente=agente,
    )
    return MensagemAgoraAceita(mensagem_id=mensagem.id, no_turno=False)


async def aprovar_versao(
    conversa_id: UUID,
    dados: AprovacaoVersaoEntrada,
    usuario_id: Usuario,
    sessao: Sessao,
    redis: RedisDep,
) -> None:
    conversa = await repositorio.obter(sessao, usuario_id, conversa_id)
    if conversa is None:
        raise _nao_encontrada()
    existe = await sessao.scalar(
        select(Entrega.id).where(
            Entrega.usuario_id == usuario_id,
            Entrega.conversa_id == conversa_id,
            Entrega.versao == dados.versao,
        )
    )
    if existe is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Versão não encontrada.")
    conversa.aprovada_versao = dados.versao
    await sessao.commit()
    await publicar_evento(
        redis,
        ConversaAtualizada(
            conversa_id=conversa.id,
            titulo=conversa.titulo,
            tipo=conversa.tipo,
            aprovada_versao=conversa.aprovada_versao,
        ),
        conversa.id,
        usuario_id,
    )


@roteador.post("/{conversa_id}/ajuste", status_code=status.HTTP_202_ACCEPTED)
async def pedir_ajuste(
    conversa_id: UUID,
    dados: AjusteEntrada,
    usuario_id: UsuarioComProvedor,
    sessao: Sessao,
    fila: Fila,
) -> None:
    conversa = await repositorio.obter(sessao, usuario_id, conversa_id)
    if conversa is None:
        raise _nao_encontrada()
    if not dados.texto.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Descreva o ajuste.")
    if dados.agente_id is not None:
        agente = await repositorio.obter_agente(sessao, usuario_id, dados.agente_id)
        if agente is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Bot não encontrado.")
    await sessao.commit()
    await fila.enqueue_job(
        "ajustar",
        str(conversa_id),
        dados.texto,
        str(dados.agente_id) if dados.agente_id else None,
        _job_id=f"ajustar:{conversa_id}:{uuid4().hex}",
    )


@roteador.post("/{conversa_id}/parar", status_code=202)
async def parar_conversa(
    conversa_id: UUID, usuario_id: Usuario, sessao: Sessao, redis: RedisDep
) -> None:
    cadeias = await _pedir_parada(conversa_id, usuario_id, sessao, redis)
    await sessao.commit()
    await _publicar_parada(cadeias, redis, usuario_id)


async def _pedir_parada(conversa_id, usuario_id, sessao, redis):
    """Para o último pedido da conversa: nada dele roda depois disto.

    A ordem das travas é a mesma da decisão do cartão (``api/aprovacoes.py``): primeiro a linha
    do pedido, depois os cartões. Quem decide um cartão deste pedido espera o Parar terminar (e
    recebe 409) ou termina antes (e o worker, que relê o pedido com a mesma trava antes de
    retomar, não executa nada). Pedido ``interrompida``, cadeias canceladas e cartões expirados
    saem na mesma transação; o sinal do Redis para o turno em andamento sai depois do commit.
    """
    from app.agentes.middleware.conversa import chave_parar
    from app.orquestrador.cadeia import chave_de_cancelamento
    from app.repositorios.cadeias import STATUS_FINAIS, cancelar

    conversa = await repositorio.obter(sessao, usuario_id, conversa_id)
    if conversa is None:
        raise _nao_encontrada()
    pedido = await sessao.scalar(
        select(Mensagem)
        .where(
            Mensagem.conversa_id == conversa_id,
            Mensagem.autor == AutorMensagem.USUARIO,
            Mensagem.visivel.is_(True),
        )
        .order_by(Mensagem.criada_em.desc(), Mensagem.id.desc())
        .limit(1)
        .with_for_update()
    )
    if pedido is not None:
        pedido.estado = "interrompida"
    cadeias = (
        await sessao.scalars(
            select(Cadeia).where(
                Cadeia.conversa_id == conversa_id, Cadeia.status.not_in(STATUS_FINAIS)
            )
        )
    ).all()
    for cadeia in cadeias:
        await cancelar(sessao, usuario_id, cadeia.id)
        await redis.set(chave_de_cancelamento(cadeia.id), "1", ex=86400)
    from datetime import UTC, datetime

    from app.atencao import publicar_estado_atencao
    from app.eventos.tipos import AprovacaoResolvida
    from app.modelos.enumeracoes import StatusAprovacao
    from app.modelos.tabelas import Pergunta

    ids = [c.id for c in cadeias]
    cartoes = await _cartoes_pendentes_da_parada(sessao, usuario_id, conversa_id, pedido, ids)
    for cartao in cartoes:
        cartao.status = StatusAprovacao.EXPIRADA
        cartao.decidida_em = datetime.now(UTC)
    if ids:
        perguntas = (
            await sessao.scalars(
                select(Pergunta).where(
                    Pergunta.cadeia_id.in_(ids), Pergunta.respondida_em.is_(None)
                )
            )
        ).all()
        for pergunta in perguntas:
            pergunta.respondida_em = datetime.now(UTC)
            pergunta.resposta = "parar"
    await sessao.commit()
    # Sinal só depois do commit: o turno em andamento lê a base do sinal e logo depois o pedido
    # (``MiddlewareConversa._vigiar``). Ou ele vê o sinal mudar, ou já lê ``interrompida``.
    await redis.incr(chave_parar(conversa_id))
    for cartao in cartoes:
        await publicar_evento(
            redis,
            AprovacaoResolvida(aprovacao_id=cartao.id, status=cartao.status),
            conversa_id,
            usuario_id,
        )
    for agente_id, grupo_id in {(c.agente_id, c.grupo_id) for c in cartoes}:
        await publicar_estado_atencao(
            redis, sessao, usuario_id, agente_id=agente_id, grupo_id=grupo_id
        )
    return cadeias


async def _cartoes_pendentes_da_parada(sessao, usuario_id, conversa_id, pedido, cadeia_ids):
    """Cartões "Precisa de você" que o Parar fecha, travados depois do pedido.

    - os das etapas das cadeias canceladas agora;
    - os do pedido parado (Sora ou bot, sem etapa): o pedido de cada cartão vem da pausa gravada
      no checkpoint (``pedidos_dos_cartoes``). Cartão de outro pedido da mesma conversa não é
      tocado: ele continua valendo e "Permitir" retoma aquele pedido. Cartão cuja pausa ainda
      não foi gravada (o turno acabou de abri-lo) conta como do pedido parado se é desta conversa
      e veio depois dele.

    Só do usuário dono; um cartão já decidido não volta (Parar repetido não muda nada).
    """
    from sqlalchemy import and_, false, or_

    from app.agentes.checkpointer import pedidos_dos_cartoes
    from app.modelos.enumeracoes import StatusAprovacao
    from app.modelos.tabelas import Aprovacao, Etapa

    filtros = []
    if cadeia_ids:
        filtros.append(
            Aprovacao.etapa_id.in_(select(Etapa.id).where(Etapa.cadeia_id.in_(cadeia_ids)))
        )
    if pedido is not None:
        donos = await pedidos_dos_cartoes(sessao, conversa_id)
        deste = [cartao for cartao, dono in donos.items() if dono == pedido.id]
        de_outros = [cartao for cartao, dono in donos.items() if dono != pedido.id]
        filtros.append(
            and_(
                Aprovacao.etapa_id.is_(None),
                Aprovacao.acao["conversa_id"].astext == str(conversa_id),
                or_(
                    Aprovacao.id.in_(deste),
                    and_(
                        Aprovacao.id.not_in(de_outros),
                        Aprovacao.criado_em >= pedido.criada_em,
                    ),
                ),
            )
        )
    return list(
        (
            await sessao.scalars(
                select(Aprovacao)
                .where(
                    Aprovacao.usuario_id == usuario_id,
                    Aprovacao.status == StatusAprovacao.PENDENTE,
                    or_(false(), *filtros),
                )
                .order_by(Aprovacao.criado_em, Aprovacao.id)
                .with_for_update()
            )
        ).all()
    )


async def _publicar_parada(cadeias, redis, usuario_id):
    from app.eventos.tipos import CadeiaAtualizada

    for cadeia in cadeias:
        await publicar_evento(
            redis,
            CadeiaAtualizada(
                cadeia_id=cadeia.id,
                status=cadeia.status,
                tokens_usados=cadeia.tokens_usados,
                custo_usd=float(cadeia.custo_usd),
            ),
            cadeia.conversa_id,
            usuario_id,
        )


async def _mensagem_do_dono(sessao, usuario_id, conversa_id, mensagem_id):
    conversa = await sessao.scalar(
        select(Conversa)
        .where(Conversa.id == conversa_id, Conversa.usuario_id == usuario_id)
        .with_for_update()
    )
    if conversa is None:
        raise _nao_encontrada()
    mensagem = await sessao.scalar(
        select(Mensagem).where(
            Mensagem.id == mensagem_id,
            Mensagem.conversa_id == conversa_id,
            Mensagem.visivel.is_(True),
        )
    )
    if mensagem is None:
        raise HTTPException(404, "Mensagem não encontrada.")
    return conversa, mensagem


@roteador.put("/{conversa_id}/mensagens/{mensagem_id}/avaliacao")
async def avaliar_mensagem(
    conversa_id: UUID,
    mensagem_id: UUID,
    dados: AvaliacaoEntrada,
    usuario_id: Usuario,
    sessao: Sessao,
) -> MensagemSaida:
    _, mensagem = await _mensagem_do_dono(sessao, usuario_id, conversa_id, mensagem_id)
    if mensagem.autor == AutorMensagem.USUARIO:
        raise HTTPException(409, "Avalie uma resposta da Sora ou do bot.")
    mensagem.avaliacao = dados.valor
    await sessao.commit()
    return MensagemSaida.model_validate(mensagem)


async def _regenerar(sessao, redis, fila, usuario_id, conversa_id, mensagem_id, texto=None):
    conversa, alvo = await _mensagem_do_dono(sessao, usuario_id, conversa_id, mensagem_id)
    mensagens = list(
        (
            await sessao.scalars(
                select(Mensagem)
                .where(Mensagem.conversa_id == conversa_id, Mensagem.visivel.is_(True))
                .order_by(Mensagem.criada_em, Mensagem.id)
            )
        ).all()
    )
    perguntas = [m for m in mensagens if m.autor == AutorMensagem.USUARIO]
    if not perguntas:
        raise HTTPException(409, "Não há pergunta para refazer.")
    pedido = perguntas[-1]
    if texto is not None:
        if alvo.id != pedido.id or not texto.strip():
            raise HTTPException(409, "Só é possível editar a última pergunta.")
    elif alvo.id != mensagens[-1].id or alvo.autor == AutorMensagem.USUARIO:
        raise HTTPException(409, "Só é possível refazer a última resposta.")
    agente = await repositorio.obter_agente(sessao, usuario_id, conversa.agente_id)
    if agente is None:
        raise HTTPException(409, "O bot não está disponível.")
    cadeias = await _pedir_parada(conversa_id, usuario_id, sessao, redis)
    # Oculta a versão anterior sem quebrar referências de auditoria e de cadeias.
    for mensagem in mensagens[mensagens.index(pedido) :]:
        mensagem.visivel = False
    nova = await repositorio.criar_mensagem(
        sessao,
        conversa=conversa,
        texto=texto if texto is not None else pedido.conteudo,
        anexos=[UUID(a) for a in pedido.anexos],
    )
    await sessao.commit()
    await _publicar_parada(cadeias, redis, usuario_id)
    await _encaminhar(
        sessao, redis, fila, usuario_id=usuario_id, conversa=conversa, mensagem=nova, agente=agente
    )
    return MensagemAceita(mensagem_id=nova.id)


@roteador.post("/{conversa_id}/mensagens/{mensagem_id}/refazer", status_code=202)
async def refazer_mensagem(
    conversa_id: UUID,
    mensagem_id: UUID,
    usuario_id: UsuarioComProvedor,
    sessao: Sessao,
    redis: RedisDep,
    fila: Fila,
) -> MensagemAceita:
    return await _regenerar(sessao, redis, fila, usuario_id, conversa_id, mensagem_id)


@roteador.patch("/{conversa_id}/mensagens/{mensagem_id}", status_code=202)
async def editar_mensagem(
    conversa_id: UUID,
    mensagem_id: UUID,
    dados: MensagemEdicao,
    usuario_id: UsuarioComProvedor,
    sessao: Sessao,
    redis: RedisDep,
    fila: Fila,
) -> MensagemAceita:
    return await _regenerar(sessao, redis, fila, usuario_id, conversa_id, mensagem_id, dados.texto)
