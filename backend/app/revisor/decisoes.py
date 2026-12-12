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
    """O cartão é de envio externo (Enviar/Descartar).

    Ferramenta de conector: pela classificação (``classe_da_acao``); ``update_post`` é "Aprovar
    ação", ``create_message`` é "Revisar envio". Ferramenta interna: pelo nome (``_ENVIO``)."""
    if acao.get("tipo") == "rascunho_envio":
        return True
    if acao.get("tipo") == "aprovar_dominio" or acao.get("ferramenta") == "propor_instrucoes":
        return False
    if ferramenta_externa(acao):
        return classe_da_acao(acao) == "envio"
    return bool(_ENVIO.search(nome_real(acao)))


# ---------- cartão obrigatório: ação com consequência ----------
#
# Decisão do Heitor de 2026-12-11, refinada no ``STATUS.md`` (820bbbe) e nas revisões do PR #19.
# Em ferramenta **externa** (conector/MCP), ``classe_da_acao`` dá uma de seis classes:
#
# - ``leitura``: nunca pede cartão;
# - (a) ``envio``: mandar para outra pessoa (e-mail, mensagem, post, comentário, convite,
#   compartilhamento, acesso); (b) ``pagamento``: comprar, pagar, assinar, transferir, reservar;
#   (c) ``destrutivo``: apagar, zerar, encerrar. As três abrem o cartão **sempre**, em todos os
#   modos e sem "Sempre permitir"; nem o juiz, nem o "Acesso total", nem uma regra, nem o
#   ``readOnlyHint`` liberam;
# - ``escrita``: verbo de escrita conhecido sem consequência (criar ou editar conteúdo próprio);
# - ``incerto``: o resto (verbo desconhecido, nome sem verbo, executor genérico sem pista nos
#   argumentos): quem decide se há consequência disfarçada é o juiz.
#
# O que cada modo faz com ``escrita`` e ``incerto`` está em ``execucao.conferir_acao``. Ferramenta
# **interna** da Sora (pendências, memória, mensagens entre bots, canais de equipe…) segue a
# política dela (``politica.py``).

_VERBOS_DE_LEITURA = frozenset(
    {
        "get", "list", "search", "find", "read", "fetch", "query", "view", "describe", "show",
        "lookup", "retrieve", "count", "check", "download", "export", "inspect", "preview",
        "buscar", "busca", "listar", "lista", "ler", "obter", "consultar", "consulta", "ver",
        "pesquisar", "pesquisa", "procurar", "procura", "mostrar", "contar", "baixar",
    }
)  # fmt: skip
"""Verbo de leitura. Primeiro verbo de leitura faz da ferramenta uma leitura (``get_post``),
salvo verbo de consequência depois de conjunção (``get_and_send``), destino de envio
(``export_report_to_email``) ou argumentos de executor (``query`` com ``DELETE``)."""

_VERBOS_DE_ENVIO = frozenset(
    {
        "send", "post", "reply", "publish", "tweet", "retweet", "forward", "share", "invite",
        "notify", "broadcast", "submit", "comment", "mail", "email", "message", "dm", "text",
        "dispatch", "deliver", "announce", "blast", "autoreply", "unpublish",
        # PT-BR
        "enviar", "envia", "envie", "responder", "responde", "responda", "postar", "posta",
        "publicar", "publica", "publique", "mandar", "manda", "mande", "encaminhar",
        "encaminha", "encaminhe", "compartilhar", "compartilha", "compartilhe", "convidar",
        "convida", "convide", "notificar", "notifica", "notifique", "divulgar", "divulga",
        "disparar", "dispara", "dispare", "submeter", "comentar", "comenta", "comente",
        # ES, FR, DE, IT
        "envoyer", "envoie", "senden", "sende", "invia", "inviare", "publier",
        "veroffentlichen", "pubblica",
    }
)  # fmt: skip
"""(a) Verbo de mandar algo para outra pessoa."""

_VERBOS_DE_PAGAMENTO = frozenset(
    {
        "pay", "buy", "purchase", "checkout", "order", "subscribe", "transfer", "charge",
        "refund", "withdraw", "payout", "book", "reserve", "rent", "donate", "wire", "tip",
        "fund", "acquire",
        "pagar", "paga", "pague", "comprar", "compra", "compre", "assinar", "assina", "assine",
        "transferir", "transfere", "transfira", "cobrar", "sacar", "saca", "reembolsar",
        "reservar", "reserva", "alugar", "aluga", "doar",
        "payer", "bezahlen", "zahlen", "pagare",
    }
)  # fmt: skip
"""(b) Verbo de mexer com dinheiro."""

