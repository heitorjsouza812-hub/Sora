"""Ferramentas por papel no motor e permissões usadas na configuração dos bots."""

# A sequência de montagem e a ordem do subconjunto sugerido ao criar um bot para a web.
_NAVEGADOR_COM_ORDEM_NA_SUGESTAO = (
    ("navegador_abrir", 1),
    ("navegador_abas", None),
    ("navegador_fechar_aba", None),
    ("navegador_capturar", None),
    ("navegador_console", None),
    ("navegador_pedir_ajuda", None),
    ("navegador_observar", 2),
    ("navegador_procurar", 4),
    ("navegador_elemento", 7),
    ("navegador_esperar", 5),
    ("navegador_acao", 3),
    ("navegador_tecla", 6),
    ("navegador_lote", 8),
)
FERRAMENTAS_NAVEGADOR = tuple(nome for nome, _ in _NAVEGADOR_COM_ORDEM_NA_SUGESTAO)
FERRAMENTAS_NAVEGADOR_PARA_SUGESTAO = tuple(
    nome
    for _, nome in sorted(
        (ordem, nome) for nome, ordem in _NAVEGADOR_COM_ORDEM_NA_SUGESTAO if ordem is not None
    )
)

FERRAMENTAS_POR_PAPEL: dict[str, tuple[str, ...]] = {
    "sora": (
        "falar",
        "perguntar",
        "criar_agente",
        "propor_grupo",
        "disparar_especialista",
        "ver_especialista",
        "mensagem_especialista",
        "parar_especialista",
        "ler_anexo",
        # O prompt manda usar as duas em pedido simples; sem elas a Sora inventava uma recusa
        # (Faro-3, 2026-11-18).
        "buscar_web",
        "ler_pagina",
        *FERRAMENTAS_NAVEGADOR,
    ),
    "pesquisador": ("buscar_web", "ler_pagina", "ler_anexo", *FERRAMENTAS_NAVEGADOR, "entregar"),
    "redator": ("ler_anexo", "escrever_arquivo", "entregar"),
    "designer": ("ler_anexo", "gerar_imagem", "entregar"),
    "verificador": ("buscar_web", "ler_pagina", "ler_anexo", *FERRAMENTAS_NAVEGADOR, "veredito"),
    "individual": (
        "falar",
        "perguntar",
        "ler_anexo",
        "buscar_web",
        "ler_pagina",
        "escrever_arquivo",
        *FERRAMENTAS_NAVEGADOR,
        # Senha segura só no bot com quem o usuário conversa; as etapas de pesquisa e verificação
        # leem páginas públicas e não pedem a senha de ninguém.
        "navegador_pedir_senha",
    ),
    "canal": ("canal_historico", "canal_delegar", "canal_transferir", "canal_resultado"),
}

FERRAMENTAS_COM_REVISOR: frozenset[str] = frozenset()
"""Ferramentas que passam pelo revisor de ações. Vazio na fase 1 (``criar_agente``
usa cartão fixo; ``chamar_conector`` e ``executar_comando`` entram na fase 3)."""

FERRAMENTAS_COM_CERCA: frozenset[str] = frozenset(
    {"buscar_web", "ler_pagina", "ler_anexo", "chamar_conector"}
)
"""Resultados que entram na cerca ``<dado_externo>``."""


IMPLICITAS: dict[str, tuple[str, ...]] = {
    "computador_agir": ("computador_abrir_programa",),
}
"""Ferramenta que vem junto de outra que o bot já tem (Vela-12): quem age no computador também
abre programa pelo nome (lista fechada; no PC do usuário passa pelo cartão do programa)."""


def ferramentas_do_bot(lista_do_bot: list[str] | None) -> list[str]:
    """Ferramentas de um bot 1:1: a lista dele (o que o app mostra) mais falar e perguntar.

    Antes a lista padrão do papel ``individual`` era sempre somada: tirar ``buscar_web`` do bot
    não adiantava e ele pesquisava mesmo assim (Faro-3, 2026-11-18). Bot sem lista gravada (os
    antigos, ``{}``) continua com o padrão.
    """
    if not lista_do_bot:
        return ferramentas_do_agente("individual")
    return ferramentas_do_agente("individual_minimo", ["falar", "perguntar", *lista_do_bot])


def ferramentas_configuraveis_do_papel(papel: str) -> tuple[str, ...]:
    """Padrões da configuração de agentes. O navegador é opcional nos bots comuns."""
    if papel == "canal":
        return ()
    base = FERRAMENTAS_POR_PAPEL.get(papel, ())
    if papel == "sora":
        return base
    return tuple(nome for nome in base if not nome.startswith("navegador_"))


def ferramentas_do_agente(papel: str, extras: list[str] | None = None) -> list[str]:
    """Soma os padrões da configuração às ferramentas gravadas pelo usuário."""
    base = ferramentas_configuraveis_do_papel(papel)
    nomes: list[str] = []
    for nome in [*base, *(extras or [])]:
        for item in (nome, *IMPLICITAS.get(nome, ())):
            if item not in nomes:
                nomes.append(item)
    return nomes
