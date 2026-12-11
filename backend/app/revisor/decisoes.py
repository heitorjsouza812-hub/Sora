"""Regra única de "Sempre permitir" (Vela-8, achados Cerca M3 e Prumo A2/B1).

Um cartão de aprovação só aceita "Sempre permitir" quando a regra que ele gravaria fica **presa
a uma coisa concreta**: a ferramenta exata de um conector, o programa exato do PC, o computador
virtual do bot. Nunca vira permissão permanente:

- mudar as próprias instruções (``propor_instrucoes``) e as demais ferramentas de cartão fixo;
- envio externo (e-mail, mensagem, post): o cartão é Enviar/Descartar;
- envio ou ação destrutiva pela regra de ``cartao_sempre`` (sempre abre o cartão, então uma
  regra permanente nunca seria usada);
- domínio novo em perfil logado, sugestão de melhoria, retomar o PC, alerta de programa
  bloqueado;
- ``computador_agir`` no PC do usuário (o cartão por programa é que libera; "sempre" no PC
  inteiro seria liberar tudo);
- ferramenta genérica (``executar_comando``, ``chamar_conector``, ações do navegador…) sem
  condição: uma regra vazia casaria com qualquer chamada futura;
- cartão sem bot (a regra valeria para todos os bots da conta).

Quem usa: ``api/aprovacoes.py`` (recusa ``sempre_permitir`` com 422 e grava só a condição daqui),
``atencao.py`` (só oferece a opção quando ela vale) e, pelo app, os dois cartões (chat e central),
que leem a opção que o servidor manda.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

TIPOS_SO_UMA_VEZ = frozenset(
    {"aprovar_dominio", "rascunho_envio", "sugestao_melhoria", "pc_retomar", "pc_bloqueio"}
)
"""Tipos de cartão que nunca viram regra permanente."""

FERRAMENTA_PROGRAMA = "computador_pc_programa"
"""Mesmo nome de ``app/computador/pc_usuario_cartoes.py`` (sem importar o computador aqui)."""

_META_FERRAMENTAS = frozenset(
    {"chamar_conector", "conectores_executar_ferramenta", "navegador_executar_ferramenta"}
)

_ENVIO = re.compile(
    r"(^|[_\-.])(send|post|reply|publish|tweet|enviar|responder|postar|publicar|mandar)"
    r"([_\-.]|$)",
    re.IGNORECASE,
)
"""Ação que manda algo para fora (e-mail, mensagem, post): o cartão é Enviar/Descartar."""

SO_UMA_VEZ = "Este pedido só aceita Permitir uma vez ou Recusar."


def nome_real(acao: dict[str, Any]) -> str:
    """Nome da ferramenta de verdade (conector executado pelo catálogo leva o nome no ``id``)."""
    ferramenta = str(acao.get("ferramenta") or "")
    if ferramenta not in _META_FERRAMENTAS:
        return ferramenta
    argumentos = acao.get("argumentos") if isinstance(acao.get("argumentos"), dict) else {}
    for chave in ("id", "ferramenta", "nome"):
        if isinstance(argumentos.get(chave), str):
            return argumentos[chave]
    return ferramenta


def e_envio(acao: dict[str, Any]) -> bool:
    """O cartão é de envio externo (Enviar/Descartar)."""
    if acao.get("tipo") == "rascunho_envio":
        return True
    if acao.get("tipo") == "aprovar_dominio" or acao.get("ferramenta") == "propor_instrucoes":
        return False
    return bool(_ENVIO.search(nome_real(acao)))


# ---------- cartão obrigatório: ação com consequência ----------
#
# Decisão do Heitor de 2026-12-11, refinada no ``STATUS.md`` (820bbbe; substitui a de 2026-11-28
# e a falha fechada da revisão do PR #19): leitura e ação interna nunca pedem cartão; criar ou
# editar no espaço do próprio usuário por conector/MCP (escrita sem consequência, mesmo não
# classificada) sai direto no Automático, no Acesso total e na rotina, e abre o cartão com
# "Sempre permitir" no Perguntar (``execucao.conferir_acao``). O cartão abre **sempre**, em todos
# os modos e sem "Sempre permitir", antes de ação com consequência:
#
# (a) ``envio``: mandar para outra pessoa (e-mail, mensagem, post, publicação, comentário ou
#     resposta para terceiros, convite, compartilhamento);
# (b) ``pagamento``: comprar, pagar, assinar, transferir dinheiro;
# (c) ``destrutivo``: apagar ou destruir.
#
# A decisão é daqui, em código: nem o juiz do revisor (que só endurece), nem o "Acesso total",
# nem uma regra "Sempre permitir", nem a anotação de leitura do MCP (``readOnlyHint``) liberam
# (a), (b) ou (c). Ferramenta **interna** da Sora (pendências, memória, mensagens entre bots,
# canais de equipe…) mexe em dado da própria Sora e segue a política dela (``politica.py``).

_VERBOS_DE_LEITURA = frozenset(
    {
        "get", "list", "search", "find", "read", "fetch", "query", "view", "describe", "show",
        "lookup", "retrieve", "count", "check", "download", "export",
        "buscar", "busca", "listar", "lista", "ler", "obter", "obtem", "consultar",
        "consulta", "ver", "pesquisar", "pesquisa", "procurar", "procura", "mostrar", "contar",
        "baixar",
    }
)  # fmt: skip
"""Verbo de leitura. Quando é o **primeiro** verbo do nome, a ferramenta é leitura, mesmo que um
substantivo depois pareça outra coisa (``get_post``, ``list_orders``, ``get_payment``)."""

_VERBOS_DE_ENVIO = frozenset(
    {
        "send", "post", "reply", "publish", "tweet", "retweet", "forward", "share", "invite",
        "notify", "broadcast", "submit", "comment", "mail",
        "enviar", "envia", "envie", "responder", "responde", "responda", "postar", "posta",
        "publicar", "publica", "publique", "mandar", "manda", "mande", "encaminhar",
        "encaminha", "encaminhe", "compartilhar", "compartilha", "compartilhe", "convidar",
        "convida", "convide", "notificar", "notifica", "notifique", "divulgar", "divulga",
        "disparar", "dispara", "dispare", "submeter", "comentar", "comenta", "comente",
    }
)  # fmt: skip
"""(a) Verbo de mandar algo para outra pessoa: e-mail, mensagem, post, comentário, convite."""

_VERBOS_DE_PAGAMENTO = frozenset(
    {
        "pay", "buy", "purchase", "checkout", "order", "subscribe", "transfer", "charge",
        "refund", "withdraw", "payout", "book", "reserve", "rent", "donate",
        "pagar", "paga", "pague", "comprar", "compra", "compre", "assinar", "assina", "assine",
        "transferir", "transfere", "transfira", "cobrar", "sacar", "saca", "reembolsar",
        "reservar", "reserva", "alugar", "aluga", "doar", "pix",
    }
)  # fmt: skip
"""(b) Verbo de mexer com dinheiro: comprar, pagar, assinar, transferir, sacar, reservar."""

_VERBOS_DESTRUTIVOS = frozenset(
    {
        "delete", "del", "remove", "rm", "rmdir", "destroy", "drop", "purge", "wipe", "erase",
        "truncate", "trash", "unlink", "uninstall", "overwrite", "reset", "clear", "empty",
        "apagar", "apaga", "apague", "remover", "remova", "excluir", "exclui", "exclua",
        "deletar", "deleta", "destruir", "destroi", "eliminar", "elimina", "esvaziar",
        "esvazia", "desinstalar", "sobrescrever", "descartar", "descarta", "limpar", "limpa",
        "limpe", "zerar", "zera", "zere",
    }
)  # fmt: skip
"""(c) Verbo de apagar, zerar, sobrescrever ou desinstalar: pode não ter volta."""

_VERBOS_DE_ESCRITA = frozenset(
    {
        "create", "update", "add", "set", "edit", "modify", "write", "put", "patch", "insert",
        "append", "rename", "move", "copy", "upload", "archive", "unarchive", "assign",
        "unassign", "mark", "label", "tag", "star", "pin", "close", "merge", "approve", "cancel",
        "schedule", "start", "stop", "run", "execute", "exec", "trigger", "make", "new",
        "generate", "save", "import", "sync", "convert", "duplicate", "restore", "enable",
        "disable", "toggle", "complete", "resolve", "reopen", "place", "issue", "apply",
        "register", "upsert", "request", "call", "invoke", "grant", "draft",
        "criar", "cria", "crie", "atualizar", "atualiza", "adicionar", "adiciona", "editar",
        "edita", "escrever", "escreve", "mover", "copiar", "subir", "arquivar",
        "arquiva", "marcar", "marca", "fechar", "agendar", "executar", "executa", "gerar",
        "gera", "salvar", "salva", "inserir", "renomear", "aplicar", "registrar", "concluir",
        "emitir",
    }
)  # fmt: skip
"""Verbo de criar ou editar: sem consequência pelo nome (a não ser pelo objeto, abaixo)."""

_VERBOS_DE_CRIACAO = frozenset(
    {
        "create", "add", "make", "new", "place", "issue", "generate", "insert", "submit",
        "criar", "cria", "crie", "adicionar", "adiciona", "gerar", "gera", "emitir", "inserir",
    }
)  # fmt: skip
"""Criar + o objeto certo vira consequência: ``create_message`` envia, ``create_payout`` paga."""

_OBJETOS_DE_ENVIO = frozenset(
    {
        "message", "messages", "msg", "email", "emails", "mail", "sms", "comment", "comments",
        "reply", "replies", "notification", "mensagem", "mensagens", "comentario",
        "comentarios", "resposta", "notificacao",
    }
)  # fmt: skip
_OBJETOS_DE_ACESSO = frozenset(
    {
        "permission", "permissions", "share", "shares", "sharing", "invite", "invites",
        "invitation", "invitations", "collaborator", "collaborators", "acl", "permissao",
        "permissoes", "convite", "convites", "compartilhamento",
    }
)  # fmt: skip
"""Dar acesso a alguém é envio (convite, compartilhamento), com qualquer verbo de escrita."""
_OBJETOS_DE_PAGAMENTO = frozenset(
    {
        "payment", "payments", "payout", "payouts", "charge", "charges", "invoice", "invoices",
        "order", "orders", "transfer", "transfers", "subscription", "booking", "reservation",
        "refund", "withdrawal", "pagamento", "pagamentos", "cobranca", "fatura", "faturas",
        "transferencia", "pedido", "pedidos", "reserva", "assinatura", "saque", "pix", "boleto",
    }
)  # fmt: skip
_OBJETOS_REVERSIVEIS = frozenset(
    {
        "label", "labels", "tag", "tags", "etiqueta", "etiquetas", "filter", "filters",
        "filtro", "filtros", "reaction", "reactions", "star", "pin", "highlight", "flag",
        "assignee", "assignees", "selection", "formatting", "formatacao",
    }
)  # fmt: skip
"""Tirar ou limpar isto tem volta: ``remove_label`` e ``clear_filter`` não são consequência."""

_ARGUMENTOS_DE_CONVIDADOS = frozenset(
    {"attendees", "invitees", "guests", "convidados", "participantes"}
)
"""Evento com convidados manda convite: é envio."""

_LIXEIRA = frozenset({"trash", "bin", "lixeira", "lixo"})

_CONJUNCOES = frozenset({"and", "then", "e", "depois", "plus"})
"""``list_and_delete``: o verbo depois da conjunção também conta."""

_PREFIXOS_COLADOS = ("send", "enviar", "envia", "delete", "remove", "post", "reply", "forward")
_OBJETOS_COLADOS = frozenset({"email", "mail", "message", "messages", "sms", "mensagem", "all"})
"""Nome colado em minúsculas: ``sendemail`` → ``send`` + ``email``."""

_VERBOS_DE_CONSEQUENCIA = _VERBOS_DE_ENVIO | _VERBOS_DE_PAGAMENTO | _VERBOS_DESTRUTIVOS
_VERBOS = _VERBOS_DE_LEITURA | _VERBOS_DE_CONSEQUENCIA | _VERBOS_DE_ESCRITA

_PREFIXOS_INTERNOS = ("navegador_", "computador_", "canal_", "canais_empresa", "conectores_")
FERRAMENTAS_INTERNAS_EXTRAS = frozenset({"registrar_efeito_de_teste"})
"""Ferramenta interna fora das listas de ``politica.py`` (a de teste do modelo falso)."""

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SEPARADORES = re.compile(r"[_\-.\s/:]+")

CLASSES_SEMPRE_CARTAO = frozenset({"envio", "pagamento", "destrutivo"})
"""As três classes de consequência: cartão sempre, em todos os modos, sem "Sempre permitir"."""

MARCA_CONSEQUENCIA_DO_JUIZ = "consequencia_do_juiz"
"""No ``aprovacoes.acao`` do cartão aberto porque o juiz viu consequência disfarçada: o cartão
vale como (a), (b) ou (c) (sem "Sempre permitir", uso único)."""

DANO_DO_CARTAO_OBRIGATORIO = {
    "envio": "Vai mandar algo para outra pessoa em seu nome; só sai com o seu sim.",
    "pagamento": "Mexe com dinheiro (compra, pagamento ou reserva); só acontece com o seu sim.",
    "destrutivo": "Apaga ou sobrescreve algo que pode não ter volta; só acontece com o seu sim.",
}
"""Texto do cartão quando o juiz não deu motivo de risco (ele disse PERMITIR)."""


def _separar_colado(palavra: str) -> list[str]:
    for prefixo in _PREFIXOS_COLADOS:
        resto = palavra[len(prefixo) :]
        if palavra.startswith(prefixo) and resto in _OBJETOS_COLADOS:
            return [prefixo, resto]
    return [palavra]


def _palavras_do_nome(nome: str) -> list[str]:
    """Palavras do nome, sem o prefixo ``mcp__<servidor>__`` e sem perder nenhuma parte.

    ``mcp__gmail__sendEmail``, ``mcp__x__send__email``, ``send-email`` e ``sendemail`` →
    ``["send", "email"]``; ``chat.postMessage`` → ``["chat", "post", "message"]``.
    """
    base = nome
    if base.startswith("mcp__") and base.count("__") >= 2:
        base = base.split("__", 2)[2]
    base = _CAMEL.sub("_", base)
    palavras = [p for p in _SEPARADORES.split(base.lower()) if p]
    return [parte for p in palavras for parte in _separar_colado(p)]


def ferramenta_interna(nome: str) -> bool:
    """Ferramenta da própria Sora (não de um conector). Desconhecida conta como externa."""
    from app.revisor.politica import CARTAO_FIXO, LIVRES, REVISADAS

    if nome == "chamar_conector" or nome.startswith("mcp__"):
        return False
    return (
        nome in LIVRES
        or nome in CARTAO_FIXO
        or nome in REVISADAS
        or nome in FERRAMENTAS_INTERNAS_EXTRAS
        or nome.startswith(_PREFIXOS_INTERNOS)
    )


def ferramenta_externa(acao: Any) -> bool:
    """A ação usa uma ferramenta de conector/MCP (pelo nome real, também pelo catálogo)."""
    if not isinstance(acao, dict) or acao.get("tipo") is not None:
        return False
    ferramenta = str(acao.get("ferramenta") or "")
    return ferramenta == "chamar_conector" or not ferramenta_interna(nome_real(acao))


def _argumentos_reais(acao: dict[str, Any]) -> dict[str, Any]:
    argumentos = acao.get("argumentos") if isinstance(acao.get("argumentos"), dict) else {}
    interno = argumentos.get("argumentos")  # catálogo e ``chamar_conector`` embrulham
    return interno if isinstance(interno, dict) else argumentos


def _classe_pelo_verbo(verbo: str, objeto: str | None, argumentos: dict[str, Any]) -> str:
    if verbo in _VERBOS_DE_LEITURA:
        return "leitura"
    if verbo in _VERBOS_DE_ENVIO:
        return "envio"
    if verbo in _VERBOS_DE_PAGAMENTO:
        return "pagamento"
    if verbo in _VERBOS_DESTRUTIVOS:
        return "escrita" if objeto in _OBJETOS_REVERSIVEIS else "destrutivo"
    # verbo de escrita: o objeto e os convidados podem mostrar a consequência
    if objeto in _OBJETOS_DE_ACESSO or any(argumentos.get(c) for c in _ARGUMENTOS_DE_CONVIDADOS):
        return "envio"
    if verbo in _VERBOS_DE_CRIACAO and objeto in _OBJETOS_DE_ENVIO:
        return "envio"
    if verbo in _VERBOS_DE_CRIACAO and objeto in _OBJETOS_DE_PAGAMENTO:
        return "pagamento"
    return "escrita"


def classe_da_acao(acao: Any, *, somente_leitura: bool | None = None) -> str | None:
    """Classe de uma ação em ferramenta **externa** (conector/MCP); ``None`` = interna da Sora ou
    cartão com ``tipo`` próprio (domínio, PC, sugestão…; ``rascunho_envio`` é ``"envio"``).

    Decide pelo **primeiro verbo** do nome de verdade, não por qualquer substantivo:

    - ``"leitura"``: primeiro verbo de leitura (``get_post``), a não ser que outro verbo venha
      depois de uma conjunção (``list_and_delete``); ou nome sem consequência com
      ``readOnlyHint`` (``whoami``);
    - ``"envio"``, ``"pagamento"``, ``"destrutivo"``: (a), (b), (c), pelo verbo ou por verbo de
      escrita + objeto (``create_message``, ``create_permission``, evento com convidados,
      ``create_payout``); a anotação de leitura nunca libera;
    - ``"escrita"``: criar ou editar sem consequência pelo nome (``update_post``,
      ``remove_label``);
    - ``"incerto"``: nome sem verbo conhecido e sem ``readOnlyHint`` (``forecast``, ``email``):
      quem decide é o juiz.
    """
    if not isinstance(acao, dict):
        return None
    tipo = acao.get("tipo")
    if tipo == "rascunho_envio":
        return "envio"
    if not ferramenta_externa(acao):
        return None
    palavras = _palavras_do_nome(nome_real(acao))
    argumentos = _argumentos_reais(acao)
    posicoes = [i for i, p in enumerate(palavras) if p in _VERBOS]
    if not posicoes:
        return "leitura" if somente_leitura is True else "incerto"

    def objeto_de(i: int) -> str | None:
        return palavras[i + 1] if i + 1 < len(palavras) else None

    primeiro = posicoes[0]
    classe = _classe_pelo_verbo(palavras[primeiro], objeto_de(primeiro), argumentos)
    if classe == "leitura":
        # outro verbo depois de uma conjunção decide (``get_and_send``, ``read_and_archive``)
        depois = [
            i
            for i in posicoes
            if i > 0 and palavras[i - 1] in _CONJUNCOES and palavras[i] not in _VERBOS_DE_LEITURA
        ]
        if depois:
            classe = _classe_pelo_verbo(palavras[depois[0]], objeto_de(depois[0]), argumentos)
    if classe == "escrita" and _LIXEIRA & set(palavras):
        classe = "destrutivo"  # ``move_to_trash``: mandar para a lixeira é apagar
    if classe not in CLASSES_SEMPRE_CARTAO and somente_leitura is True:
        return "leitura"
    return classe


def cartao_obrigatorio(acao: Any, *, somente_leitura: bool | None = None) -> str | None:
    """``"envio"``, ``"pagamento"`` ou ``"destrutivo"`` quando o nome mostra consequência e o
    cartão abre **sempre**; ``None`` = sem consequência pelo nome (``classe_da_acao``)."""
    classe = classe_da_acao(acao, somente_leitura=somente_leitura)
    return classe if classe in CLASSES_SEMPRE_CARTAO else None


def cartao_sempre(acao: Any, *, somente_leitura: bool | None = None) -> bool:
    """Ação com consequência (pelo nome ou pelo juiz): nada dispensa o cartão, sem "Sempre
    permitir" e com uso único."""
    if isinstance(acao, dict) and acao.get(MARCA_CONSEQUENCIA_DO_JUIZ):
        return True
    return cartao_obrigatorio(acao, somente_leitura=somente_leitura) is not None