_VERBOS_DESTRUTIVOS = frozenset(
    {
        "delete", "del", "remove", "rm", "rmdir", "destroy", "drop", "purge", "wipe", "erase",
        "truncate", "trash", "unlink", "uninstall", "overwrite", "reset", "clear", "empty",
        "nuke", "obliterate", "expunge", "shred", "terminate", "deactivate", "flushall",
        "flushdb", "prune", "revoke", "unsubscribe",
        "apagar", "apaga", "apague", "remover", "remova", "excluir", "exclui", "exclua",
        "deletar", "deleta", "destruir", "destroi", "eliminar", "elimina", "esvaziar",
        "esvazia", "desinstalar", "sobrescrever", "descartar", "descarta", "limpar", "limpa",
        "limpe", "zerar", "zera", "zere", "encerrar", "encerra", "desativar", "desativa",
        "supprimer", "supprime", "loeschen", "löschen", "loschen", "borrar", "borra",
        "eliminare", "cancellare",
    }
)  # fmt: skip
"""(c) Verbo de apagar, zerar, encerrar ou sobrescrever: pode não ter volta."""

_AMBIGUOS = frozenset(
    {
        "post", "order", "comment", "share", "transfer", "book", "charge", "reply", "message",
        "email", "mail", "text", "tip", "fund", "wire", "dm", "refund", "payout", "tweet",
        "clear", "empty", "reset", "drop", "trash", "rent", "reserve", "reserva", "compra",
        "lista", "busca", "consulta", "pesquisa", "procura", "paga", "manda", "posta",
        "deliver", "announce", "blast", "check", "count", "show", "view", "export", "status",
    }
)  # fmt: skip
"""Palavra que também é substantivo (``update_post``, ``update_order_status``): só conta como
verbo na posição de verbo (a primeira, ou logo depois de uma conjunção)."""

_VERBOS_DE_ESCRITA = frozenset(
    {
        "create", "update", "add", "set", "edit", "modify", "write", "put", "patch", "insert",
        "append", "rename", "move", "copy", "upload", "archive", "unarchive", "assign",
        "unassign", "mark", "label", "tag", "star", "pin", "unpin", "merge", "approve",
        "complete", "resolve", "reopen", "make", "new", "generate", "save", "import", "sync",
        "convert", "duplicate", "restore", "enable", "toggle", "place", "issue", "apply",
        "register", "upsert", "grant", "draft", "schedule", "close", "cancel", "start", "stop",
        "push", "format", "sort", "resize", "crop", "translate", "summarize",
        "criar", "cria", "crie", "atualizar", "atualiza", "adicionar", "adiciona", "editar",
        "edita", "escrever", "escreve", "mover", "copiar", "subir", "arquivar", "arquiva",
        "marcar", "marca", "fechar", "agendar", "gerar", "gera", "salvar", "salva", "inserir",
        "renomear", "aplicar", "registrar", "concluir", "emitir",
    }
)  # fmt: skip
"""Verbo de criar ou editar conteúdo próprio ("escrita comum"), sem consequência pelo nome."""

_VERBOS_DE_CRIACAO = frozenset(
    {
        "create", "add", "make", "new", "place", "issue", "generate", "insert", "submit",
        "schedule", "push", "set", "start",
        "criar", "cria", "crie", "adicionar", "adiciona", "gerar", "gera", "emitir", "inserir",
        "agendar",
    }
)  # fmt: skip
"""Criar + o objeto certo vira consequência: ``create_message`` envia, ``create_payout`` paga."""

