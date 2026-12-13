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
        "summarize", "analyze", "explain", "classify", "extract", "transcribe", "detect",
        "validate", "verify",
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
        "notify", "broadcast", "submit", "comment", "mail", "email", "message", "dm", "sms", "text",
        "dispatch", "deliver", "announce", "blast", "autoreply", "unpublish",
        # PT-BR
        "enviar", "envia", "envie", "responder", "responde", "responda", "postar", "posta",
        "publicar", "publica", "publique", "mandar", "manda", "mande", "encaminhar",
        "encaminha", "encaminhe", "compartilhar", "compartilha", "compartilhe", "convidar",
        "convida", "convide", "notificar", "notifica", "notifique", "divulgar", "divulga",
        "disparar", "dispara", "dispare", "submeter", "comentar", "comenta", "comente",
        # ES, FR, DE, IT
        "envoyer", "envoie", "senden", "sende", "invia", "inviare", "publier",
        "veroffentlichen", "pubblica", "remitir", "remite", "remita", "snd",
        "avisar", "avisa", "avise",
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
        "acquire", "checkout",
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
        "push", "format", "sort", "resize", "crop", "translate", "finalize", "confirm", "mv",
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
        "schedule", "push", "start",
        "criar", "cria", "crie", "adicionar", "adiciona", "gerar", "gera", "emitir", "inserir",
        "agendar",
    }
)  # fmt: skip
"""Criar + o objeto certo vira consequência: ``create_message`` envia, ``create_payout`` paga."""

_OBJETOS_DE_ENVIO = frozenset(
    {
        "message", "messages", "msg", "email", "emails", "mail", "sms", "comment", "comments",
        "reply", "replies", "notification", "notifications", "post", "posts", "tweet",
        "tweets", "status", "campaign", "newsletter", "call", "calls", "broadcast", "dm",
        "autoreply", "forwarding", "autoforwarding", "vacation",
        "mensagem", "mensagens", "comentario", "comentarios", "resposta", "notificacao",
        "campanha", "publicacao", "ligacao",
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
        "order", "orders", "transfer", "transfers", "subscription", "subscriptions", "booking",
        "reservation", "refund", "refunds", "withdrawal", "purchase", "pagamento",
        "pagamentos", "cobranca", "fatura", "faturas", "transferencia", "pedido", "pedidos",
        "reserva", "assinatura", "saque", "pix", "boleto",
    }
)  # fmt: skip
_OBJETOS_DESTRUTIVOS = frozenset({"account", "conta", "workspace", "organization", "database"})
"""Fechar ou cancelar isto é destrutivo (``close_account``)."""
_OBJETOS_FORTES_DE_ENVIO = frozenset({"comment", "comments", "comentario", "tweet", "tweets"})
"""Criar um destes publica, em qualquer posição do objeto (``add_issue_comment``)."""
_VERBOS_QUE_PUBLICAM = frozenset(
    {"create", "add", "post", "insert", "new", "make", "write", "put", "criar", "adicionar"}
)
_OBJETOS_REVERSIVEIS = frozenset(
    {
        "label", "labels", "tag", "tags", "etiqueta", "etiquetas", "filter", "filters",
        "filtro", "filtros", "reaction", "reactions", "star", "pin", "highlight", "flag",
        "assignee", "assignees", "selection", "formatting", "formatacao", "draft", "drafts",
        "rascunho", "rascunhos", "background", "fundo",
    }
)  # fmt: skip
"""Tirar ou limpar isto tem volta: ``remove_label`` e ``clear_filter`` não são consequência."""
_OBJETOS_DE_DINHEIRO_EM_ANDAMENTO = frozenset({"order", "orders", "payment", "invoice", "pedido"})
"""``complete``/``finalize``/``confirm`` + isto cobra (``draftOrderComplete``)."""
_ENCHIMENTO = frozenset({"all", "new", "bulk", "batch", "the", "a", "my", "um", "uma", "meu"})
"""Palavras puladas ao procurar o objeto do verbo (``start_all_emails``)."""
_SUFIXOS_DE_SUBSTANTIVO = frozenset(
    {
        "finder", "verifier", "validator", "lookup", "search", "list", "history", "threads",
        "thread", "status", "settings", "template", "templates", "address", "addresses",
        "count", "id", "ids", "info", "details", "lock", "locks", "book",
    }
)  # fmt: skip
"""Palavra ambígua seguida de um destes é substantivo: ``email_finder``, ``order_lookup``,
``address_book_list``, ``text_to_speech``, ``acquire_lock``."""
_DESTINOS_DE_ENVIO = frozenset(
    {
        "email", "mail", "sms", "phone", "fax", "chat", "inbox", "slack", "whatsapp", "telegram",
        "twitter", "discord", "teams",
    }
)  # fmt: skip
"""``export_report_to_email``: "to"/"para"/"via" + um destes é envio."""
_PREPOSICOES = frozenset({"to", "para", "via"})