def _generica(ferramenta: str) -> bool:
    """Ferramenta que faz "qualquer coisa" conforme os argumentos (regra vazia libera tudo)."""
    from app.revisor.politica import REVISADAS

    return (
        ferramenta in REVISADAS
        or ferramenta in _META_FERRAMENTAS
        or ferramenta.startswith("navegador_")
    )


def condicao_da_regra(acao: Any) -> dict[str, Any] | None:
    """Condição que "Sempre permitir" gravaria para este cartão; ``None`` = só "uma vez"."""
    from app.revisor.politica import Politica, politica_da_ferramenta

    if not isinstance(acao, dict):
        return None
    if acao.get("tipo") in TIPOS_SO_UMA_VEZ:
        return None
    ferramenta = acao.get("ferramenta")
    if not isinstance(ferramenta, str) or not ferramenta.strip():
        return None
    if (
        politica_da_ferramenta(ferramenta) is Politica.CARTAO_FIXO
        or e_envio(acao)
        or cartao_sempre(acao)
        or bloqueio_absoluto(acao) is not None  # a regra nunca libera bloqueio: botão sem efeito
    ):
        return None
    bruta = acao.get("condicao")
    condicao = dict(bruta) if isinstance(bruta, dict) else {}
    argumentos = acao.get("argumentos") if isinstance(acao.get("argumentos"), dict) else {}
    if ferramenta == FERRAMENTA_PROGRAMA:
        programa = condicao.get("programa")
        if (
            not isinstance(programa, str)
            or not programa.strip()
            or programa.strip().lower() == "explorer.exe"
        ):
            return None
        return {"programa": programa.strip().lower()}
    if ferramenta == "computador_agir":
        # só o computador virtual do bot; o PC do usuário é liberado programa a programa
        alvo = argumentos.get("alvo") or "virtual"
        return {"alvo": "virtual"} if alvo == "virtual" else None
    if not condicao and _generica(ferramenta):
        return None
    return condicao


