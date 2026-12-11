"""Identidade canônica de uma chamada de ferramenta no gateway."""

import hashlib
import json
import math
from typing import Any
from unicodedata import normalize
from uuid import UUID


def canonico(valor: Any) -> Any:
    """Normaliza somente valores JSON e rejeita chaves ambíguas depois de NFC."""
    tipo = type(valor)
    if valor is None or tipo is bool or tipo is int:
        return valor
    if tipo is str:
        return normalize("NFC", valor)
    if tipo is float:
        if not math.isfinite(valor):
            raise ValueError("O hash da ação exige números finitos")
        return int(valor) if valor.is_integer() else valor
    if tipo is list:
        return [canonico(item) for item in valor]
    if tipo is dict:
        objeto = {}
        for chave, item in valor.items():
            if type(chave) is not str:
                raise TypeError("O hash da ação exige chaves de texto")
            chave_nfc = normalize("NFC", chave)
            if chave_nfc in objeto:
                raise ValueError("Chaves duplicadas após normalização NFC")
            objeto[chave_nfc] = canonico(item)
        return objeto
    raise TypeError(f"Tipo fora do JSON no hash da ação: {tipo.__name__}")


def hash_acao(
    *,
    usuario_id: UUID,
    agente_id: UUID,
    conversa_id: UUID | None,
    turno_id: UUID,
    chamada_id: str,
    ferramenta: str,
    argumentos: dict[str, Any],
) -> str:
    """Calcula o SHA-256 dos argumentos validados em modo JSON, antes de qualquer máscara."""
    material = canonico(
        {
            "v": 1,
            "usuario": str(usuario_id),
            "agente": str(agente_id),
            "conversa": str(conversa_id) if conversa_id is not None else None,
            "turno": str(turno_id),
            "chamada": chamada_id,
            "ferramenta": ferramenta,
            "argumentos": argumentos,
        }
    )
    serializado = json.dumps(
        material, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return hashlib.sha256(serializado.encode("utf-8")).hexdigest()