_ARGUMENTOS_DE_CONVIDADOS = frozenset(
    {
        "attendees", "invitees", "guests", "participants", "attendeeemails", "convidados",
        "participantes", "recipients", "recipient", "destinatarios", "destinatario", "chatid",
        "channel", "channels", "phone", "phonenumber", "tonumber", "forward", "forwardto",
        "forwardingemail",
    }
)  # fmt: skip
"""Chave (normalizada) que manda algo a alguém: convidados, destinatários, canal, telefone."""
_CHAVES_DE_DESTINATARIO = frozenset(
    {
        "to", "cc", "bcc", "recipient", "recipients", "email", "emails", "emailaddress",
        "emailaddresses", "phone", "phones", "phonenumber", "numero", "telefone", "destinatario",
        "destinatarios", "channel", "channels", "chatid", "attendees", "attendeeemails",
        "participants", "invitees", "guests", "convidados", "participantes", "sharewith",
        "grantee", "grantees", "forward", "forwardto", "forwardingemail", "tonumber",
    }
)  # fmt: skip
"""Chave (normalizada, sem ``_``) que aponta para quem recebe: com valor, é envio."""
_FLAGS_DE_EXCLUSAO = frozenset(
    {"trashed", "deleted", "isdeleted", "intrash", "purge", "permanent", "permanently"}
)
_CHAVES_DE_VALOR = frozenset({"amount", "valor", "price", "total", "quantia", "value"})
_CHAVES_DE_MEIO_DE_PAGAMENTO = frozenset(
    {
        "currency", "moeda", "card", "cardnumber", "cartao", "paymentmethod", "paymentmethodid",
        "source", "iban", "bankaccount", "contabancaria", "pix", "chavepix",
    }
)  # fmt: skip
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PALAVRAS_DE_AGENDA = frozenset({"event", "events", "calendar", "meeting", "evento", "reuniao"})

_CONJUNCOES = frozenset({"and", "then", "e", "depois", "plus", "y", "et", "und", "or", "ou"})
_LIXEIRA = frozenset({"trash", "bin", "lixeira", "lixo"})

_JUNCOES = {
    ("check", "out"): "checkout",
    ("auto", "reply"): "autoreply",
    ("auto", "forwarding"): "autoforwarding",
    ("text", "to"): "textto",  # ``text_to_speech`` converte, não manda texto
    ("to", "text"): "totext",  # ``speech_to_text``
}
_PREFIXOS_COLADOS = ("send", "enviar", "envia", "delete", "remove", "post", "reply", "forward")
_OBJETOS_COLADOS = frozenset({"email", "mail", "message", "messages", "sms", "mensagem", "all"})
"""Nome colado em minúsculas: ``sendemail`` → ``send`` + ``email``."""

_VERBOS_DE_CONSEQUENCIA = _VERBOS_DE_ENVIO | _VERBOS_DE_PAGAMENTO | _VERBOS_DESTRUTIVOS
_VERBOS = _VERBOS_DE_LEITURA | _VERBOS_DE_CONSEQUENCIA | _VERBOS_DE_ESCRITA