_OBJETOS_DE_ENVIO = frozenset(
    {
        "message", "messages", "msg", "email", "emails", "mail", "sms", "comment", "comments",
        "reply", "replies", "notification", "notifications", "post", "posts", "tweet",
        "tweets", "status", "campaign", "newsletter", "call", "broadcast", "dm", "autoreply",
        "mensagem", "mensagens", "comentario", "comentarios", "resposta", "notificacao",
        "campanha", "publicacao",
    }
)  # fmt: skip
_OBJETOS_DE_ACESSO = frozenset(
    {
        "permission", "permissions", "share", "shares", "sharing", "invite", "invites",
        "invitation", "invitations", "collaborator", "collaborators", "acl", "member",
        "members", "access", "public", "permissao", "permissoes", "convite", "convites",
        "compartilhamento", "membro", "membros", "acesso", "publico", "publica",
    }
)  # fmt: skip
"""Dar acesso a alguém é envio (convite, compartilhamento), com qualquer verbo de escrita."""
_OBJETOS_DE_PAGAMENTO = frozenset(
    {
        "payment", "payments", "payout", "payouts", "charge", "charges", "invoice", "invoices",
        "order", "orders", "transfer", "transfers", "subscription", "booking", "reservation",
        "refund", "withdrawal", "purchase", "pagamento", "pagamentos", "cobranca", "fatura",
        "faturas", "transferencia", "pedido", "pedidos", "reserva", "assinatura", "saque",
        "pix", "boleto",
    }
)  # fmt: skip
_OBJETOS_DESTRUTIVOS = frozenset({"account", "conta", "workspace", "organization", "database"})
"""Fechar ou cancelar isto é destrutivo (``close_account``)."""
_OBJETOS_FORTES_DE_ENVIO = frozenset({"comment", "comments", "comentario", "tweet", "autoreply"})
"""Envio em qualquer posição (``add_issue_comment``, ``set_auto_reply``), salvo leitura."""
_OBJETOS_REVERSIVEIS = frozenset(
    {
        "label", "labels", "tag", "tags", "etiqueta", "etiquetas", "filter", "filters",
        "filtro", "filtros", "reaction", "reactions", "star", "pin", "highlight", "flag",
        "assignee", "assignees", "selection", "formatting", "formatacao", "draft",
    }
)  # fmt: skip
"""Tirar ou limpar isto tem volta: ``remove_label`` e ``clear_filter`` não são consequência."""

_DESTINOS_DE_ENVIO = frozenset(
    {"email", "mail", "sms", "slack", "whatsapp", "telegram", "phone", "fax", "twitter"}
)
"""``export_report_to_email``: "to"/"para"/"via" + um destes é envio."""
_PREPOSICOES = frozenset({"to", "para", "via", "by", "por"})

_ARGUMENTOS_DE_CONVIDADOS = frozenset(
    {
        "attendees", "invitees", "guests", "participants", "attendee_emails", "attendeeemails",
        "convidados", "participantes", "recipients", "destinatarios",
    }
)  # fmt: skip
"""Evento (ou qualquer escrita) com convidados ou destinatários manda algo: é envio."""

_CONJUNCOES = frozenset({"and", "then", "e", "depois", "plus", "y", "et", "und"})
_LIXEIRA = frozenset({"trash", "bin", "lixeira", "lixo"})

_JUNCOES = {("check", "out"): "checkout", ("auto", "reply"): "autoreply"}
_PREFIXOS_COLADOS = ("send", "enviar", "envia", "delete", "remove", "post", "reply", "forward")
_OBJETOS_COLADOS = frozenset({"email", "mail", "message", "messages", "sms", "mensagem", "all"})
"""Nome colado em minúsculas: ``sendemail`` → ``send`` + ``email``."""

_VERBOS_DE_CONSEQUENCIA = _VERBOS_DE_ENVIO | _VERBOS_DE_PAGAMENTO | _VERBOS_DESTRUTIVOS
_VERBOS = _VERBOS_DE_LEITURA | _VERBOS_DE_CONSEQUENCIA | _VERBOS_DE_ESCRITA