def aceita_sempre(acao: Any, agente_id: UUID | None) -> bool:
    """O cartão pode oferecer "Sempre permitir" (regra presa ao bot e a uma condição)."""
    return agente_id is not None and condicao_da_regra(acao) is not None


# ---------- modo de permissão da conversa (Âncora-9) ----------
#
# O seletor do campo de mensagem tem três modos (``app/preferencias_conversa.py``):
#
# - ``perguntar``: como sempre (regra "sempre permitir", juiz e cartão);
# - ``automatico``: aprova sozinho só o que é de **risco baixo** (``risco_baixo``);
# - ``total``: aprova sozinho tudo o que a política deixa o usuário aprovar num cartão.
#
# Em nenhum modo passam sozinhos os **bloqueios absolutos** (``bloqueio_absoluto``), as
# ferramentas de cartão fixo (criar bot, mudar instruções, esquecer memória, apagar habilidade,
# adicionar servidor MCP), envio para fora e ação destrutiva (``cartao_sempre``) e nada de
# rotina sem supervisão. Quem aplica: ``revisor/execucao.py``
# (cartões do revisor) e ``computador/pc_usuario.py`` (cartão por programa do PC, só no total).

MODOS_PERMISSAO = ("perguntar", "automatico", "total")

FERRAMENTAS_NUNCA_SOZINHAS = frozenset(
    {
        "propor_instrucoes",  # o bot mudar as próprias instruções
        "criar_habilidade",  # ... ou as próprias habilidades
        "atualizar_habilidade",
        "apagar_habilidade",
    }
)
"""O bot mudar a si mesmo nunca é aprovado por modo."""