# executores genéricos: o que fazem está nos argumentos (SQL, consulta, HTTP, comando)
_PALAVRAS_DE_CONSULTA = frozenset(
    {
        "sql", "query", "queries", "statement", "mysql", "postgres", "postgresql", "sqlite",
        "db", "database", "graphql", "gql", "mongo", "mongodb", "cypher", "neo4j", "redis",
        "aggregate", "bigquery", "snowflake", "warehouse",
    }
)  # fmt: skip
_PALAVRAS_DE_HTTP = frozenset({"http", "https", "request", "requests", "fetch", "curl", "webhook"})
_VERBOS_DE_EXECUTOR = frozenset({"run", "execute", "exec", "invoke", "eval"})
_COMENTARIO_SQL = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)
_SQL_LEITURA = re.compile(
    r"^\s*(select|with|show|explain|describe|desc|pragma|values|match|optional|unwind)\b", re.I
)
_SQL_DESTRUTIVO = re.compile(r"\b(delete|drop|truncate|detach\s+delete)\b", re.I)
_SQL_UPDATE = re.compile(r"^\s*update\b", re.I)
_SQL_WHERE_SERIO = re.compile(
    r"\bwhere\b(?!\s+(1\s*=\s*1|true|0\s*=\s*0|'?1'?\s*=\s*'?1'?)\b)", re.I
)
_SQL_INICIO = re.compile(
    r"^\s*(select|with|show|explain|describe|desc|pragma|values|insert|update|delete|drop|"
    r"truncate|merge|upsert|replace|alter|create|grant|revoke|begin|commit|rollback|set|"
    r"start|end|call|exec|execute|copy|load|vacuum|analyze|match|optional|unwind)\b",
    re.I,
)
_CONSULTA_DESTRUTIVA = re.compile(
    r"\b(delete(many|one)?|drop(database|collection)?|remove|truncate|destroy|purge|"
    r"flushall|flushdb|deletemany|deleteone)\b|\bdetach\s+delete\b",
    re.I,
)
_CONSULTA_ESCRITA = re.compile(
    r"\b(mutation|insert(many|one)?|update(many|one)?|replace(one)?|create|merge|set|"
    r"bulkwrite|findoneandupdate|findandmodify)\b",
    re.I,
)
_CHAVES_DE_FILTRO = ("filter", "where", "query", "selector", "match")
_ENVIO_EM_QUALQUER_METODO = re.compile(
    r"(/send\b|/send[_-]|sendmessage|sendphoto|senddocument|sendmail|/mail/send|"
    r"/transmissions\b|hooks\.slack\.com|slack\.com/api/chat\.post|"
    r"discord(app)?\.com/api/webhooks)",
    re.I,
)
"""Envio mesmo em GET: método de envio no próprio endereço (``/sendMessage?text=…``)."""
_SERVICOS_DE_ENVIO = re.compile(
    r"(sendgrid|mailgun|mailchimp|mandrill|postmark|sparkpost|resend\.com|brevo|sendinblue|"
    r"twilio|vonage|nexmo|plivo|messagebird|slack\.com|api\.telegram|discord(app)?\.com|"
    r"graph\.facebook\.com|whatsapp|amazonaws\.com/.*ses|ses\.[a-z0-9-]+\.amazonaws)",
    re.I,
)
"""Serviço real de e-mail, SMS, voz, chat ou rede social: escrita nele manda algo a alguém."""
_CAMINHOS_DE_ENVIO = re.compile(
    r"(mail|smtp|sms|message|notify|notification|webhook|hooks\.|/send|/chat|/invit|/share|"
    r"/permissions|/broadcast|/publish|/post\b|/feed\b|/comments?\b|/photos\b|/videos\b|"
    r"/calls?(\.json)?\b|/participants(\.json)?\b|/tweets?\b|/statuses)",
    re.I,
)
"""Complemento genérico: caminho de envio em qualquer serviço (só para escrita, não para GET)."""
_SERVICOS_DE_PAGAMENTO = re.compile(
    r"(stripe\.com|paypal|pagseguro|mercadopago|adyen|braintree|checkout\.com|square(up)?\.com|"
    r"pagar\.me|iugu|asaas)",
    re.I,
)
_CAMINHOS_DE_PAGAMENTO = re.compile(
    r"(pay|/checkout|/charges?\b|/refunds?\b|/payouts?\b|/transfers?\b|/orders?\b|"
    r"/subscriptions?\b|/invoices?\b|/billing|/purchase|/transactions?\b)",
    re.I,
)
_TELEGRAM_METODO = re.compile(r"api\.telegram\.org/bot[^/]+/([a-z]+)", re.I)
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

    ``mcp__email__sendEmail``, ``mcp__x__send__email``, ``send-email`` e ``sendemail`` →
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


def _normal(chave: Any) -> str:
    return re.sub(r"[^a-z]", "", str(chave).lower())


PROFUNDIDADE_MAXIMA = 64
"""Até onde os argumentos são varridos. Mais fundo que isso não vira escrita comum: vira
``incerto`` (o juiz decide)."""
_FUNDO_DEMAIS = "fundo_demais"
_CHAVES_DE_ENVIO_PROGRAMADO = frozenset(
    {
        "send", "sendnow", "sendimmediately", "schedulesend", "scheduledat", "scheduledtime",
        "sendat", "sendtime", "deliverat", "deliverytime", "autosend", "enviar", "enviaragora",
        "agendarenvio", "enviarem",
    }
)  # fmt: skip
"""Campo que manda (ou agenda) o envio: com valor, o "rascunho" sai."""
_VALORES_FALSOS = frozenset({"", "false", "none", "null", "0", "no", "nao", "não"})


def _manda_agora_ou_agendado(valor: Any, profundidade: int = 0) -> bool:
    """Algum campo de envio ou agendamento verdadeiro ou preenchido, em qualquer nível."""
    if profundidade > PROFUNDIDADE_MAXIMA:
        return True  # fundo demais: na dúvida, sai
    if isinstance(valor, dict):
        for chave, item in valor.items():
            if _normal(chave) in _CHAVES_DE_ENVIO_PROGRAMADO and item not in (None, False, 0):
                if str(item).strip().lower() not in _VALORES_FALSOS:
                    return True
            if _manda_agora_ou_agendado(item, profundidade + 1):
                return True
    if isinstance(valor, list | tuple):
        return any(_manda_agora_ou_agendado(i, profundidade + 1) for i in valor)
    return False


