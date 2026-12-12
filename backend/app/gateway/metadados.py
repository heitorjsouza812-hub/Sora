"""Metadados das ferramentas nativas do gateway."""

from dataclasses import replace

from app.gateway.tipos import CartaoProprio, MetaFerramenta
from app.revisor.politica import CARTAO_FIXO, LIVRES, REVISADAS, Politica

METADADOS = {
    nome: MetaFerramenta(politica=politica)
    for politica, nomes in (
        (Politica.LIVRE, LIVRES),
        (Politica.CARTAO_FIXO, CARTAO_FIXO),
        (Politica.REVISOR, REVISADAS),
    )
    for nome in nomes
}
METADADOS["registrar_efeito_de_teste"] = MetaFerramenta(politica=Politica.CARTAO_FIXO)
for nome in ("criar_agente", "propor_grupo"):
    METADADOS[nome] = replace(METADADOS[nome], cartao_proprio=CartaoProprio.SUBSTITUI)
for nome in (
    "navegador_abrir",
    "navegador_agir",
    "navegador_acao",
    "navegador_lote",
    "navegador_pedir_senha",
    "computador_abrir_programa",
    "computador_agir",
):
    METADADOS[nome] = replace(METADADOS[nome], cartao_proprio=CartaoProprio.CONDICIONAL)
for nome in ("entregar", "veredito", "canal_transferir", "canal_resultado"):
    METADADOS[nome] = replace(METADADOS[nome], encerra=True)