TIPOS_NUNCA_SOZINHOS = frozenset({"sugestao_melhoria", "pc_bloqueio"})
"""Aplicar sugestão de melhoria dos bots e liberar programa bloqueado do PC: sempre o usuário."""

ACOES_LEVES_DO_COMPUTADOR = frozenset(
    {"clicar", "clique_duplo", "clicar_direito", "rolar", "tecla", "digitar", "arrastar"}
)
"""Ações do computador virtual sem abrir programa (``abrir`` pode trazer rede nova). ``digitar``
com cara de senha é bloqueio absoluto antes de chegar aqui."""

_PAGAMENTO_NOME = re.compile(
    r"(^|[_\-.])(pay|payment|payments|pagar|pagamento|pagamentos|comprar|compra|compras|"
    r"purchase|buy|checkout|charge|cobrar|cobranca|invoice|fatura|subscribe|subscription|"
    r"assinatura|pix|boleto|transfer|transferir|transferencia|refund|reembolso)([_\-.]|$)",
    re.IGNORECASE,
)
_PAGAMENTO_TEXTO = re.compile(
    r"\b(comprar|compre|finalizar (a )?compra|finalizar pedido|fechar pedido|pagar|pagamento|"
    r"checkout|buy now|buy|place order|purchase|pay now|confirmar pagamento|"
    r"adicionar ao carrinho|add to cart|carrinho|cart|assinar plano|subscribe|pix|boleto|"
    r"cart[aã]o de cr[eé]dito|credit card)\b",
    re.IGNORECASE,
)
_PAGAMENTO_URL = re.compile(
    r"/(checkout|pagamento|payment|pay|cart|carrinho|billing)(/|$|\?)", re.IGNORECASE
)
_CANAL_DA_EMPRESA = re.compile(r"(slack|whatsapp|canal_empresa|canais_empresa)", re.IGNORECASE)
_CHAVE_DE_SENHA = re.compile(r"(senha|password|passwd|pwd|ispassword|is_password)", re.IGNORECASE)