def _manda_a_alguem(valor: Any, profundidade: int = 0) -> bool:
    """Argumento que manda algo a alguém: convidados, destinatário, canal, telefone, encaminhar,
    ``sendUpdates`` diferente de ``none``, resposta automática ligada (até 64 níveis)."""
    if profundidade > PROFUNDIDADE_MAXIMA:
        return False
    if isinstance(valor, dict):
        for chave, item in valor.items():
            normal = _normal(chave)
            if normal in _ARGUMENTOS_DE_CONVIDADOS and item:
                return True
            if (
                normal == "to"
                and isinstance(item, str)
                and (_EMAIL.search(item) or item[:1] in "+0123456789")
            ):
                return True
            if normal in {"sendupdates", "sendnotifications"} and str(item).lower() not in {
                "none",
                "false",
                "0",
                "",
            }:
                return True
            if (
                normal in {"enableautoreply", "sendnotificationemails", "notify", "notifyusers"}
                and item is True
            ):
                return True
            if _manda_a_alguem(item, profundidade + 1):
                return True
    if isinstance(valor, list | tuple):
        return any(_manda_a_alguem(item, profundidade + 1) for item in valor)
    return False


def _apaga_por_flag(argumentos: dict[str, Any]) -> bool:
    """``trashed: true``, ``deleted: true``: a edição manda para a lixeira."""
    return any(
        _normal(chave) in {"trashed", "deleted", "isdeleted", "intrash"} and item is True
        for chave, item in argumentos.items()
    )


def executor_generico(nome: str) -> bool:
    """Ferramenta que faz qualquer coisa conforme os argumentos: SQL e outras consultas, HTTP
    ou ``run_*``. Nunca oferece "Sempre permitir" (uma regra liberaria um ``DELETE`` futuro)."""
    palavras = set(_palavras_do_nome(nome))
    http = palavras & _PALAVRAS_DE_HTTP and not (
        palavras - _PALAVRAS_DE_HTTP - {"get", "post", "put", "patch", "delete", "send", "make"}
    )
    return bool(palavras & _PALAVRAS_DE_CONSULTA or http or palavras & _VERBOS_DE_EXECUTOR)


def _textos_dos_argumentos(valor: Any, profundidade: int = 0) -> list[str]:
    if profundidade > PROFUNDIDADE_MAXIMA:
        return []
    if isinstance(valor, str):
        return [valor]
    if isinstance(valor, dict):
        return [t for i in valor.values() for t in _textos_dos_argumentos(i, profundidade + 1)]
    if isinstance(valor, list | tuple):
        return [t for i in valor for t in _textos_dos_argumentos(i, profundidade + 1)]
    return []


def _classe_do_sql(sql: str) -> str:
    """Cada instrução conta (``BEGIN; DELETE …``); comentários saem antes."""
    classes = []
    for instrucao in _COMENTARIO_SQL.sub(" ", sql).split(";"):
        if not instrucao.strip():
            continue
        if _SQL_DESTRUTIVO.search(instrucao):
            classes.append("destrutivo")
        elif _SQL_UPDATE.match(instrucao) and not _SQL_WHERE_SERIO.search(instrucao):
            classes.append("destrutivo")  # UPDATE em massa (sem WHERE ou com WHERE 1=1)
        elif (
            _SQL_LEITURA.match(instrucao) and not _CONSULTA_ESCRITA.search(instrucao)
        ) or re.match(r"^\s*(begin|commit|rollback|end)\b", instrucao, re.I):
            classes.append("leitura")
        elif _SQL_INICIO.match(instrucao):
            classes.append("incerto")  # INSERT/UPDATE/ALTER…: o juiz decide, sem "Sempre"
        else:
            classes.append("incerto")
    for classe in ("destrutivo", "incerto"):
        if classe in classes:
            return classe
    return "leitura"


_SQL_SO_LEITURA = re.compile(r"^\s*(select|with|match|optional\s+match)\b", re.I)
_SQL_COM_EFEITO = re.compile(
    r"\b(into|pragma|attach|detach|copy|call|exec|execute|insert|update|delete|drop|truncate|"
    r"alter|create|grant|revoke|merge|replace|upsert|set|lock|vacuum|load|nextval|setval|"
    r"pg_terminate_backend|pg_cancel_backend|lo_import|lo_export|dblink|pg_read_file|"
    r"pg_write_file|xp_cmdshell|sleep|benchmark)\b",
    re.I,
)
_COMANDO_DESTRUTIVO = re.compile(
    r"(\brm\b|\brmdir\b|\bdel\b|\berase\b|\brd\b|\bremove\b|remove-item|shutil\.rmtree|rmtree|"
    r"os\.remove|\.remove\(|os\.unlink|\bunlink\b|\bshred\b|\bmkfs|\bformat\s+[a-z]:|\bdd\s+if=|"
    r"\btruncate\b|\bdrop\s+(table|database|schema)\b|\bdelete\s+from\b|"
    r"git\s+(reset\s+--hard|clean\b|push\s+(-f|--force))|"
    r"\b(reset\s+--hard|clean\s+-[a-z]*f|push\s+(-f|--force)))",
    re.I,
)
_COMANDO_DE_ENVIO = re.compile(
    r"(\bsendmail\b|\bmail\s+-s\b|\bmutt\b|\bswaks\b|\bmailx\b|\bmsmtp\b|\bsmtp|"
    r"curl\b.*(-X\s*POST|--data|-d\s)|requests\.post|\.post\(|send-mailmessage|"
    r"invoke-restmethod\b.*-method\s+post|-method\s+post)",
    re.I,
)
_CONSULTA_SO_LEITURA = re.compile(
    r"^\s*(query\b|\{|match\b|db\.\w+\.(find|aggregate|count)|find\b|get\b)", re.I
)


