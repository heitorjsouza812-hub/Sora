"""O cartão fica vinculado ao contexto e aos argumentos reais da chamada."""

import re
from uuid import UUID

import pytest
from pydantic import BaseModel

from app.gateway.hash_acao import hash_acao

CONTEXTO = {
    "usuario_id": UUID(int=1),
    "agente_id": UUID(int=2),
    "conversa_id": UUID(int=3),
    "turno_id": UUID(int=4),
    "chamada_id": "chamada-1",
    "ferramenta": "computador_agir",
}


def test_ordem_de_chaves_nfc_e_numeros_inteiros() -> None:
    a = {"ação": {"texto": "café", "x": 1}, "lista": [0, None]}
    b = {"lista": [-0.0, None], "ac\u0327a\u0303o": {"x": 1.0, "texto": "cafe\u0301"}}
    calculado = hash_acao(**CONTEXTO, argumentos=a)
    assert re.fullmatch(r"[0-9a-f]{64}", calculado)
    assert calculado == hash_acao(**CONTEXTO, argumentos=b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Olá", "Oi!"),
        (1, "1"),
        (True, 1),
        (None, "null"),
        (1.25, 1.5),
        ([1, 2], [2, 1]),
    ],
)
def test_argumentos_distintos(a, b) -> None:
    assert hash_acao(**CONTEXTO, argumentos={"valor": a}) != hash_acao(
        **CONTEXTO, argumentos={"valor": b}
    )


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("usuario_id", UUID(int=10)),
        ("agente_id", UUID(int=20)),
        ("conversa_id", UUID(int=30)),
        ("conversa_id", None),
        ("turno_id", UUID(int=40)),
        ("chamada_id", "chamada-2"),
        ("ferramenta", "outra_ferramenta"),
    ],
)
def test_contexto_distinto(campo, valor) -> None:
    assert hash_acao(**CONTEXTO, argumentos={}) != hash_acao(
        **(CONTEXTO | {campo: valor}), argumentos={}
    )


def test_padroes_do_esquema_entram_no_hash() -> None:
    class Argumentos(BaseModel):
        texto: str = "café"

    a = Argumentos().model_dump(mode="json")
    b = Argumentos(texto="café").model_dump(mode="json")
    assert hash_acao(**CONTEXTO, argumentos=a) == hash_acao(**CONTEXTO, argumentos=b)


@pytest.mark.parametrize(
    ("argumentos", "erro"),
    [
        ({"n": float("nan")}, ValueError),
        ({"n": float("inf")}, ValueError),
        ({"n": float("-inf")}, ValueError),
        ({"n": object()}, TypeError),
        ({"n": (1, 2)}, TypeError),
        ({1: "valor"}, TypeError),
        ({"café": 1, "cafe\u0301": 2}, ValueError),
    ],
)
def test_rejeita_entradas_invalidas(argumentos, erro) -> None:
    with pytest.raises(erro):
        hash_acao(**CONTEXTO, argumentos=argumentos)
