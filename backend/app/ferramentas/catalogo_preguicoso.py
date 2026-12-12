"""Catálogo preguiçoso de ferramentas (conectores MCP e afins).

Adaptado do Rakazo (github.com/elie222/rakazo, Apache-2.0): ``adapters/src/lazy-tool-catalog.ts``.

Problema: cada servidor MCP conectado traz dezenas de ferramentas. Mandar todos os esquemas
em toda chamada enche o contexto e piora a escolha do modelo. Solução: até
``LIMITE_DIRETO`` (20) ferramentas vão direto para o agente; acima disso o agente recebe só
três meta-ferramentas:

- ``{prefixo}_buscar_ferramentas``: lista nomes por grupo (servidor) ou busca por palavra;
- ``{prefixo}_carregar_ferramenta``: devolve a descrição e o esquema de UMA ferramenta;
- ``{prefixo}_executar_ferramenta``: roda a ferramenta pelo id, com os argumentos validados.

Quando o índice de nomes cabe em ~2 KB ele já vai na descrição da busca, e o modelo
costuma acertar o nome sem buscar.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from jsonschema.exceptions import SchemaError, ValidationError
from jsonschema.validators import validator_for
from pydantic import BaseModel, Field
from referencing import Registry
from referencing.exceptions import Unresolvable

from app import gateway
from app.ferramentas.base import ContextoFerramenta, ErroFerramenta
from app.gateway.catalogo import EntradaFerramenta
from app.gateway.ferramenta_langchain import (
    FerramentaGateway,
    chamada_atual,
    montar_ferramenta,
)
from app.gateway.tipos import Chamada, MetaFerramenta
from app.revisor.politica import Politica

if TYPE_CHECKING:
    from langchain_core.tools import BaseTool

LIMITE_DIRETO = 20
LIMITE_BUSCA = 10
MAX_BYTES_ESQUEMA = 100_000
MAX_NOMES_NO_INDICE = 200
MAX_BYTES_INDICE = 2_048
MAX_DESCRICAO = 500
MAX_CONSULTA = 200
MAX_GRUPO = 200
GRUPO_PADRAO = "outros"


class EntradaDesconhecida(ErroFerramenta):
    pass


@dataclass(frozen=True, slots=True)
class Entrada:
    id: str
    ferramenta: FerramentaGateway
    grupo: str


def grupo_da_ferramenta(ferramenta: BaseTool) -> str:
    """Grupo = ``metadata["grupo"]`` ou ``metadata["servidor"]``; senão ``mcp__<servidor>__…``."""
    metadata = getattr(ferramenta, "metadata", None) or {}
    for chave in ("grupo", "servidor"):
        valor = str(metadata.get(chave) or "").strip()
        if valor:
            return valor[:MAX_GRUPO]
    if ferramenta.name.startswith("mcp__") and ferramenta.name.count("__") >= 2:
        return ferramenta.name.split("__", 2)[1][:MAX_GRUPO]
    return GRUPO_PADRAO


def nome_curto(ferramenta: BaseTool) -> str:
    """``mcp__notion__buscar`` → ``buscar``."""
    if ferramenta.name.startswith("mcp__") and ferramenta.name.count("__") >= 2:
        return ferramenta.name.split("__", 2)[2]
    return ferramenta.name


def somente_leitura(ferramenta: BaseTool) -> bool:
    """Classificação de leitura declarada no catálogo ou inferida pelo nome."""
    from app.revisor.politica import parece_somente_leitura

    if isinstance(ferramenta, FerramentaGateway):
        leitura = ferramenta.entrada.meta.somente_leitura
        if leitura is not None:
            return leitura
    return parece_somente_leitura(nome_curto(ferramenta))


def esquema_json(ferramenta: BaseTool) -> dict[str, Any]:
    esquema = ferramenta.args_schema
    if esquema is None:
        return {"type": "object", "properties": {}}
    if isinstance(esquema, dict):
        return esquema
    if isinstance(esquema, type) and issubclass(esquema, BaseModel):
        return esquema.model_json_schema()
    return {"type": "object", "properties": dict(getattr(ferramenta, "args", {}) or {})}


def texto_indice(grupos: list[tuple[str, list[str]]]) -> str:
    return "\n".join(f"{grupo}:\n  {', '.join(nomes)}" for grupo, nomes in grupos)


def indice_cabe(grupos: list[tuple[str, list[str]]]) -> bool:
    if sum(len(nomes) for _, nomes in grupos) > MAX_NOMES_NO_INDICE:
        return False
    return len(texto_indice(grupos).encode()) <= MAX_BYTES_INDICE


def _sem_acento(texto: str) -> str:
    import unicodedata

    return "".join(
        c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn"
    )


def _radical(palavra: str) -> str:
    """ "captura"/"capturar"/"capturando" → "captur": acha a ferramenta mesmo com a flexão."""
    return palavra[:5] if len(palavra) >= 6 else palavra


def _pontuacao(entrada: Entrada, consulta: str) -> int:
    consulta = _sem_acento(consulta)
    nome = _sem_acento(entrada.ferramenta.name)
    curto = _sem_acento(nome_curto(entrada.ferramenta))
    descricao = _sem_acento(entrada.ferramenta.description or "")
    grupo = _sem_acento(entrada.grupo)
    if consulta in (nome, curto):
        return 0
    if nome.startswith(consulta) or curto.startswith(consulta):
        return 1
    if consulta in nome or consulta in curto or consulta in grupo:
        return 2
    if consulta in descricao:
        return 3
    palavras = [p for p in consulta.split() if len(p) > 2]
    if palavras and all(p in f"{nome} {descricao}" for p in palavras):
        return 3
    # flexão e sinônimos escritos na descrição: "captura" acha "capturar"
    if palavras and all(_radical(p) in f"{nome} {descricao}" for p in palavras):
        return 3
    return 4


class CatalogoFerramentas:
    """Índice das ferramentas escondidas atrás das três meta-ferramentas."""

    def __init__(
        self,
        ferramentas: Sequence[FerramentaGateway],
        grupo_padrao: str = GRUPO_PADRAO,
        guias: Mapping[str, str] | None = None,
    ) -> None:
        self.guias = dict(guias or {})
        self._guias_entregues: set[str] = set()
        vistos: set[str] = set()
        entradas: list[Entrada] = []
        for ferramenta in ferramentas:
            if not ferramenta.name or ferramenta.name in vistos:
                continue
            vistos.add(ferramenta.name)
            grupo = grupo_da_ferramenta(ferramenta)
            entradas.append(
                Entrada(
                    ferramenta.name, ferramenta, grupo_padrao if grupo == GRUPO_PADRAO else grupo
                )
            )
        self.entradas = entradas

    # ---------- índice ----------

    def grupos(self, entradas: list[Entrada] | None = None) -> list[tuple[str, list[str]]]:
        por_grupo: dict[str, set[str]] = {}
        for entrada in self.entradas if entradas is None else entradas:
            por_grupo.setdefault(entrada.grupo, set()).add(nome_curto(entrada.ferramenta))
        return [(grupo, sorted(nomes)) for grupo, nomes in sorted(por_grupo.items())]

    def buscar(
        self, consulta: str = "", grupo: str = "", limite: int = LIMITE_BUSCA
    ) -> dict[str, Any]:
        consulta = consulta[:MAX_CONSULTA].strip().lower()
        grupo = grupo[:MAX_GRUPO].strip()
        escopo = [e for e in self.entradas if e.grupo.lower() == grupo.lower()] if grupo else []
        if grupo and not escopo and consulta:
            grupo = ""  # grupo que não existe não pode esconder a ferramenta: busca em tudo
        if not grupo:
            escopo = self.entradas
        if not consulta:
            if grupo:
                if not escopo:
                    return {"grupo": grupo, "nomes": [], "erro": "Grupo desconhecido ou vazio."}
                ((nome_grupo, nomes),) = self.grupos(escopo)
                if not indice_cabe([(nome_grupo, nomes)]):
                    return {
                        "grupo": nome_grupo,
                        "quantidade": len(nomes),
                        "dica": "Passe 'consulta' para buscar dentro deste grupo.",
                    }
                return {"grupo": nome_grupo, "nomes": nomes}
            agrupado = self.grupos(escopo)
            if not indice_cabe(agrupado):
                return {
                    "grupos": [{"grupo": g, "quantidade": len(n)} for g, n in agrupado],
                    "dica": "Passe 'grupo' para listar os nomes de um grupo.",
                }
            return {"indice": [{"grupo": g, "nomes": n} for g, n in agrupado]}
        limite = max(1, min(LIMITE_BUSCA, int(limite)))
        pontuados = sorted(
            ((_pontuacao(e, consulta), e) for e in escopo),
            key=lambda par: (par[0], par[1].ferramenta.name),
        )
        return {
            "ferramentas": [
                {
                    "id": e.id,
                    "nome": nome_curto(e.ferramenta),
                    "grupo": e.grupo,
                    "descricao": (e.ferramenta.description or "")[:MAX_DESCRICAO],
                    "somente_leitura": somente_leitura(e.ferramenta),
                }
                for pontos, e in pontuados
                if pontos < 4
            ][:limite]
        }

    def encontrar(self, identificador: str) -> Entrada:
        """Por id; senão por nome curto, se for único."""
        identificador = str(identificador or "")
        for entrada in self.entradas:
            if entrada.id == identificador:
                return self._conferir_tamanho(entrada)
        candidatas = [e for e in self.entradas if nome_curto(e.ferramenta) == identificador]
        if len(candidatas) == 1:
            return self._conferir_tamanho(candidatas[0])
        raise EntradaDesconhecida("Ferramenta desconhecida ou não autorizada para este bot.")

    @staticmethod
    def _conferir_tamanho(entrada: Entrada) -> Entrada:
        if len(json.dumps(esquema_json(entrada.ferramenta)).encode()) > MAX_BYTES_ESQUEMA:
            raise ErroFerramenta("O esquema desta ferramenta é grande demais.")
        return entrada

    def carregar(self, identificador: str) -> dict[str, Any]:
        entrada = self.encontrar(identificador)
        carregada: dict[str, Any] = {
            "id": entrada.id,
            "nome": nome_curto(entrada.ferramenta),
            "descricao": (entrada.ferramenta.description or "")[:MAX_DESCRICAO],
            "esquema": esquema_json(entrada.ferramenta),
            "somente_leitura": somente_leitura(entrada.ferramenta),
        }
        regras = self._regras_de(entrada)
        if regras:
            carregada["regras_de_uso"] = regras
        return carregada

    def _regras_de(self, entrada: Entrada) -> str:
        """Regras de uso da ferramenta e do grupo dela, uma vez só por catálogo.

        O prompt de sistema não carrega a cláusula de uma ferramenta que está escondida: ela vem
        junto do esquema, na primeira vez que o modelo a carrega.
        """
        partes: list[str] = []
        for chave in (entrada.id, entrada.grupo):
            texto = self.guias.get(chave)
            if texto and chave not in self._guias_entregues:
                self._guias_entregues.add(chave)
                partes.append(texto)
        return "\n\n".join(partes)

    async def executar(
        self,
        identificador: str,
        argumentos: dict[str, Any],
        ctx: ContextoFerramenta,
        *,
        thread_proprio: str | None = None,
        cartoes_retomados: set[str] | None = None,
    ) -> Any:
        try:
            ferramenta = self.encontrar(identificador).ferramenta
        except EntradaDesconhecida:
            return await gateway.executar(identificador, argumentos, ctx, catalogo={})
        if not isinstance(ferramenta, FerramentaGateway) or ferramenta.entrada.meta.meta_catalogo:
            return await gateway.executar(identificador, argumentos, ctx, catalogo={})
        entrada = ferramenta.entrada
        chamada_id = _id_do_catalogo(
            [thread_proprio, chamada_atual.get(), entrada.nome, argumentos]
        )
        legado = _id_do_catalogo([entrada.nome, argumentos]) if cartoes_retomados else None
        resultado = await gateway.executar(
            entrada.nome,
            argumentos,
            ctx,
            chamada=Chamada(
                chamada_id,
                origem="catalogo",
                turno_id=ctx.etapa_painel or ctx.etapa_id,
                chamada_legada=legado,
                cartoes_retomados=cartoes_retomados,
            ),
            catalogo={entrada.nome: entrada},
        )
        return resultado


def _id_do_catalogo(campos: list[Any]) -> str:
    # Mantém os cartões pendentes gravados antes da migração para o gateway.
    return hashlib.sha1(json.dumps(campos, sort_keys=True, default=str).encode()).hexdigest()


def validar_argumentos(esquema: dict[str, Any], argumentos: dict[str, Any]) -> None:
    """Valida o JSON Schema do conector no processo, sem buscar refs pela rede."""
    try:
        validador = validator_for(esquema)
        validador.check_schema(esquema)
        validador(esquema, registry=Registry()).validate(argumentos)
    except (SchemaError, Unresolvable, RecursionError) as erro:
        raise ErroFerramenta("Esquema inv?lido ou indispon?vel.") from erro
    except ValidationError as erro:
        raise ErroFerramenta("Argumentos inv?lidos. Confira o esquema.") from erro


# ---------- as três meta-ferramentas ----------


class BuscarFerramentas(BaseModel):
    consulta: str = Field(default="", max_length=MAX_CONSULTA)
    grupo: str = Field(default="", max_length=MAX_GRUPO)
    limite: int = Field(default=LIMITE_BUSCA, ge=1, le=LIMITE_BUSCA)


class CarregarFerramenta(BaseModel):
    id: str = Field(min_length=1, max_length=500, description="Id exato devolvido pela busca.")


class ExecutarFerramenta(BaseModel):
    id: str = Field(min_length=1, max_length=500, description="Id exato devolvido pela busca.")
    argumentos: dict[str, Any] = Field(description="Argumentos conforme o esquema carregado.")


def montar_catalogo(
    ferramentas: Sequence[FerramentaGateway],
    ctx: ContextoFerramenta,
    *,
    prefixo: str = "conectores",
    rotulo: str = "dos conectores",
    thread_proprio: str | None = None,
    cartoes_retomados: Callable[[], set[str] | None] | None = None,
    limite_direto: int = LIMITE_DIRETO,
    grupo_padrao: str = GRUPO_PADRAO,
    guias: Mapping[str, str] | None = None,
) -> list[FerramentaGateway]:
    """Devolve as ferramentas direto (até ``limite_direto``, 20) ou as três meta-ferramentas.

    ``guias`` (id da ferramenta ou nome do grupo → texto) vai junto da primeira carga da
    ferramenta, em vez de ficar no prompt de sistema de todo turno.
    """

    if prefixo.startswith("mcp_"):
        # A Anthropic recusa nomes ``mcp_…`` (um sublinhado) em alguns endpoints.
        raise ValueError("Prefixo do catálogo não pode começar com 'mcp_'.")
    if len(ferramentas) <= limite_direto:
        return list(ferramentas)

    catalogo = CatalogoFerramentas(ferramentas, grupo_padrao, guias)
    agrupado = catalogo.grupos()
    if indice_cabe(agrupado):
        descricao_busca = (
            f"Busca ferramentas {rotulo}. Sem consulta, lista os nomes por grupo. "
            f"Passe 'grupo' para abrir um grupo.\n{texto_indice(agrupado)}"
        )
    else:
        descricao_busca = (
            f"Busca ferramentas {rotulo}. Sem consulta, lista os grupos. Passe 'grupo' para "
            "listar os nomes de um grupo, ou 'consulta' para buscar."
        )

    async def buscar(args: BuscarFerramentas, _ctx: ContextoFerramenta) -> str:
        return json.dumps(
            catalogo.buscar(args.consulta, args.grupo, args.limite), ensure_ascii=False
        )

    async def carregar(args: CarregarFerramenta, _ctx: ContextoFerramenta) -> str:
        return json.dumps(catalogo.carregar(args.id), ensure_ascii=False)

    async def executar(args: ExecutarFerramenta, ctx: ContextoFerramenta) -> Any:
        return await catalogo.executar(
            args.id,
            args.argumentos,
            ctx,
            thread_proprio=thread_proprio,
            cartoes_retomados=cartoes_retomados() if cartoes_retomados is not None else None,
        )

    leitura = MetaFerramenta(Politica.LIVRE, meta_catalogo=True, somente_leitura=True)
    entradas = (
        EntradaFerramenta(
            f"{prefixo}_buscar_ferramentas", BuscarFerramentas, buscar, leitura, descricao_busca
        ),
        EntradaFerramenta(
            f"{prefixo}_carregar_ferramenta",
            CarregarFerramenta,
            carregar,
            leitura,
            f"Carrega os parâmetros de uma ferramenta {rotulo} pelo id.",
        ),
        EntradaFerramenta(
            f"{prefixo}_executar_ferramenta",
            ExecutarFerramenta,
            executar,
            MetaFerramenta(meta_catalogo=True),
            f"Roda uma ferramenta {rotulo} pelo id, com os argumentos do esquema.",
        ),
    )
    return [montar_ferramenta(entrada, ctx) for entrada in entradas]