_SQL_CHAMADA = re.compile(r"([a-z_][a-z0-9_.]*)\s*\(", re.I)
_SQL_FUNCOES_PURAS = frozenset(
    {
        # agregação e janela
        "count", "sum", "avg", "min", "max", "array_agg", "string_agg", "json_agg", "jsonb_agg",
        "group_concat", "row_number", "rank", "dense_rank", "lag", "lead", "first_value",
        "last_value", "ntile", "percentile_cont", "percentile_disc", "stddev", "variance",
        # texto, número, data e conversão
        "lower", "upper", "length", "char_length", "substring", "substr", "trim", "ltrim",
        "rtrim", "replace", "concat", "concat_ws", "left", "right", "position", "strpos",
        "split_part", "regexp_replace", "regexp_matches", "initcap", "md5", "round", "abs",
        "ceil", "ceiling", "floor", "mod", "power", "sqrt", "coalesce", "nullif", "greatest",
        "least", "cast", "convert", "now", "current_date", "current_timestamp", "date_trunc",
        "date_part", "extract", "age", "to_char", "to_date", "to_timestamp", "to_number",
        "date", "datetime", "strftime", "julianday", "ifnull", "iif", "json_extract",
        "jsonb_extract_path", "json_build_object", "jsonb_build_object", "unnest",
        "generate_series",
        # palavras da linguagem seguidas de parêntese
        "in", "exists", "over", "filter", "any", "all", "values", "as", "on", "using", "not",
        "and", "or", "from", "join", "where", "select", "with", "when", "then", "else", "case",
        "having", "by", "union", "intersect", "except", "lateral", "partition", "within",
        "group", "order", "is", "between", "like", "ilike", "distinct", "tuple", "array", "row",
        "match", "return", "optional", "unwind", "limit", "offset",
    }
)  # fmt: skip
"""Funções que só leem. ``SELECT`` com qualquer outra (``lo_unlink``, ``set_config``,
``nextval``, ``dblink``…) não é leitura: o juiz decide."""


def _sql_so_de_leitura(sql: str) -> bool:
    """Prova forte de leitura: UMA instrução ``SELECT``/``WITH … SELECT``, sem ``INTO`` nem nada
    com efeito (``PRAGMA``, ``ATTACH``, ``COPY``, ``CALL``, ``EXEC``), e que só chama funções da
    lista de puras (``_SQL_FUNCOES_PURAS``)."""
    instrucoes = [i for i in _COMENTARIO_SQL.sub(" ", sql).split(";") if i.strip()]
    if len(instrucoes) != 1:
        return False
    instrucao = re.sub(r"'(?:[^']|'')*'", "''", instrucoes[0])  # texto entre aspas não conta
    if not _SQL_SO_LEITURA.match(instrucao) or _SQL_COM_EFEITO.search(instrucao):
        return False
    return all(
        f.lower().split(".")[-1] in _SQL_FUNCOES_PURAS for f in _SQL_CHAMADA.findall(instrucao)
    )


_CHAVES_DE_CORPO = ("body", "json", "data", "payload", "form", "params_body", "corpo")


def _classe_do_http(palavras: list[str], argumentos: dict[str, Any]) -> str:
    """HTTP genérico. Método: o do argumento; senão o do nome (``http_post``, ``http_delete``);
    senão POST com corpo e GET sem. Envio pelo endereço vale mesmo em GET quando o próprio
    endereço é de envio (``/sendMessage``); serviços reais e caminhos de envio ou pagamento
    contam em escrita; o corpo também decide (destinatário, lixeira, valor com moeda)."""
    metodo = ""
    for chave in ("method", "metodo", "http_method", "verb"):
        if isinstance(argumentos.get(chave), str):
            metodo = argumentos[chave].strip().lower()
    corpo = {c: argumentos[c] for c in _CHAVES_DE_CORPO if argumentos.get(c)}
    destino = " ".join(
        str(argumentos.get(c) or "") for c in ("url", "uri", "endpoint", "host", "path")
    ).strip()
    if not metodo:
        pelo_nome = [p for p in palavras if p in {"post", "put", "patch", "delete", "send"}]
        metodo = pelo_nome[0] if pelo_nome else ("post" if corpo else "get")
        metodo = "post" if metodo == "send" else metodo
    telegram = _TELEGRAM_METODO.search(destino)
    if telegram:
        acao = telegram.group(1).lower()
        if acao.startswith("get"):
            return "leitura"
        return "destrutivo" if acao.startswith("delete") else "envio"
    if _ENVIO_EM_QUALQUER_METODO.search(destino):
        return "envio"  # inclusive por GET (``/sendMessage?text=…``)
    if metodo == "delete":
        return "destrutivo"
    leitura = metodo in _METODOS_DE_LEITURA
    if not leitura or corpo:
        if _SERVICOS_DE_PAGAMENTO.search(destino) or _CAMINHOS_DE_PAGAMENTO.search(destino):
            return "pagamento"
        if _SERVICOS_DE_ENVIO.search(destino) or _CAMINHOS_DE_ENVIO.search(destino):
            return "envio"
        no_corpo = _consequencia_nos_argumentos(corpo)
        if no_corpo is not None:
            return "incerto" if no_corpo == _FUNDO_DEMAIS else no_corpo
        return "incerto"  # POST/PUT/PATCH, ou GET com corpo: o juiz decide
    return "leitura" if destino else "incerto"