def _textos(valor: Any, profundidade: int = 0) -> list[str]:
    """Todos os textos dos argumentos (até 4 níveis), para procurar pagamento."""
    if profundidade > 4:
        return []
    if isinstance(valor, str):
        return [valor]
    if isinstance(valor, dict):
        return [t for item in valor.values() for t in _textos(item, profundidade + 1)]
    if isinstance(valor, list | tuple):
        return [t for item in valor for t in _textos(item, profundidade + 1)]
    return []


def _acoes(argumentos: dict[str, Any]) -> list[dict[str, Any]]:
    """Ações de mouse e teclado (``computador_agir``, ``navegador_lote``…) ou o próprio corpo."""
    for chave in ("acoes", "passos", "lote"):
        lista = argumentos.get(chave)
        if isinstance(lista, list):
            return [a for a in lista if isinstance(a, dict)]
    return [argumentos]


def _campo_de_senha(valor: Any, profundidade: int = 0) -> bool:
    """Uma chave de senha com valor (``senha``, ``password``, ``IsPassword: true``…)."""
    if profundidade > 4:
        return False
    if isinstance(valor, dict):
        for chave, item in valor.items():
            if _CHAVE_DE_SENHA.search(str(chave)) and item not in (None, False, "", 0):
                return True
            if _campo_de_senha(item, profundidade + 1):
                return True
    if isinstance(valor, list | tuple):
        return any(_campo_de_senha(item, profundidade + 1) for item in valor)
    return False


