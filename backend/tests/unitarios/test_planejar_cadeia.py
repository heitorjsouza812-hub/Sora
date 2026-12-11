"""Cancelamento do planejamento deve chegar ao worker do ARQ."""

import asyncio
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.modelos.enumeracoes import StatusCadeia
from app.modelos.tabelas import Cadeia
from workers import cadeia as jobs


async def test_planejar_cadeia_propaga_cancelamento(monkeypatch: pytest.MonkeyPatch) -> None:
    cadeia = Cadeia(id=uuid4(), status=StatusCadeia.PLANEJANDO)
    sessao = AsyncMock()
    sessao.get.return_value = cadeia
    fabrica = MagicMock()
    fabrica.return_value.__aenter__.return_value = sessao
    criar_equipe = AsyncMock(side_effect=asyncio.CancelledError)
    monkeypatch.setattr(jobs, "_criar_equipe", criar_equipe)

    with pytest.raises(asyncio.CancelledError):
        await jobs.planejar_cadeia({"sessoes": fabrica}, str(cadeia.id))

    criar_equipe.assert_awaited_once()
    sessao.rollback.assert_not_awaited()
    sessao.commit.assert_not_awaited()
    assert cadeia.status == StatusCadeia.PLANEJANDO