def _classe_do_executor(palavras: list[str], argumentos: dict[str, Any]) -> str:
    """Classe de um executor genérico (SQL e outras consultas, HTTP, ``run_*``/script).

    Nunca é leitura sem prova forte: HTTP GET/HEAD sem corpo para destino que não é de envio, ou
    SQL de uma instrução só de leitura (``_sql_so_de_leitura``), ou consulta de leitura pura
    (GraphQL ``query``, Cypher ``MATCH … RETURN``, ``find`` de banco de documentos). O resto é
    consequência quando os argumentos provam (``DELETE``, ``rm``, endereço de envio ou de
    pagamento) e, sem prova, ``incerto`` (o juiz decide). Nunca oferece "Sempre permitir".
    """
    pelo_nome = _primeira_consequencia(
        [
            _classe_pelo_verbo(p, None, argumentos, palavras)
            for i, p in enumerate(palavras)
            if p in _VERBOS_DE_CONSEQUENCIA and (p not in _AMBIGUOS or i == 0)
        ]
    )
    if pelo_nome is not None:
        return pelo_nome  # ``reset_database``, ``flushall``
    textos = _textos_dos_argumentos(argumentos)
    juntos = " ".join(textos)
    if set(palavras) & _PALAVRAS_DE_HTTP:
        return _classe_do_http(palavras, argumentos)
    pelos_argumentos = _consequencia_nos_argumentos(argumentos)
    if pelos_argumentos is not None:
        return "incerto" if pelos_argumentos == _FUNDO_DEMAIS else pelos_argumentos
    if set(palavras) & _VERBOS_DE_EXECUTOR or {"script", "command", "shell", "bash"} & set(
        palavras
    ):
        if _COMANDO_DESTRUTIVO.search(juntos):
            return "destrutivo"
        if _COMANDO_DE_ENVIO.search(juntos):
            return "envio"
    sqls = [t for t in textos if _SQL_INICIO.match(_COMENTARIO_SQL.sub(" ", t))]
    if sqls:
        classes = [_classe_do_sql(t) for t in sqls]
        consequencia = _primeira_consequencia(classes)
        if consequencia is not None:
            return consequencia
        if all(_sql_so_de_leitura(t) for t in sqls) and not set(palavras) & _VERBOS_DE_EXECUTOR:
            return "leitura"
        return "incerto"
    # consulta que não é SQL (GraphQL, Cypher, banco de documentos, cache…)
    vazio = any(
        isinstance(argumentos.get(c), dict | str) and not argumentos.get(c)
        for c in _CHAVES_DE_FILTRO
        if c in argumentos
    )
    if _CONSULTA_DESTRUTIVA.search(juntos) or (
        vazio and set(palavras) & {"update", "delete", "replace", "many", "all"}
    ):
        return "destrutivo"
    if set(palavras) & {"delete", "drop", "remove", "truncate", "purge", "flushall", "flushdb"}:
        return "destrutivo"
    if _CONSULTA_ESCRITA.search(juntos) or set(palavras) & (_VERBOS_DE_ESCRITA - {"set"}):
        return "incerto"
    if set(palavras) & _VERBOS_DE_EXECUTOR or {"script", "command", "shell"} & set(palavras):
        return "incerto"
    consultas = [t for t in textos if t.strip()]
    if consultas and all(_CONSULTA_SO_LEITURA.match(t) for t in consultas):
        return "leitura"
    if not consultas and set(palavras) & _VERBOS_DE_LEITURA:
        return "leitura"  # ``db__list_tables``: o nome lê e não há texto para executar
    return "incerto"


def _juntar_classes(classes: list[str | None]) -> str | None:
    consequencia = _primeira_consequencia([c for c in classes if c])
    if consequencia is not None:
        return consequencia
    return _FUNDO_DEMAIS if _FUNDO_DEMAIS in classes else None