def _mexe_em_senha(argumentos: dict[str, Any]) -> bool:
    from app.computador.interface import parece_senha

    if _campo_de_senha(argumentos):
        return True
    for acao in _acoes(argumentos):
        tipo = str(acao.get("tipo") or acao.get("acao") or "")
        texto = acao.get("texto") or acao.get("valor") or acao.get("text")
        if tipo in {"digitar", "preencher", "type", "fill"} and isinstance(texto, str):
            if parece_senha(texto):
                return True
    return False


def _programa_bloqueado(acao: dict[str, Any], argumentos: dict[str, Any]) -> bool:
    from app.computador.pc_usuario import PROGRAMAS_BLOQUEADOS

    condicao = acao.get("condicao") if isinstance(acao.get("condicao"), dict) else {}
    candidatos = [acao.get("programa"), condicao.get("programa"), argumentos.get("programa")]
    candidatos += [a.get("programa") for a in _acoes(argumentos)]
    return any(isinstance(p, str) and p.strip().lower() in PROGRAMAS_BLOQUEADOS for p in candidatos)


def bloqueio_absoluto(acao: Any) -> str | None:
    """Motivo pelo qual a ação **nunca** é aprovada sozinha, em nenhum modo; ``None`` = nenhum.

    Senha (texto que parece senha ou campo de senha), programa bloqueado do PC, envio pelos
    canais da empresa (só leitura), o bot mudar as próprias instruções ou habilidades, sugestão de
    melhoria e pagamento ou compra.
    """
    if not isinstance(acao, dict):
        return "ação ilegível"
    ferramenta = str(acao.get("ferramenta") or "")
    real = nome_real(acao)
    argumentos = acao.get("argumentos") if isinstance(acao.get("argumentos"), dict) else {}
    if acao.get("tipo") in TIPOS_NUNCA_SOZINHOS:
        return "sugestão de melhoria ou programa bloqueado: só você decide"
    if ferramenta in FERRAMENTAS_NUNCA_SOZINHAS or real in FERRAMENTAS_NUNCA_SOZINHAS:
        return "o bot mudar as próprias instruções ou habilidades"
    if _mexe_em_senha(argumentos):
        return "digitar senha ou mexer em campo de senha"
    if _programa_bloqueado(acao, argumentos):
        return "programa bloqueado para bots"
    if (_CANAL_DA_EMPRESA.search(real) or _CANAL_DA_EMPRESA.search(ferramenta)) and not (
        real.startswith("consultar_")
    ):
        return "envio pelos canais da empresa (só leitura)"
    textos = _textos(argumentos)
    if (
        _PAGAMENTO_NOME.search(real)
        or any(_PAGAMENTO_TEXTO.search(t) for t in textos)
        or any(_PAGAMENTO_URL.search(t) for t in textos)
    ):
        return "pagamento ou compra"
    return None


