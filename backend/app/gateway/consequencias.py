"""Evidências de consequência que o nome da ferramenta não descreve."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import unicodedata
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel

from app.ferramentas.base import ContextoFerramenta, ErroFerramenta

Consequencia = Literal["envio", "pagamento", "destrutivo", "rede"]

_BROWSER = frozenset({"navegador_acao", "navegador_lote", "navegador_tecla"})
_ENVIO = re.compile(
    r"\b(enviar|envie|publicar|publique|compartilhar|convidar|send|publish|share|invite)\b"
)
_FINANCEIRO = re.compile(
    r"\b(comprar|compra|pagar|pagamento|assinar|assinatura|transferir|doar|checkout|"
    r"buy|pay|payment|purchase|subscribe|transfer|donate)\b"
)
_DESTRUTIVO = re.compile(r"\b(apagar|excluir|deletar|destruir|delete|destroy|erase|purge)\b")
_LEXICO_SHELL = re.compile(r"[a-zA-Z0-9_./~:\- ]+")


@dataclass(frozen=True, slots=True)
class Preparacao:
    consequencia: Consequencia | None = None
    alvos: dict[tuple[str, str], tuple[Any, dict[str, Any]]] | None = None
    examinada: bool = False

    def argumentos_do_cartao(self, argumentos: dict[str, Any]) -> dict[str, Any]:
        if not self.consequencia or not self.alvos:
            return argumentos
        # O revisor reaproveita a aprovação só se o alvo reobservado também for o mesmo.
        observados = [(chave, alvo) for chave, (_, alvo) in self.alvos.items()]
        assinatura = hashlib.sha256(
            json.dumps(observados, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        return {**argumentos, "_alvo_observado": assinatura}


def _palavras(texto: str) -> str:
    sem_acentos = "".join(
        c for c in unicodedata.normalize("NFKD", texto.casefold()) if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]+", " ", sem_acentos)


def consequencia_do_alvo(alvo: dict[str, Any], tecla: str | None = None) -> Consequencia | None:
    papel = alvo.get("papel")
    principal = tecla.split("+")[-1].lower() if tecla else None
    if principal in {"delete", "backspace"}:
        return "destrutivo" if papel in {"row", "treeitem", "option"} else None
    botao = papel in {"button", "link", "menuitem", "menuitemcheckbox", "generic"}
    if principal == "space" and not botao:
        return None

    formulario_post = alvo.get("metodo") == "post"
    nome = _palavras(str(alvo.get("nome") or ""))
    destino = _palavras(urlsplit(str(alvo.get("destino") or "")).path)
    if botao or formulario_post:
        if _DESTRUTIVO.search(nome) or _DESTRUTIVO.search(destino):
            return "destrutivo"
        if _FINANCEIRO.search(nome) or (formulario_post and _FINANCEIRO.search(destino)):
            return "pagamento"
        if _ENVIO.search(nome) or (formulario_post and _ENVIO.search(destino)):
            return "envio"
    return None


def leitura_reconhecivel(comando: str) -> bool:
    if not _LEXICO_SHELL.fullmatch(comando):
        return False
    programa, *argumentos = shlex.split(comando)
    # Estes executáveis só leem arquivos do sandbox, mesmo quando o bot pede rede.
    if programa in {"cat", "ls", "pwd", "wc", "head", "tail", "stat"}:
        return True
    return _download_de_um_endereco(programa, argumentos)


def _download_de_um_endereco(programa: str, args: list[str]) -> bool:
    """Só permite leitura que o shell não consegue reinterpretar como outra operação."""
    opcoes = {
        "curl": {
            "-f",
            "-s",
            "-S",
            "-L",
            "-I",
            "-fsSL",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--head",
        },
        "wget": {"-q", "--quiet", "--spider"},
    }
    if programa not in opcoes:
        return False
    urls = []
    while args:
        arg = args.pop(0)
        if arg in opcoes[programa]:
            continue
        if arg in ({"-o", "--output"} if programa == "curl" else {"-O", "--output-document"}):
            if not args or args[0].startswith("-") or "://" in args[0]:
                return False
            args.pop(0)
            continue
        url = urlsplit(arg)
        if url.scheme != "https" or not url.hostname:
            return False
        caminho = _palavras(url.path)
        if any(padrao.search(caminho) for padrao in (_ENVIO, _FINANCEIRO, _DESTRUTIVO)):
            return False
        urls.append(url)
    return len(urls) == 1


async def preparar_consequencia(
    nome: str, argumentos: BaseModel | dict[str, Any], ctx: ContextoFerramenta
) -> Preparacao:
    if nome == "executar_comando":
        dados = _dados(argumentos)
        if dados.get("com_internet") and not leitura_reconhecivel(dados["comando"]):
            return Preparacao("rede", examinada=True)
        return Preparacao(examinada=True)
    if nome in _BROWSER:
        return await _preparar_navegador(nome, _dados(argumentos), ctx)
    return Preparacao()


def _dados(argumentos: BaseModel | dict[str, Any]) -> dict[str, Any]:
    return argumentos.model_dump() if isinstance(argumentos, BaseModel) else argumentos


async def _preparar_navegador(
    nome: str, dados: dict[str, Any], ctx: ContextoFerramenta
) -> Preparacao:
    from app.ferramentas import navegador_worker
    from app.navegador.arvore.ferramentas import ESQUEMAS_DO_LOTE
    from app.navegador.arvore.motor import CLIQUES_COM_ALVO, normalizar_tecla, tecla_ativa_controle
    from app.navegador.arvore.resposta import ErroNavegador

    passos = {
        "navegador_acao": [{"comando": "agir", "args": dados}],
        "navegador_tecla": [{"comando": "tecla", "args": dados}],
        "navegador_lote": dados.get("passos", []),
    }[nome]
    chaves: list[tuple[str, str]] = []
    foco_pode_mudar = False
    try:
        for passo in passos:
            comando = passo["comando"]
            args = ESQUEMAS_DO_LOTE[comando].model_validate(passo["args"])
            if comando == "agir" and args.acao in CLIQUES_COM_ALVO and args.ref:
                chaves.append(("ref", args.ref))
            if comando == "tecla" and tecla_ativa_controle(args.tecla):
                if foco_pode_mudar:
                    raise ErroFerramenta(
                        "Faça a tecla de confirmação em uma chamada separada depois das ações "
                        "que mudam o foco, para conferir o alvo."
                    )
                chaves.append(("tecla", normalizar_tecla(args.tecla)))
            foco_pode_mudar |= comando in {"agir", "tecla"}
        if not chaves:
            return Preparacao(examinada=True)
        ambiente = navegador_worker._ambiente
        if ambiente is None:
            raise ErroFerramenta("O navegador não foi iniciado neste worker.")
        navegador = await ambiente.arvore.navegador_da_aba(ctx, dados.get("aba_id"))
        alvos = {}
        consequencia = None
        for tipo, alvo in dict.fromkeys(chaves):
            estado = await navegador.inspecionar_alvo(alvo if tipo == "ref" else None)
            alvos[(tipo, alvo)] = (navegador, estado)
            consequencia = consequencia or consequencia_do_alvo(
                estado, tecla=alvo if tipo == "tecla" else None
            )
    except ErroNavegador as erro:
        raise ErroFerramenta(str(erro)) from erro
    return Preparacao(consequencia, alvos, examinada=True)