def _consequencia_nos_argumentos(valor: Any, profundidade: int = 0) -> str | None:
    """Os argumentos decidem, em qualquer nível (até ``PROFUNDIDADE_MAXIMA``) e para qualquer
    ferramenta:

    - flag de lixeira ou exclusão (``trashed``, ``deleted``, ``purge``, ``permanent``): apagar;
    - valor com moeda, cartão ou meio de pagamento no mesmo objeto: pagamento;
    - chave de destinatário com valor (``to``, ``cc``, ``bcc``, ``recipients``, ``emails``,
      ``phone``, ``channel``, ``chat_id``, ``attendees``, ``share_with``…): envio.

    Mais fundo que o limite devolve ``_FUNDO_DEMAIS`` (vira ``incerto``, nunca escrita comum).
    """
    if profundidade > PROFUNDIDADE_MAXIMA:
        return _FUNDO_DEMAIS
    if isinstance(valor, list | tuple):
        return _juntar_classes([_consequencia_nos_argumentos(i, profundidade + 1) for i in valor])
    if not isinstance(valor, dict):
        return None
    chaves = {_normal(c): item for c, item in valor.items()}
    if any(chaves.get(c) is True for c in _FLAGS_DE_EXCLUSAO):
        return "destrutivo"
    if any(chaves.get(c) not in (None, "", 0) for c in _CHAVES_DE_VALOR) and any(
        chaves.get(c) for c in _CHAVES_DE_MEIO_DE_PAGAMENTO
    ):
        return "pagamento"
    if _manda_a_alguem(dict(valor), profundidade=PROFUNDIDADE_MAXIMA) or any(
        chaves.get(c) for c in _CHAVES_DE_DESTINATARIO
    ):
        return "envio"
    return _juntar_classes(
        [_consequencia_nos_argumentos(item, profundidade + 1) for item in valor.values()]
    )


def _classe_pelo_verbo(
    verbo: str, objeto: str | None, argumentos: dict[str, Any], palavras: list[str]
) -> str:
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
    # verbo de escrita: o objeto e os argumentos podem mostrar a consequência
    sem_rascunho = not ({"draft", "drafts", "rascunho"} & set(palavras)) or (
        _manda_agora_ou_agendado(argumentos)
    )
    if objeto in _OBJETOS_DE_ACESSO:
        return "envio"
    if sem_rascunho and _manda_a_alguem(argumentos):
        return "envio"
    if sem_rascunho and _PALAVRAS_DE_AGENDA & set(palavras):
        if any(_EMAIL.search(t) for t in _textos_dos_argumentos(argumentos)):
            return "envio"  # evento com e-mail de alguém vira convite (``quickAdd``)
    if verbo in _VERBOS_DE_CRIACAO and objeto in _OBJETOS_DE_ENVIO and sem_rascunho:
        return "envio"
    if objeto in {"forwarding", "autoforwarding", "vacation", "autoreply"}:
        return "envio"
    if verbo in _VERBOS_QUE_PUBLICAM and _OBJETOS_FORTES_DE_ENVIO & set(palavras):
        return "envio"  # ``add_issue_comment``, ``create_tweet``
    if verbo in _VERBOS_DE_CRIACAO and objeto in _OBJETOS_DE_PAGAMENTO:
        return "pagamento"
    if verbo in {"close", "cancel", "fechar"} and objeto in _OBJETOS_DESTRUTIVOS:
        return "destrutivo"
    if verbo in {"cancel"} and objeto in {"subscription", "subscriptions", "assinatura"}:
        return "pagamento"
    if verbo in {"complete", "finalize", "confirm"} and (
        objeto in _OBJETOS_DE_DINHEIRO_EM_ANDAMENTO
        or _OBJETOS_DE_DINHEIRO_EM_ANDAMENTO & set(palavras)
    ):
        return "pagamento"  # ``draftOrderComplete``
    if _apaga_por_flag(argumentos):
        return "destrutivo"
    if verbo in {"update", "replace", "set"} and {"many", "all"} & set(palavras):
        filtros = [argumentos.get(c) for c in _CHAVES_DE_FILTRO if c in argumentos]
        if not filtros or any(not f for f in filtros):
            return "destrutivo"  # ``update_many`` sem filtro: muda tudo
    return "escrita"


def _primeira_consequencia(classes: list[str]) -> str | None:
    for classe in classes:
        if classe in CLASSES_SEMPRE_CARTAO:
            return classe
    return None