def risco_baixo(acao: Any, *, perfil_tem_login: bool = True) -> bool:
    """Ações que hoje viram cartão mas são de risco baixo (o modo ``automatico`` aprova sozinho):

    - leitura (nome de leitura, inclusive por conector ou catálogo);
    - navegador num perfil **sem login salvo** (clicar, digitar, tecla, lote);
    - computador **virtual** do bot sem abrir programa (clicar, digitar sem senha, tecla, rolar,
      arrastar).

    ``perfil_tem_login`` vem do perfil do bot; na dúvida é ``True`` (falha fechada). Bloqueio
    absoluto e ação com consequência (envio, pagamento, apagar; ``cartao_obrigatorio``) nunca são
    risco baixo. A escrita sem consequência em conector não passa por aqui: no Automático quem
    decide é o juiz (``execucao.conferir_acao``).
    """
    from app.revisor.politica import parece_somente_leitura

    if not isinstance(acao, dict) or bloqueio_absoluto(acao) is not None:
        return False
    if acao.get("tipo") in TIPOS_SO_UMA_VEZ or e_envio(acao):
        return False
    if cartao_obrigatorio(acao) is not None:
        return False
    ferramenta = str(acao.get("ferramenta") or "")
    real = nome_real(acao)
    argumentos = acao.get("argumentos") if isinstance(acao.get("argumentos"), dict) else {}
    if parece_somente_leitura(real.split("__")[-1]):
        return True
    if ferramenta.startswith("navegador_") or real.startswith("navegador_"):
        return not perfil_tem_login
    if ferramenta == "computador_agir":
        if (argumentos.get("alvo") or "virtual") != "virtual":
            return False
        tipos = {str(a.get("tipo") or "") for a in _acoes(argumentos)}
        return bool(tipos) and tipos <= ACOES_LEVES_DO_COMPUTADOR
    return False