# executores genéricos: o que fazem está nos argumentos (SQL, HTTP, comando)
_PALAVRAS_DE_SQL = frozenset({"sql", "query", "queries", "statement", "mysql", "postgres", "db"})
_PALAVRAS_DE_HTTP = frozenset({"http", "https", "request", "requests", "fetch", "curl", "api"})
_VERBOS_DE_EXECUTOR = frozenset({"run", "execute", "exec", "invoke", "call", "eval"})
_SQL_LEITURA = re.compile(r"^\s*(select|with|show|explain|describe|desc|pragma)\b", re.I)
_SQL_DESTRUTIVO = re.compile(r"\b(delete|drop|truncate)\b", re.I)
_SQL_UPDATE = re.compile(r"\bupdate\b", re.I)
_SQL_WHERE = re.compile(r"\bwhere\b", re.I)
_SQL_ESCRITA = re.compile(r"^\s*(insert|update|merge|upsert|replace|alter|create)\b", re.I)
_SQL_QUALQUER = re.compile(
    r"^\s*(select|with|show|explain|describe|desc|pragma|insert|update|delete|drop|truncate|"
    r"merge|upsert|replace|alter|create|grant|revoke)\b",
    re.I,
)
_HOSTS_DE_ENVIO = re.compile(
    r"(sendgrid|mailgun|mailchimp|mandrill|postmark|sparkpost|resend\.com|twilio|"
    r"hooks\.slack\.com|slack\.com/api/chat|api\.telegram|discord(app)?\.com/api/webhooks|"
    r"graph\.facebook\.com|whatsapp|amazonaws\.com/.*ses|/send|/messages)",
    re.I,
)
_HOSTS_DE_PAGAMENTO = re.compile(
    r"(api\.stripe\.com/v\d+/(charges|payouts|transfers|payment)|paypal|pagseguro|mercadopago"
    r"|/payments?|/checkout|/charges?)",
    re.I,
)
_METODOS_DE_LEITURA = frozenset({"get", "head", "options"})

_PREFIXOS_INTERNOS = ("navegador_", "computador_", "canal_", "canais_empresa", "conectores_")
FERRAMENTAS_INTERNAS_EXTRAS = frozenset({"registrar_efeito_de_teste"})
"""Ferramenta interna fora das listas de ``politica.py`` (a de teste do modelo falso)."""

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SEPARADORES = re.compile(r"[_\-.\s/:]+")

CLASSES_SEMPRE_CARTAO = frozenset({"envio", "pagamento", "destrutivo"})
"""As três classes de consequência: cartão sempre, em todos os modos, sem "Sempre permitir"."""

