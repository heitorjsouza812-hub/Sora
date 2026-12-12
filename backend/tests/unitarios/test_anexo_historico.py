"""Pendência 4: a lista de anexos das mensagens antigas do usuário (``app/agentes/visao.py``).

O caminho inteiro, com Postgres, Redis, worker e ``ler_anexo`` reais, está em
``tests/integracao/test_anexo_segundo_turno.py``. Aqui ficam as regras puras.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.agentes import visao
from app.agentes.visao import AnexoDaEntrada, anexos_das_mensagens, montar_entrada, texto_com_lista


def _anexo(nome: str, tipo: str = "text/csv") -> AnexoDaEntrada:
    return AnexoDaEntrada(uuid4(), nome, tipo, 10, f"u/{nome}")


@dataclass
class _Msg:
    anexos: list[Any] = field(default_factory=list)
    id: UUID = field(default_factory=uuid4)


def test_sem_anexos_o_texto_passa_igual() -> None:
    assert texto_com_lista("refaça fevereiro", []) == "refaça fevereiro"
    assert texto_com_lista("", ()) == ""


def test_lista_so_com_nome_tipo_e_id_escapados() -> None:
    planilha, foto = _anexo("vendas <1>.csv"), _anexo("recibo.png", "image/png")
    texto = texto_com_lista("Monte o relatório.", [planilha, foto])
    assert texto == (
        "Monte o relatório.\n\n<anexos_do_usuario>\n"
        f"- vendas &lt;1&gt;.csv (text/csv) — anexo_id: {planilha.id}\n"
        f"- recibo.png (image/png) — anexo_id: {foto.id}\n"
        "</anexos_do_usuario>"
    )
    # Mensagem só com anexo: vai só a lista.
    assert texto_com_lista("  ", [planilha]).startswith("<anexos_do_usuario>")


async def test_turno_atual_e_turno_antigo_usam_o_mesmo_cabecalho() -> None:
    planilha = _anexo("vendas.csv")

    async def ler(_: AnexoDaEntrada) -> bytes:
        raise AssertionError("arquivo de texto não é lido na montagem")

    atual = await montar_entrada("Monte o relatório.", [planilha], tem_visao=True, ler=ler)
    assert atual.conteudo == texto_com_lista("Monte o relatório.", [planilha])


async def test_anexos_das_mensagens_filtra_pelo_dono_numa_consulta_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dono = uuid4()
    planilha, foto, alheio = _anexo("vendas.csv"), _anexo("recibo.png", "image/png"), uuid4()
    consultas: list[tuple[UUID, list[UUID]]] = []

    async def anexos_do_dono(sessao: Any, usuario_id: UUID, ids: Any) -> list[AnexoDaEntrada]:
        pedidos = [UUID(str(i)) for i in ids]
        consultas.append((usuario_id, pedidos))
        return [a for a in (planilha, foto) if a.id in pedidos]

    monkeypatch.setattr(visao, "anexos_do_dono", anexos_do_dono)
    primeira = _Msg([str(planilha.id), str(alheio), "nao-e-uuid", str(planilha.id)])
    segunda = _Msg([str(foto.id)])
    vazia = _Msg([])

    achados = await anexos_das_mensagens(None, dono, [primeira, segunda, vazia])  # type: ignore[arg-type]

    assert achados == {primeira.id: [planilha], segunda.id: [foto]}
    assert len(consultas) == 1 and consultas[0][0] == dono
    assert alheio in consultas[0][1]  # o filtro é do banco: o id alheio pedido não volta


async def test_sem_anexo_no_historico_nao_consulta_o_banco(monkeypatch: pytest.MonkeyPatch) -> None:
    async def anexos_do_dono(*_: Any) -> list[AnexoDaEntrada]:
        raise AssertionError("não devia consultar")

    monkeypatch.setattr(visao, "anexos_do_dono", anexos_do_dono)
    assert await anexos_das_mensagens(None, uuid4(), [_Msg(), _Msg(["xyz"])]) == {}  # type: ignore[arg-type]