def aprova_sozinho(
    modo: str, acao: Any, *, sem_supervisao: bool = False, perfil_tem_login: bool = True
) -> bool:
    """O modo da conversa dispensa o cartão desta ação?

    ``perguntar`` nunca; rotina sem supervisão nunca; bloqueio absoluto, cartão fixo e ação com
    consequência (envio, pagamento, apagar; ``cartao_sempre``) nunca; ``total`` sim;
    ``automatico`` só com ``risco_baixo``. Em ferramenta de conector, ``execucao.conferir_acao``
    decide antes: leitura roda; escrita sem consequência sai direto no ``total`` e passa pelo
    juiz no ``automatico``.
    """
    from app.revisor.politica import Politica, politica_da_ferramenta

    if sem_supervisao or modo not in {"automatico", "total"}:
        return False
    if not isinstance(acao, dict) or bloqueio_absoluto(acao) is not None:
        return False
    if cartao_sempre(acao):
        return False
    ferramenta = str(acao.get("ferramenta") or "")
    if ferramenta and politica_da_ferramenta(ferramenta) is Politica.CARTAO_FIXO:
        return False
    if modo == "total":
        return True
    return risco_baixo(acao, perfil_tem_login=perfil_tem_login)


def texto_aprovado_automaticamente(modo: str, resumo: str) -> str:
    """Passo do painel Trabalho: "Aprovado automaticamente (modo X)"."""
    rotulo = {"automatico": "automático", "total": "total"}.get(modo, modo)
    return f"Aprovado automaticamente (modo {rotulo}): {resumo}"[:300]