MARCA_CONSEQUENCIA_DO_JUIZ = "consequencia_do_juiz"
"""No ``aprovacoes.acao`` do cartão aberto porque o juiz viu (ou não pôde descartar) consequência
disfarçada: o cartão vale como (a), (b) ou (c) (sem "Sempre permitir", uso único)."""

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
    ``["send", "email"]``; ``chat.postMessage`` → ``["chat", "post", "message"]``;
    ``check_out`` → ``["checkout"]``.
    """
    base = nome
    if base.startswith("mcp__") and base.count("__") >= 2:
        base = base.split("__", 2)[2]
    base = _CAMEL.sub("_", base)
    palavras = [p for p in _SEPARADORES.split(base.lower()) if p]
    palavras = [parte for p in palavras for parte in _separar_colado(p)]
    juntas: list[str] = []
    for p in palavras:
        if juntas and (juntas[-1], p) in _JUNCOES:
            juntas[-1] = _JUNCOES[(juntas[-1], p)]
        else:
            juntas.append(p)
    return juntas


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


def _tem_convidados(valor: Any, profundidade: int = 0) -> bool:
    """Uma chave de convidados ou destinatários com valor, em qualquer nível (até 4)."""
    if profundidade > 4:
        return False
    if isinstance(valor, dict):
        for chave, item in valor.items():
            normal = re.sub(r"[^a-z]", "", str(chave).lower())
            if (
                normal in _ARGUMENTOS_DE_CONVIDADOS
                or str(chave).lower() in _ARGUMENTOS_DE_CONVIDADOS
            ) and item:
                return True
            if _tem_convidados(item, profundidade + 1):
                return True
    if isinstance(valor, list | tuple):
        return any(_tem_convidados(item, profundidade + 1) for item in valor)
    return False


def executor_generico(nome: str) -> bool:
    """Ferramenta que faz qualquer coisa conforme os argumentos: SQL, HTTP ou ``run_*``.

    Nunca oferece "Sempre permitir" (uma regra liberaria um ``DELETE`` futuro)."""
    palavras = set(_palavras_do_nome(nome))
    return bool(
        palavras & _PALAVRAS_DE_SQL
        or (
            palavras & _PALAVRAS_DE_HTTP
            and not palavras
            - _PALAVRAS_DE_HTTP
            - {"get", "post", "put", "patch", "delete", "send", "make"}
        )
        or (palavras & _VERBOS_DE_EXECUTOR)
    )


def _textos_dos_argumentos(valor: Any, profundidade: int = 0) -> list[str]:
    if profundidade > 4:
        return []
    if isinstance(valor, str):
        return [valor]
    if isinstance(valor, dict):
        return [
            t for item in valor.values() for t in _textos_dos_argumentos(item, profundidade + 1)
        ]
    if isinstance(valor, list | tuple):
        return [t for item in valor for t in _textos_dos_argumentos(item, profundidade + 1)]
    return []


def _classe_do_sql(sqls: list[str]) -> str:
    classes = []
    for sql in sqls:
        if _SQL_DESTRUTIVO.search(sql) or (_SQL_UPDATE.search(sql) and not _SQL_WHERE.search(sql)):
            classes.append("destrutivo")  # inclusive UPDATE em massa (sem WHERE)
        elif _SQL_LEITURA.match(sql):
            classes.append("leitura")
        elif _SQL_ESCRITA.match(sql):
            classes.append("escrita")
        else:
            classes.append("incerto")
    for classe in ("destrutivo", "incerto", "escrita"):
        if classe in classes:
            return classe
    return "leitura"


def _classe_do_executor(palavras: list[str], argumentos: dict[str, Any]) -> str | None:
    """Classe pelos argumentos de um executor genérico; ``None`` = não é executor com pista."""
    textos = _textos_dos_argumentos(argumentos)
    sqls = [t for t in textos if _SQL_QUALQUER.match(t)]
    if sqls:
        return _classe_do_sql(sqls)
    if set(palavras) & _PALAVRAS_DE_HTTP:
        metodo = ""
        for chave in ("method", "metodo", "http_method", "verb"):
            if isinstance(argumentos.get(chave), str):
                metodo = argumentos[chave].strip().lower()
        corpo = any(argumentos.get(c) for c in ("body", "json", "data", "payload", "form"))
        destino = " ".join(
            str(argumentos.get(c) or "") for c in ("url", "uri", "endpoint", "host", "path")
        ).strip()
        if not metodo:
            metodo = "post" if corpo else ("get" if destino else "")
        if metodo in _METODOS_DE_LEITURA:
            return "leitura"
        if metodo:
            if _HOSTS_DE_ENVIO.search(destino):
                return "envio"
            if _HOSTS_DE_PAGAMENTO.search(destino):
                return "pagamento"
            return "destrutivo" if metodo == "delete" else "escrita"
    return None


def _classe_pelo_verbo(verbo: str, objeto: str | None, argumentos: dict[str, Any]) -> str:
    if verbo in _VERBOS_DE_LEITURA:
        return "leitura"
    if verbo in _VERBOS_DE_ENVIO:
        return "envio"
    if verbo in _VERBOS_DE_PAGAMENTO:
        return "pagamento"
    if verbo in _VERBOS_DESTRUTIVOS:
        return "escrita" if objeto in _OBJETOS_REVERSIVEIS else "destrutivo"
    if verbo not in _VERBOS_DE_ESCRITA:
        return "incerto"
    # verbo de escrita: o objeto e os convidados podem mostrar a consequência
    if objeto in _OBJETOS_DE_ACESSO or _tem_convidados(argumentos):
        return "envio"
    if verbo in _VERBOS_DE_CRIACAO and objeto in _OBJETOS_DE_ENVIO:
        return "envio"
    if verbo in _VERBOS_DE_CRIACAO and objeto in _OBJETOS_DE_PAGAMENTO:
        return "pagamento"
    if verbo in {"close", "cancel", "fechar"} and objeto in _OBJETOS_DESTRUTIVOS:
        return "destrutivo"
    return "escrita"


def _primeira_consequencia(classes: list[str]) -> str | None:
    for classe in classes:
        if classe in CLASSES_SEMPRE_CARTAO:
            return classe
    return None


def classe_da_acao(acao: Any, *, somente_leitura: bool | None = None) -> str | None:
    """Classe de uma ação em ferramenta **externa** (conector/MCP); ``None`` = interna da Sora ou
    cartão com ``tipo`` próprio (domínio, PC, sugestão…; ``rascunho_envio`` é ``"envio"``).

    1. Executor genérico com pista nos argumentos (SQL, HTTP com método): a classe vem dos
       argumentos (``DELETE`` é destrutivo, ``POST`` no SendGrid é envio, ``SELECT`` é leitura).
    2. Verbo de consequência em **qualquer** posição é consequência (``save_and_publish``,
       ``create_and_send_invoice``); palavra que também é substantivo (``post``, ``order``) só
       conta na posição de verbo: a primeira ou logo depois de conjunção. Primeiro verbo de
       leitura só deixa contar o que vem depois de conjunção ou o destino de envio
       (``export_report_to_email``).
    3. Senão, pelo primeiro verbo e o objeto: leitura, escrita comum, envio por objeto
       (``create_message``, ``create_permission``, evento com convidados), pagamento por objeto
       (``create_payout``), destrutivo por objeto (``close_account``) ou ``incerto``.

    ``readOnlyHint`` só transforma em leitura nome sem nenhum verbo; nunca libera consequência.
    """
    if not isinstance(acao, dict):
        return None
    tipo = acao.get("tipo")
    if tipo == "rascunho_envio":
        return "envio"
    if not ferramenta_externa(acao):
        return None
    real = nome_real(acao)
    palavras = _palavras_do_nome(real)
    argumentos = _argumentos_reais(acao)

    pelo_executor = _classe_do_executor(palavras, argumentos)
    if pelo_executor is not None:
        return pelo_executor

    posicoes = [i for i, p in enumerate(palavras) if p in _VERBOS]
    if not posicoes:
        if set(palavras) & _OBJETOS_FORTES_DE_ENVIO:
            return "envio"
        if executor_generico(real):
            return "incerto"
        return "leitura" if somente_leitura is True else "incerto"

    def objeto_de(i: int) -> str | None:
        return palavras[i + 1] if i + 1 < len(palavras) else None

    def posicao_de_verbo(i: int) -> bool:
        return i == posicoes[0] or (i > 0 and palavras[i - 1] in _CONJUNCOES)

    primeiro = posicoes[0]
    leitura_primeiro = palavras[primeiro] in _VERBOS_DE_LEITURA
    candidatos: list[str] = []
    for i in posicoes:
        p = palavras[i]
        if leitura_primeiro and not (i > 0 and palavras[i - 1] in _CONJUNCOES):
            continue
        if p in _AMBIGUOS and not posicao_de_verbo(i):
            continue
        if p in _VERBOS_DE_CONSEQUENCIA:
            candidatos.append(_classe_pelo_verbo(p, objeto_de(i), argumentos))
    consequencia = _primeira_consequencia(candidatos)
    if consequencia is None and not leitura_primeiro:
        if set(palavras) & _OBJETOS_FORTES_DE_ENVIO:
            consequencia = "envio"
    if consequencia is None:
        for i, p in enumerate(palavras[:-1]):
            if p in _PREPOSICOES and palavras[i + 1] in _DESTINOS_DE_ENVIO:
                consequencia = "envio"  # ``export_report_to_email``
    if consequencia is not None:
        return consequencia

    classe = _classe_pelo_verbo(palavras[primeiro], objeto_de(primeiro), argumentos)
    if classe == "leitura":
        depois = [
            i
            for i in posicoes
            if i > 0 and palavras[i - 1] in _CONJUNCOES and palavras[i] not in _VERBOS_DE_LEITURA
        ]
        if depois:
            classe = _classe_pelo_verbo(palavras[depois[0]], objeto_de(depois[0]), argumentos)
    if (
        classe == "escrita"
        and palavras[primeiro] in {"move", "mover", "put"}
        and _LIXEIRA & set(palavras)
    ):
        classe = "destrutivo"  # ``move_to_trash``: mandar para a lixeira é apagar
    if classe == "escrita" and executor_generico(real):
        classe = "incerto"  # ``run_*`` sem pista nos argumentos: o juiz decide
    if classe in CLASSES_SEMPRE_CARTAO:
        return classe
    if somente_leitura is True and classe == "incerto" and not executor_generico(real):
        return "leitura"
    return classe


def cartao_obrigatorio(acao: Any, *, somente_leitura: bool | None = None) -> str | None:
    """``"envio"``, ``"pagamento"`` ou ``"destrutivo"`` quando a ação mostra consequência e o
    cartão abre **sempre**; ``None`` = sem consequência aparente (``classe_da_acao``)."""
    classe = classe_da_acao(acao, somente_leitura=somente_leitura)
    return classe if classe in CLASSES_SEMPRE_CARTAO else None


def cartao_sempre(acao: Any, *, somente_leitura: bool | None = None) -> bool:
    """Ação com consequência (pelo nome, pelos argumentos ou pelo juiz): nada dispensa o
    cartão, sem "Sempre permitir" e com uso único."""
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
        or (not ferramenta_interna(ferramenta) and executor_generico(ferramenta))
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