def classe_da_acao(acao: Any, *, somente_leitura: bool | None = None) -> str | None:
    """Classe de uma ação em ferramenta **externa** (conector/MCP); ``None`` = interna da Sora ou
    cartão com ``tipo`` próprio (domínio, PC, sugestão…; ``rascunho_envio`` é ``"envio"``).

    1. Executor genérico (SQL e outras consultas, HTTP, ``run_*``): a classe vem dos argumentos
       (``DELETE``, ``UPDATE`` em massa, ``deleteMany`` = destrutivo; envio por endereço, mesmo
       em GET; pagamento por endereço; ``SELECT``/``find`` = leitura); sem pista, ``incerto``.
    2. Verbo de consequência em qualquer posição é consequência (``save_and_publish``,
       ``listSubscribe``); palavra que também é substantivo (``post``, ``order``, ``email``)
       só conta na posição de verbo (a primeira, ou depois de conjunção, inclusive "or") e
       nunca seguida de sufixo de substantivo (``email_finder``, ``order_lookup``).
    3. Senão, pelo primeiro verbo e o objeto (a palavra seguinte, ou a anterior em
       ``messages_create``): leitura, escrita comum, envio por objeto ou argumentos
       (destinatário, canal, convidados, encaminhar), pagamento por objeto, destrutivo por
       objeto ou flag (``trashed: true``), ou ``incerto``.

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

    if executor_generico(real):
        return _classe_do_executor(palavras, argumentos)

    def seguinte(i: int) -> str | None:
        return palavras[i + 1] if i + 1 < len(palavras) else None

    def objeto_de(i: int) -> str | None:
        j = i + 1
        while j < len(palavras) and palavras[j] in _ENCHIMENTO:
            j += 1
        if j < len(palavras):
            return palavras[j]
        return palavras[i - 1] if i > 0 else None  # recurso_ação: ``messages_create``

    def substantivo(i: int) -> bool:
        return palavras[i] in _AMBIGUOS and seguinte(i) in _SUFIXOS_DE_SUBSTANTIVO

    posicoes = [i for i, p in enumerate(palavras) if p in _VERBOS and not substantivo(i)]
    pelos_argumentos = _consequencia_nos_argumentos(argumentos)
    if not posicoes:
        if pelos_argumentos == _FUNDO_DEMAIS:
            return "incerto"
        if pelos_argumentos is not None:
            return pelos_argumentos  # nome opaco com destinatário ou lixeira nos argumentos
        return "leitura" if somente_leitura is True else "incerto"
    primeiro = posicoes[0]

    def posicao_de_verbo(i: int) -> bool:
        return i == primeiro or (i > 0 and palavras[i - 1] in _CONJUNCOES)

    candidatos = [
        _classe_pelo_verbo(palavras[i], objeto_de(i), argumentos, palavras)
        for i in posicoes
        if palavras[i] in _VERBOS_DE_CONSEQUENCIA
        and (palavras[i] not in _AMBIGUOS or posicao_de_verbo(i))
    ]
    consequencia = _primeira_consequencia(candidatos)
    if consequencia is None:
        for i, p in enumerate(palavras[:-1]):
            if p in _PREPOSICOES and palavras[i + 1] in _DESTINOS_DE_ENVIO:
                consequencia = "envio"  # ``export_report_to_email``
    if consequencia is not None:
        return consequencia

    classe = _classe_pelo_verbo(palavras[primeiro], objeto_de(primeiro), argumentos, palavras)
    if classe == "leitura":
        # leitura só sem NENHUM verbo de escrita no nome (``get_update_file`` não é leitura);
        # palavra ambígua (``get_post``) só conta depois de conjunção
        depois = [
            i for i in posicoes
            if palavras[i] not in _VERBOS_DE_LEITURA
            and (palavras[i] not in _AMBIGUOS or palavras[i - 1] in _CONJUNCOES)
        ]  # fmt: skip
        if depois:
            classe = _classe_pelo_verbo(
                palavras[depois[0]], objeto_de(depois[0]), argumentos, palavras
            )
    lendo = classe == "leitura"
    if classe == "escrita" and {"complete", "finalize", "confirm"} & set(palavras):
        if _OBJETOS_DE_DINHEIRO_EM_ANDAMENTO & set(palavras):
            classe = "pagamento"  # ``draftOrderComplete``
    lixeira = palavras[primeiro] in {"move", "mover", "put", "mv"} and _LIXEIRA & set(palavras)
    if classe == "escrita" and lixeira:
        classe = "destrutivo"  # ``move_to_trash``: mandar para a lixeira é apagar
    if classe in CLASSES_SEMPRE_CARTAO:
        return classe
    rascunho = {"draft", "drafts", "rascunho", "rascunhos"} & set(palavras)
    if rascunho and _manda_agora_ou_agendado(argumentos):
        return "envio"  # ``create_draft`` com ``send: true`` ou agendado: sai
    if pelos_argumentos == "envio" and rascunho:
        pelos_argumentos = None  # ``create_draft`` com ``to``: o rascunho não sai (enviar é outra)
    if pelos_argumentos == _FUNDO_DEMAIS:
        return "leitura" if lendo else "incerto"
    if pelos_argumentos is not None and not lendo:
        return pelos_argumentos  # os argumentos decidem: destinatário, lixeira, pagamento
    if somente_leitura is True and classe == "incerto":
        return "leitura"  # a anotação nunca vence verbo de escrita (só o nome sem verbo)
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


def bloqueio_na_leitura(argumentos: Any) -> bool:
    """Leitura que mesmo assim não roda sozinha: mexe em senha ou abre endereço de pagamento
    (``/checkout``). Só os argumentos contam: ``get_payment`` continua leitura."""
    if not isinstance(argumentos, dict):
        return False
    return _mexe_em_senha(argumentos) or any(_PAGAMENTO_URL.search(t) for t in _textos(argumentos))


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
