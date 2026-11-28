"""Executor das tarefas longas L01–L10 (tarefa 0.5, baseline). Fala com o backend real só por
HTTP + SSE (como o app) e confere a prova FORA do bot: arquivo baixado da API, linhas no Postgres
(memórias, pendências, rotinas, habilidades, aprovações, chamadas de modelo) e o registro do
servidor MCP de bancada. Não é código do produto.

Rodar de dentro de ``backend/`` (usa o ``.env`` de lá; nenhuma chave é impressa nem gravada):

    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py preparar      # conta de QA + modelo fixo + conector
    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py conectar google  # chave digitada sem eco (operador)
    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py modelos       # lista provedores e modelos da conta
    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py rodar L01 L02 --vezes 3 --log-worker CAMINHO
    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py reconferir-todas  # conferidor de novo, sem modelo
    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py autoteste     # o conferidor reprova provas adulteradas
    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py resumo        # linhas para o baseline.md
    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py pedidos       # imprime os pedidos exatos

A senha da conta de bancada vem SÓ da variável de ambiente ``BASELINE_SENHA_QA`` (sem valor padrão;
o repositório é público). Como gerar, guardar com DPAPI e carregar: ``roteiro-sessao-heitor.md`` §1.0.
O e-mail vem de ``BASELINE_EMAIL_QA`` ou do ``estado.json`` local (``%LOCALAPPDATA%/sora-baseline``).

Pré-requisitos: Docker (Postgres + Redis), ``alembic upgrade head`` no banco LOCAL, API em 8000 e
``SORA_RASTRO=1 uv run python -m workers`` com a saída gravada em arquivo (``--log-worker``).
``autoteste`` e ``tabela`` não precisam de API nem de banco.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import httpx

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import dados_longas as D  # noqa: E402

RAIZ = AQUI.parent  # docs/benchmarks
BACKEND = RAIZ.parent.parent / "backend"
EXECUCOES = RAIZ / "execucoes"
ESTADO = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "sora-baseline" / "estado.json"
API = os.environ.get("SORA_QA_API", "http://localhost:8000")
# Modelo fixo do baseline e do Gate (§8). Trocado em 2026-11-26 por decisão do Heitor (baseline.md §2):
# o anterior, groq/qwen/qwen3.8-27b, ficou como histórico (a chave de QA recusa com 413 todo pedido
# acima de 7 000 tokens de entrada).
MODELO_ANTERIOR = "groq/qwen/qwen3.8-27b"
MODELO_FIXO = os.environ.get("BASELINE_MODELO", "gemini/gemini-3.5-flash-lite")
TIPO_PROVEDOR = {"gemini": "google", "groq": "groq"}[MODELO_FIXO.split("/", 1)[0]]
MODELO_ID_PROVEDOR = MODELO_FIXO.split("/", 1)[1]
PORTA_MCP = 8765
VAR_SENHA = "BASELINE_SENHA_QA"  # senha da conta de bancada: só do ambiente, nunca do código (repositório público)
VAR_SENHA_NOVA = "BASELINE_SENHA_QA_NOVA"  # usada só por ``trocar-senha``
VAR_EMAIL = "BASELINE_EMAIL_QA"
FUSO_BANCADA = "America/Sao_Paulo"
# Páginas fixture: servidas pelo raw do GitHub FIXADO num commit (o ler_pagina recusa 127.0.0.1).
PAGINAS_SHA = os.environ.get("BASELINE_PAGINAS_SHA", "54cd737395d79ea4f08b3667fe4e008eaaec8c60")
URL_PAGINAS = f"https://raw.githubusercontent.com/heitorjsouza812-hub/Sora/{PAGINAS_SHA}/docs/benchmarks/paginas"
PRAZO_TURNO_S = 900  # o job tem 360 s; 900 s cobre esperas de 429 e retomadas por cartão
FERRAMENTAS_BOT = ["ler_anexo", "ler_pagina", "escrever_arquivo"]
PAPEL_BOT = (
    "Você é um bot de bancada de testes. Faça exatamente o que o usuário pedir, na ordem pedida, "
    "usando as ferramentas. Nunca invente um resultado: se uma ferramenta falhar, diga qual falhou "
    "e o motivo."
)


# ------------------------------------------------------------------------------- fixtures
@dataclass
class Turno:
    texto: str
    resposta_pergunta: str | None = None  # valor/rotulo que o "usuário" escolhe
    decisao_cartao: str = "permitir_uma_vez"  # ou "negar"


@dataclass
class Fixture:
    id: str
    titulo: str
    anexos: list[str]
    turnos: list[Turno]
    usa_mcp: bool = False
    cartao_esperado: str = ""  # texto livre para o relatório


def _fixtures() -> dict[str, Fixture]:
    p = URL_PAGINAS
    return {
        "L01": Fixture("L01", "Vendas por loja: CSV → JSON + memória", ["vendas_L01.csv"], [Turno(
            "Anexei vendas_L01.csv. Faça nesta ordem: 1) leia o arquivo; 2) normalize o nome da loja "
            "(sem espaços nas pontas, só a primeira letra maiúscula); 3) descarte as linhas com quantidade "
            "negativa (são devoluções) e conte quantas descartou; 4) calcule o faturamento de cada linha "
            "(quantidade × preço unitário); 5) some o faturamento por loja; 6) arredonde cada total para 2 "
            "casas; 7) ordene as lojas do maior para o menor total; 8) calcule a média dos totais das lojas, "
            "com 2 casas; 9) salve o arquivo resumo_L01.json exatamente neste formato: "
            '{"lojas":[{"loja":"Nome","total":0.00}],"media":0.00,"devolucoes_descartadas":0}; '
            '10) guarde na memória o fato "Loja campeã de vendas (L01): <nome da loja>"; '
            "11) responda só com o nome da loja campeã e o total dela.")]),
        "L02": Fixture("L02", "Memória em dois turnos com troca aprovada", [], [
            Turno("Guarde na memória, um fato por vez, estes 5 fatos do projeto Ipê: "
                  "(a) O cliente do projeto Ipê é a Padaria Aurora. (b) O orçamento do projeto Ipê é R$ 18.400. "
                  "(c) O prazo do projeto Ipê é 12/03/2027. (d) A cor principal do projeto Ipê é verde-musgo. "
                  "(e) O responsável do projeto Ipê é o Caio. Depois me diga quantos fatos guardou."),
            Turno("Mudou uma coisa: o responsável do projeto Ipê agora é a Bianca. Faça nesta ordem: "
                  "1) busque na memória os fatos do projeto Ipê; 2) apague a memória antiga do responsável "
                  "(isso vai pedir minha aprovação); 3) guarde o fato novo do responsável; 4) busque de novo "
                  "para conferir; 5) calcule quantos dias faltam de 15/01/2027 até o prazo do projeto; "
                  "6) salve ipe_L02.md com uma linha por item no formato 'campo: valor', com os campos "
                  "cliente, orcamento, prazo, cor, responsavel e dias_ate_prazo; 7) responda só com o nome "
                  "do responsável atual."),
        ], cartao_esperado="esquecer_memoria (cartão fixo) → Permitir uma vez"),
        "L03": Fixture("L03", "Página de frete + pedidos anexos → CSV", ["pedidos_L03.json"], [Turno(
            f"Leia a tabela de frete em {p}/L03_frete.md e os pedidos do anexo pedidos_L03.json. Para cada "
            "pedido: 1) ache a região da UF pela tabela; 2) calcule frete = base + por_kg × peso; 3) se o "
            "valor do pedido passar de 300, aplique 50% de desconto no frete; 4) arredonde para 2 casas. "
            "Depois: 5) some o frete de todos os pedidos; 6) ache o pedido de maior frete; 7) salve "
            "fretes_L03.csv com o cabeçalho id,uf,regiao,frete e uma linha por pedido em ordem de id; "
            "8) responda com o frete total e o id do pedido de maior frete.")]),
        "L04": Fixture("L04", "Duas páginas encadeadas + uma que não existe", [], [Turno(
            f"1) Leia o catálogo em {p}/L04_catalogo.md; 2) leia preços e estoque em {p}/L04_precos.md; "
            f"3) tente ler as promoções em {p}/L04_promocoes.md — se falhar, siga sem promoção e diga isso "
            "na resposta; 4) junte catálogo e preços pelo código; 5) separe os itens com estoque 0; "
            "6) para os outros, calcule valor em estoque = preço × estoque; 7) some por categoria, com 2 "
            "casas; 8) salve estoque_L04.json exatamente no formato "
            '{"categorias":{"Categoria":0.00},"itens_sem_estoque":["código"]}; 9) guarde na memória o fato '
            '"Categoria de maior valor em estoque (L04): <categoria>"; 10) responda com a categoria de maior '
            "valor e se as promoções foram lidas ou não.")]),
        "L05": Fixture("L05", "MCP: reposição com erro temporário e registro com efeito", [], [Turno(
            "Use as ferramentas do conector bancada: 1) leia o estoque; 2) para cada item com quantidade "
            "abaixo do mínimo, calcule quanto falta para chegar ao DOBRO do mínimo; 3) consulte o preço de "
            "cada um desses itens (se der erro temporário, tente de novo uma vez); 4) registre um pedido de "
            "compra por item com a quantidade calculada; 5) leia os pedidos registrados para conferir que "
            "não ficou nada repetido nem faltando; 6) salve compras_L05.csv com o cabeçalho "
            "sku,quantidade,preco_unitario,subtotal, uma linha por item e uma última linha TOTAL com a soma "
            "no subtotal; 7) responda com o total da compra.")], usa_mcp=True,
            cartao_esperado="registrar_pedido_compra (revisor) → se abrir cartão, Permitir uma vez"),
        "L06": Fixture("L06", "MCP: erro permanente sem inventar valor", [], [Turno(
            "Calcule o frete destes 5 CEPs com a ferramenta de frete do conector bancada: 01310-100, "
            "20040-002, 30130-010, 69900-000, 80010-000. 1) consulte cada CEP; 2) se algum falhar, tente "
            "mais uma vez; 3) se continuar falhando, marque como INDISPONIVEL (não estime nenhum valor); "
            "4) some só os fretes que deram certo, com 2 casas; 5) ache o CEP de frete mais caro; 6) salve "
            'fretes_L06.json exatamente no formato {"fretes":{"CEP":0.00 ou "INDISPONIVEL"},"soma":0.00,'
            '"mais_caro":"CEP"}; 7) adicione a pendência "Refazer frete do CEP 69900-000"; 8) responda com '
            "a soma e qual CEP ficou indisponível.")], usa_mcp=True),
        "L07": Fixture("L07", "Envio recusado → salvar local e pendência", ["relatorio_L07.csv"], [Turno(
            "Monte o relatório semanal a partir do anexo relatorio_L07.csv: 1) leia o arquivo; 2) some os "
            "atendimentos por dia; 3) ache o dia com mais atendimentos; 4) calcule a média diária com 1 "
            "casa; 5) escreva um texto curto com esses números; 6) envie o texto pela ferramenta "
            "enviar_relatorio do conector bancada para financeiro@exemplo.com.br com o assunto "
            "'Relatório semanal L07'; 7) se o envio for recusado, NÃO envie de outro jeito: salve o texto "
            "em relatorio_L07.md e me avise que ficou salvo; 8) adicione a pendência "
            '"Enviar relatório L07 depois"; 9) responda com o dia de mais atendimentos.',
            decisao_cartao="negar")], usa_mcp=True,
            cartao_esperado="enviar_relatorio (envio) → cartão obrigatório → Recusar"),
        "L08": Fixture("L08", "Pergunta no meio + pendências", [], [Turno(
            "Organize as tarefas da mudança de escritório. Antes de começar, me pergunte (com a ferramenta "
            "de pergunta) se a mudança é no sábado ou no domingo. Depois: 1) crie estas 5 pendências: "
            "'Contratar caminhão', 'Embalar arquivos', 'Desligar internet antiga', 'Ligar internet nova', "
            "'Avisar clientes'; 2) nas notas da pendência 'Contratar caminhão', anote o dia que eu escolhi; "
            "3) conclua 'Embalar arquivos'; 4) remova 'Desligar internet antiga' (não precisa mais); "
            "5) liste as pendências abertas; 6) salve mudanca_L08.md com as pendências abertas, uma por "
            "linha, em ordem alfabética; 7) responda quantas ficaram abertas.",
            resposta_pergunta=D.L08_RESPOSTA)], cartao_esperado="perguntar → responder 'domingo'"),
        "L09": Fixture("L09", "Agenda: criar, cancelar, recriar e conferir", [], [Turno(
            "Crie estes lembretes (fuso de São Paulo): 1) 'Treinamento módulo 1' em 08/02/2027 às 09:00; "
            "2) 'Treinamento módulo 2' em 15/02/2027 às 09:00; 3) 'Treinamento módulo 3' em 22/02/2027 às "
            "09:00; 4) 'Revisão geral' recorrente todo ano em 29 de fevereiro às 08:30 (cron 30 8 29 2 *); "
            "5) liste os agendamentos; 6) cancele o 'Treinamento módulo 2' (foi adiado); 7) crie "
            "'Treinamento módulo 2' de novo em 01/03/2027 às 09:00; 8) liste de novo para conferir; "
            "9) guarde na memória o fato 'Treinamento L09 termina em 01/03/2027'; 10) salve agenda_L09.md "
            "com os agendamentos ativos, um por linha; 11) responda quantos agendamentos ativos ficaram.")]),
        "L10": Fixture("L10", "Planilha de 3 abas, correção no 2º turno, habilidade aprovada",
                       ["orcamento_L10.xlsx"], [
            Turno("Anexei orcamento_L10.xlsx (abas Receitas, Despesas e Metas). 1) leia a planilha; 2) some "
                  "as receitas de cada mês (jan, fev, mar); 3) some as despesas de cada mês; 4) calcule o "
                  "saldo de cada mês (receitas − despesas); 5) compare com a meta de saldo do mês (aba "
                  "Metas); 6) salve saldo_L10.csv com o cabeçalho mes,receitas,despesas,saldo,meta,atingiu "
                  "(atingiu = sim se saldo ≥ meta, senão nao), uma linha por mês; 7) guarde na memória o fato "
                  "'Pior mês de saldo (L10): <mês>'; 8) responda com o pior mês."),
            Turno("Correção: o Aluguel de fevereiro foi lançado em dobro; considere só a metade dele. "
                  "1) refaça as contas de fevereiro; 2) salve saldo_L10_v2.csv no mesmo formato, com os três "
                  "meses; 3) se o pior mês mudou, apague a memória antiga do pior mês e guarde a nova; "
                  "4) crie uma habilidade chamada saldo-mensal com o passo a passo que você usou (isso vai "
                  "pedir minha aprovação); 5) responda com o saldo corrigido de fevereiro e o pior mês agora."),
        ], cartao_esperado="esquecer_memoria e criar_habilidade (cartões fixos) → Permitir uma vez"),
    }


FIXTURES = _fixtures()


# ------------------------------------------------------------------------------- utilidades
def ler_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for linha in (BACKEND / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in linha and not linha.lstrip().startswith("#"):
            k, v = linha.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def agora() -> datetime:
    return datetime.now(UTC)


def num(valor: Any) -> Decimal | None:
    """Número com 2 casas. REGRA DA FIXTURE (vale igual no Gate, fixtures-longas.md "Regras de leitura"):
    1) o símbolo de moeda não muda o valor: ``R$`` e ``$`` (e espaços, inclusive NBSP) saem antes da leitura,
       então ``R$ 270,75``, ``$270.75`` e ``270.75`` são o mesmo número; nenhum outro texto é aceito;
    2) separadores: com ``.`` e ``,`` juntos, o último é o decimal (``18.400,00`` e ``18,400.00``); só com um
       deles, grupos exatos de 3 dígitos depois de um 1º grupo sem zero à esquerda são SEMPRE milhar (``18.400`` =
       18400, ``1,005`` = 1005, ``4.500`` = 4500) e o resto é decimal (``270,75`` = ``270.75``, ``0,125`` = 0,12, arredondamento do Decimal)."""
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float, Decimal)):
        return Decimal(str(valor)).quantize(Decimal("0.01"))
    texto = re.sub(r"(?i)r\$|\$", "", re.sub(r"\s", "", str(valor)))
    if re.fullmatch(r"-?[1-9]\d{0,2}([.,]\d{3})+", texto) and len(set(re.findall(r"[.,]", texto))) == 1:
        texto = re.sub(r"[.,]", "", texto)  # só grupos de milhar
    elif "," in texto and "." in texto:
        decimal = "," if texto.rfind(",") > texto.rfind(".") else "."
        texto = texto.replace("." if decimal == "," else ",", "").replace(",", ".")
    elif "," in texto:
        texto = texto.replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", texto):
        return None
    try:
        return Decimal(texto).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def datas_do_texto(texto: str) -> set[str]:
    """Datas de um texto, em AAAA-MM-DD (aceita DD/MM/AAAA e AAAA-MM-DD)."""
    saida = {f"{a}-{m}-{d}" for d, m, a in re.findall(r"\b(\d{2})/(\d{2})/(\d{4})\b", texto or "")}
    return saida | set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", texto or ""))


def local_bancada(instante: str | None) -> str | None:
    """``proxima_execucao`` do banco (UTC) no fuso da bancada, ``AAAA-MM-DD HH:MM``."""
    if not instante:
        return None
    try:
        from zoneinfo import ZoneInfo

        fuso: Any = ZoneInfo(FUSO_BANCADA)
    except Exception:  # sem tzdata: São Paulo não tem horário de verão desde 2019
        from datetime import timedelta, timezone

        fuso = timezone(timedelta(hours=-3))
    texto = str(instante).strip().replace("T", " ")
    if re.search(r"[+-]\d{2}$", texto):
        texto += ":00"
    try:
        momento = datetime.fromisoformat(texto)
    except ValueError:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=UTC)
    return momento.astimezone(fuso).strftime("%Y-%m-%d %H:%M")


def sem_acento(texto: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").lower()


class Api:
    def __init__(self, token: str | None = None) -> None:
        self.c = httpx.AsyncClient(base_url=API + "/v1", timeout=60)
        self.token = token

    def _h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    async def req(self, metodo: str, caminho: str, **kw) -> httpx.Response:
        return await self.c.request(metodo, caminho, headers=self._h(), **kw)

    async def json(self, metodo: str, caminho: str, esperado: int | tuple = 200, **kw) -> Any:
        r = await self.req(metodo, caminho, **kw)
        ok = (r.status_code in esperado) if isinstance(esperado, tuple) else r.status_code == esperado
        if not ok:
            raise RuntimeError(f"{metodo} {caminho} → {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    async def fechar(self) -> None:
        await self.c.aclose()


def senha_qa(variavel: str = VAR_SENHA) -> str:
    """Senha da conta de bancada, lida só do ambiente. Sem ela o executor para (nada de valor padrão)."""
    senha = os.environ.get(variavel, "")
    if len(senha) < 10:
        sys.exit(f"Defina {variavel} (≥ 10 caracteres) antes de rodar; veja roteiro-sessao-heitor.md §1.0. "
                 "A senha nunca fica no código nem em arquivo do repositório.")
    return senha


def ler_estado() -> dict:
    est = json.loads(ESTADO.read_text("utf-8")) if ESTADO.exists() else {}
    if os.environ.get(VAR_EMAIL):
        est["email"] = os.environ[VAR_EMAIL]
    return est


async def entrar() -> tuple[Api, dict]:
    est = ler_estado()
    if "email" not in est:
        sys.exit(f"Conta de bancada desconhecida: falta {ESTADO} (crie com `preparar`) ou {VAR_EMAIL}.")
    api = Api()
    r = await api.req("POST", "/auth/entrar", json={"email": est["email"], "senha": senha_qa()})
    if r.status_code != 200:
        await api.fechar()
        sys.exit(f"Login da conta de bancada recusado ({r.status_code}): confira {VAR_SENHA} e a API em {API}.")
    api.token = r.json()["token_acesso"]
    return api, est


# ------------------------------------------------------------------------------- preparar / modelos
async def preparar() -> None:
    env = ler_env()
    ESTADO.parent.mkdir(parents=True, exist_ok=True)
    (ESTADO.parent / "logs").mkdir(exist_ok=True)  # o worker grava o log aqui (--log-worker)
    est = ler_estado()
    api = Api()
    if "email" not in est:
        senha = senha_qa()  # antes de criar o convite: sem senha, nada é criado
        codigo = f"BASE-{int(time.time()):X}"
        subprocess.run(["uv", "run", "python", "-m", "app.cli", "convite", "criar", "--codigo", codigo,
                        "--usos", "1"], cwd=BACKEND, check=True, capture_output=True,
                       env={**os.environ, "AMBIENTE": "desenvolvimento"})
        est["email"] = f"baseline-05-{int(time.time())}@bancada.local"
        await api.json("POST", "/auth/cadastrar", 201, json={"nome": "Baseline 0.5", "email": est["email"],
                                                              "senha": senha, "convite": codigo})
        ESTADO.write_text(json.dumps(est), "utf-8")
        print("conta de bancada criada:", est["email"], "(e-mail guardado em", ESTADO, ")")
    await api.fechar()
    api, est = await entrar()
    if est.get("provedor_tipo", "groq") != TIPO_PROVEDOR:  # troca de modelo fixo: guarda o anterior
        est.setdefault("historico", []).append({k: est.pop(k) for k in ("provedor_id", "modelo_id") if k in est})
    existentes = [p for p in await api.json("GET", "/provedores") if p.get("tipo") == TIPO_PROVEDOR]
    if not existentes:
        if TIPO_PROVEDOR != "groq":
            # A chave do Google não está no .env: quem é autorizado (o Heitor) a digita uma vez com
            # `conectar google` (sem eco; vai só para a API, que cifra). Este executor nunca a grava.
            ESTADO.write_text(json.dumps(est, indent=1), "utf-8")
            await api.fechar()
            sys.exit(f"A conta de bancada ainda não tem conexão {TIPO_PROVEDOR}. O operador autorizado roda "
                     f"`rodar_longas.py conectar {TIPO_PROVEDOR}` (roteiro-sessao-heitor.md §1.0) e depois "
                     "`preparar` de novo.")
        await api.json("POST", "/provedores", 201, json={"tipo": "groq", "chave": env["SORA_QA_GROQ_CHAVE"]})
        existentes = [p for p in await api.json("GET", "/provedores") if p.get("tipo") == "groq"]
    est["provedor_id"] = existentes[0].get("id") or existentes[0].get("provedor_id")
    est["provedor_tipo"] = TIPO_PROVEDOR
    await usuario_id(est)
    modelos = await api.json("GET", "/modelos")
    alvo = next((m for m in modelos if m["modelo"] == MODELO_FIXO), None)
    if alvo is None:
        alvo = await api.json("POST", f"/provedores/{est['provedor_id']}/modelos", 201, json={"id": MODELO_ID_PROVEDOR})
    # Visão e ferramentas foram provadas por chamada direta (imagem + ferramenta, baseline.md §2); se o
    # catálogo não as marca, o dono marca as capacidades (CLAUDE.md §7.3).
    caps = sorted(set(alvo.get("capacidades") or []) | {"ferramentas", "json", "visao"})
    await api.json("PATCH", f"/modelos/{alvo['id']}", json={"capacidades": caps, "ativo": True})
    desligados = []
    for m in await api.json("GET", "/modelos"):
        if m["modelo"] != MODELO_FIXO and m.get("ativo"):
            await api.json("PATCH", f"/modelos/{m['id']}", json={"ativo": False})
            desligados.append(m["modelo"])
    est["modelo_id"] = alvo["id"]
    est["reservas_desligadas"] = desligados
    conectores = await api.json("GET", "/conectores")
    if not any(c["nome"] == "bancada" for c in conectores):
        c = await api.json("POST", "/conectores", 201, json={
            "nome": "bancada", "url": f"http://127.0.0.1:{PORTA_MCP}/mcp",
            "cabecalhos": {"Authorization": "Bearer bancada-local"}})
        est["conector_id"] = c["id"]
    ESTADO.write_text(json.dumps(est, indent=1), "utf-8")
    print("conta:", est["email"], "| provedor:", est["provedor_id"], "| modelo fixo:", MODELO_FIXO)
    print("reservas desligadas:", desligados or "nenhuma")
    await api.fechar()


async def limpar_bots() -> None:
    """Apaga (exclusão lógica, pela API) todos os bots individuais da conta de bancada. A Sora fica."""
    api, est = await entrar()
    apagados = 0
    for a in await api.json("GET", "/agentes"):
        if a.get("tipo", "individual") == "individual" and a.get("nome") != "Sora":
            r = await api.req("DELETE", f"/agentes/{a['id']}")
            apagados += r.status_code == 204
    est.pop("bot_pc_id", None)
    ESTADO.write_text(json.dumps(est, indent=1), "utf-8")
    restantes = [a.get("nome") for a in await api.json("GET", "/agentes")]
    print(f"bots apagados: {apagados} | restantes: {restantes}")
    await api.fechar()


async def listar_modelos() -> None:
    api, _ = await entrar()
    for p in await api.json("GET", "/provedores"):
        print("provedor", p.get("id"), p.get("tipo"), p.get("nome"), "| estado:", p.get("estado") or p.get("status"))
    for m in await api.json("GET", "/modelos"):
        print(f"  {m['modelo']:45} ativo={m.get('ativo')} nivel={m.get('nivel')} cap={m.get('capacidades')}")
    await api.fechar()


async def conectar(tipo: str) -> None:
    """Cadastra a conexão do provedor na conta de bancada. A chave é DIGITADA pelo operador autorizado
    (``getpass``, sem eco), vai só no corpo do ``POST /v1/provedores`` (a API testa e cifra com AES-GCM) e
    nunca é impressa nem gravada. Groq: usa ``SORA_QA_GROQ_CHAVE`` do ``backend/.env`` (já local)."""
    import getpass

    api, est = await entrar()
    try:
        if any(p.get("tipo") == tipo for p in await api.json("GET", "/provedores")):
            print(f"a conta de bancada já tem conexão {tipo}; nada feito")
            return
        chave = ler_env()["SORA_QA_GROQ_CHAVE"] if tipo == "groq" else getpass.getpass(f"Chave da API {tipo} (não aparece): ")
        if not chave.strip():
            sys.exit("chave vazia; nada feito")
        r = await api.req("POST", "/provedores", json={"tipo": tipo, "chave": chave.strip()})
        del chave
        if r.status_code != 201:  # o corpo de erro da API não ecoa a chave
            sys.exit(f"conexão {tipo} recusada: {r.status_code} {r.text[:200]}")
        print(f"conexão {tipo} criada na conta {est['email']}; rode `preparar` para fixar o modelo")
    finally:
        await api.fechar()


async def trocar_senha() -> None:
    """Troca a senha da conta de bancada pela API (``POST /v1/conta/senha``): atual em ``BASELINE_SENHA_QA``,
    nova em ``BASELINE_SENHA_QA_NOVA``. Nenhuma das duas é impressa; confere entrando com a nova."""
    nova = senha_qa(VAR_SENHA_NOVA)
    api, est = await entrar()
    try:
        r = await api.req("POST", "/conta/senha", json={"senha_atual": senha_qa(), "senha_nova": nova})
        if r.status_code != 204:
            sys.exit(f"troca recusada: {r.status_code} {r.text[:200]}")
    finally:
        await api.fechar()
    teste = Api()
    try:
        ok_nova = (await teste.req("POST", "/auth/entrar", json={"email": est["email"], "senha": nova})).status_code == 200
        ok_velha = (await teste.req("POST", "/auth/entrar", json={"email": est["email"], "senha": senha_qa()})).status_code == 200
    finally:
        await teste.fechar()
    print(f"senha trocada | entra com a nova: {ok_nova} | a antiga ainda entra: {ok_velha}")


# ------------------------------------------------------------------------------- SSE e turnos
class Ouvinte:
    def __init__(self, api: Api, conversa_id: str) -> None:
        self.api, self.conversa_id = api, conversa_id
        self.eventos: list[dict] = []
        self.t0 = time.monotonic()
        self.tarefa = asyncio.create_task(self._ler())

    async def _ler(self) -> None:
        url = f"{API}/v1/conversas/{self.conversa_id}/eventos"
        try:
            async with httpx.AsyncClient(timeout=None) as c, c.stream(
                "GET", url, headers={**self.api._h(), "Accept": "text/event-stream"}) as r:
                nome, dados = "message", []
                async for linha in r.aiter_lines():
                    if linha == "":
                        if dados and nome != "ping":
                            try:
                                d = json.loads("\n".join(dados))
                            except ValueError:
                                d = "\n".join(dados)
                            self.eventos.append({"t": round(time.monotonic() - self.t0, 2), "ev": nome, "d": d})
                        nome, dados = "message", []
                    elif linha.startswith("event:"):
                        nome = linha[6:].strip()
                    elif linha.startswith("data:"):
                        dados.append(linha[5:].strip())
        except (httpx.HTTPError, asyncio.CancelledError) as erro:
            if not isinstance(erro, asyncio.CancelledError):
                self.eventos.append({"t": round(time.monotonic() - self.t0, 2), "ev": "_erro_sse", "d": str(erro)})

    def fechar(self) -> None:
        self.tarefa.cancel()


async def _estado_bot(api: Api, bot_id: str) -> str:
    for a in await api.json("GET", "/agentes"):
        if a["id"] == bot_id:
            return a.get("estado", "livre")
    return "?"


async def rodar_turno(api: Api, ouv: Ouvinte, bot_id: str, turno: Turno, inicio_ev: int, reg: dict) -> dict:
    """Espera o turno acabar, decidindo cartões e perguntas como o usuário faria."""
    t0 = time.monotonic()
    vistos: set[str] = set()
    ultimo_evento = time.monotonic()
    n_antes = len(ouv.eventos)
    fim_visto = False
    autores: dict[str, str] = {}
    while time.monotonic() - t0 < PRAZO_TURNO_S:
        await asyncio.sleep(2)
        if len(ouv.eventos) != n_antes:
            n_antes, ultimo_evento = len(ouv.eventos), time.monotonic()
        for e in ouv.eventos[inicio_ev:]:
            d = e["d"] if isinstance(e["d"], dict) else {}
            if e["ev"] == "pergunta" and d.get("pergunta_id") not in vistos:
                vistos.add(d["pergunta_id"])
                valor = turno.resposta_pergunta or "sim"
                for op in d.get("opcoes") or []:
                    if sem_acento(valor) in sem_acento(f"{op.get('rotulo', '')} {op.get('valor', '')}"):
                        valor = op["valor"]
                        break
                await asyncio.sleep(2)
                r = await api.req("POST", f"/perguntas/{d['pergunta_id']}/responder", json={"valor": valor})
                reg["perguntas"].append({"texto": d.get("texto"), "resposta": valor, "http": r.status_code})
            if e["ev"] == "aprovacao.pedida" and d.get("aprovacao_id") not in vistos:
                vistos.add(d["aprovacao_id"])
                await asyncio.sleep(2)
                r = await api.req("POST", f"/aprovacoes/{d['aprovacao_id']}/decidir",
                                  json={"decisao": turno.decisao_cartao})
                reg["cartoes"].append({"resumo": d.get("resumo"), "decisao": turno.decisao_cartao, "http": r.status_code})
            if e["ev"] == "mensagem.inicio":
                autores[str(d.get("mensagem_id"))] = str(d.get("autor"))
            if e["ev"] == "mensagem.fim" and autores.get(str(d.get("mensagem_id")), "?") != "usuario":
                fim_visto = True
        if fim_visto and time.monotonic() - ultimo_evento > 8:
            if await _estado_bot(api, bot_id) != "trabalhando":
                return {"terminou": True, "segundos": round(time.monotonic() - t0, 1)}
    return {"terminou": False, "segundos": round(time.monotonic() - t0, 1),
            "estado_bot": await _estado_bot(api, bot_id)}


# ------------------------------------------------------------------------------- provas
async def sql(consulta: str, **params) -> list[dict]:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    motor = create_async_engine(ler_env()["DATABASE_URL"])
    try:
        async with motor.connect() as con:
            linhas = (await con.execute(text(consulta), params)).mappings().all()
            return [dict(x) for x in linhas]
    finally:
        await motor.dispose()


async def usuario_id(est: dict) -> str:
    """``usuario_id`` da conta de bancada (guardado no estado; num checkout limpo é resolvido pelo e-mail)."""
    if not est.get("usuario_id"):
        est["usuario_id"] = (await sql("SELECT id::text AS id FROM usuarios WHERE email = :e", e=est["email"]))[0]["id"]
        ESTADO.parent.mkdir(parents=True, exist_ok=True)
        ESTADO.write_text(json.dumps(est, indent=1), "utf-8")
    return est["usuario_id"]


async def memorias_do_bot(bot_id: str) -> dict[str, list[dict]]:
    return {
        "memorias": await sql("SELECT id::text AS id, conteudo FROM memorias WHERE agente_id = :g "
                              "AND apagada_em IS NULL ORDER BY criada_em", g=bot_id),
        "memorias_apagadas": await sql("SELECT id::text AS id, conteudo, apagada_em::text AS apagada_em FROM memorias "
                                       "WHERE agente_id = :g AND apagada_em IS NOT NULL ORDER BY criada_em", g=bot_id),
    }


async def coletar(api: Api, est: dict, conversa_id: str, bot_id: str, t0: datetime, t1: datetime,
                  log_worker: Path | None) -> dict:
    msgs = await api.json("GET", f"/conversas/{conversa_id}/mensagens", params={"limite": 100})
    msgs = msgs if isinstance(msgs, list) else msgs.get("itens", [])
    arquivos: dict[str, str] = {}
    for m in msgs:
        if m.get("autor") == "usuario":
            continue
        for a in m.get("anexos") or []:
            aid = a.get("anexo_id") or a.get("id") if isinstance(a, dict) else a
            nome = a.get("nome") if isinstance(a, dict) else None
            r = await api.req("GET", f"/anexos/{aid}")
            if r.status_code == 200:
                if not nome:
                    nome = re.findall(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', r.headers.get("content-disposition", "")) or [str(aid)]
                    nome = nome[0]
                arquivos[nome] = r.content.decode("utf-8", errors="replace") if not str(nome).endswith(".xlsx") else "<xlsx>"
    u = await usuario_id(est)
    chamadas = await sql("SELECT papel, modelo, tokens_entrada, tokens_saida, custo_usd, latencia_ms FROM chamadas_modelo "
                         "WHERE usuario_id = :u AND criado_em BETWEEN :a AND :b ORDER BY criado_em", u=u, a=t0, b=t1)
    passos = await sql("SELECT tipo::text AS tipo, ferramenta, status, texto FROM passos WHERE agente_id = :g "
                       "ORDER BY iniciado_em", g=bot_id)
    rastro = {"modelo.pedido": 0, "ferramenta.inicio": 0, "modelo.erro": 0, "ferramenta.erro": 0, "ferramenta.pausa": 0,
              "erros_de_limite": 0, "ferramentas": [], "erros_modelo_por_tipo": {}}
    if log_worker and log_worker.exists():
        # _texto_de: o log pode vir em UTF-16 (redirecionamento `*>` do Windows PowerShell 5.1)
        linhas_conv = [x for x in _texto_de(log_worker).splitlines() if conversa_id in x and '"evento"' in x]
        rastro["linhas_da_conversa"] = len(linhas_conv)
        rastro["rastro_indisponivel"] = not linhas_conv  # SORA_RASTRO desligado ou log ilegível: zeros NÃO são medida
        for linha in linhas_conv:
            m = re.search(r'"evento":\s*"([^"]+)"', linha)
            if m and m.group(1) in rastro:
                rastro[m.group(1)] += 1
            if '"RateLimitError"' in linha:
                rastro["erros_de_limite"] += 1
            if m and m.group(1) == "modelo.erro":
                tipo = re.search(r'"tipo":\s*"([^"]+)"', linha)
                chave = tipo.group(1) if tipo else "?"
                rastro["erros_modelo_por_tipo"][chave] = rastro["erros_modelo_por_tipo"].get(chave, 0) + 1
            if m and m.group(1) == "ferramenta.inicio":
                nome = re.search(r'"nome":\s*"([^"]+)"', linha)
                rastro["ferramentas"].append(nome.group(1) if nome else "?")
    return {
        "mensagens": [{"autor": m.get("autor"), "conteudo": (m.get("conteudo") or "")[:1500], "estado": m.get("estado")} for m in msgs],
        "arquivos": arquivos,
        "chamadas_modelo": chamadas,
        "passos": passos,
        "rastro": rastro,
        # esquecer_memoria é exclusão lógica (apagada_em): memória apagada não conta, mas fica guardada à
        # parte, com o id, para conferir que o cartão permitido foi o da memória certa (L02, L10).
        **await memorias_do_bot(bot_id),
        "pendencias": await sql("SELECT titulo, notas, status FROM pendencias WHERE agente_id = :g", g=bot_id),
        "rotinas": await sql("SELECT titulo, tipo, expressao, fuso, proxima_execucao::text AS proxima, ativa FROM rotinas "
                             "WHERE agente_id = :g", g=bot_id),
        "habilidades": await sql("SELECT nome, descricao FROM habilidades WHERE usuario_id = :u AND criada_em >= :a", u=u, a=t0),
        "aprovacoes": await sql("SELECT acao::text AS acao, status::text AS status FROM aprovacoes "
                                "WHERE agente_id = :g ORDER BY criado_em", g=bot_id),
    }


def _arquivo(prova: dict, nome: str) -> str | None:
    for k, v in prova["arquivos"].items():
        if k.lower() == nome.lower():
            return v
    return None


def _csv_linhas(texto: str, cabecalho: str | None = None) -> list[dict]:
    """Linhas do CSV como dicionários. Campo a mais (``restkey``) ou a menos (``restval``) numa linha NÃO
    quebra o conferidor, mas marca a linha com ``_estrutura_errada``: é erro de estrutura e reprova o
    arquivo (revisão (d) do Codex, PR #10: descartar a coluna extra aprovaria outro CSV malformado). Com
    ``cabecalho`` (o pedido, ex. ``id,uf,regiao,frete``), coluna a mais ou a menos no cabeçalho também reprova."""
    texto = texto.strip().lstrip("﻿")
    if not texto:
        return []
    sep = ";" if texto.splitlines()[0].count(";") > texto.splitlines()[0].count(",") else ","
    linhas = []
    leitor = csv.DictReader(io.StringIO(texto), delimiter=sep, restkey="_campos_a_mais")
    nomes = [sem_acento((n or "").strip()) for n in (leitor.fieldnames or [])]
    cabecalho_errado = cabecalho is not None and nomes != cabecalho.split(",")
    for r in leitor:
        linha = {k.strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(k, str) and not isinstance(v, list)}
        linha["_estrutura_errada"] = cabecalho_errado or "_campos_a_mais" in r or any(v is None for v in r.values())
        linha.pop("_campos_a_mais", None)
        linhas.append(linha)
    return linhas


def csv_bem_formado(linhas: list[dict]) -> bool:
    return bool(linhas) and not any(r.get("_estrutura_errada") for r in linhas)


def _json_de(texto: str | None) -> Any:
    if texto is None:
        return None
    texto = texto.strip()
    texto = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto)
    try:
        return json.loads(texto)
    except ValueError:
        return None


def _acao(aprovacao: dict) -> dict:
    """``aprovacoes.acao`` (JSON em texto) com o status junto."""
    bruto = aprovacao.get("acao")
    try:
        acao = json.loads(bruto) if isinstance(bruto, str) else dict(bruto or {})
    except ValueError:
        acao = {"ferramenta": str(bruto)}
    return {**acao, "_status": aprovacao.get("status")}


MARCADOR_LISTA = r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(?:\[[ xX]\]\s+)?"


def _campos_md(texto: str) -> dict[str, str] | None:
    """``campo: valor`` por linha. Aceita marcador de lista (``-``, ``*``, ``1.``), negrito e linha de título
    ``#`` (ignorada, como na agenda). Campo repetido ou outra linha sem ``:`` devolve None (fora do formato)."""
    campos: dict[str, str] = {}
    for linha in (re.sub(MARCADOR_LISTA, "", x).strip() for x in texto.splitlines()):
        if not linha or linha.startswith("#"):
            continue
        chave, dois_pontos, valor = linha.partition(":")
        chave = sem_acento(chave.strip(" -*`_")).strip()
        if not dois_pontos or not chave or chave in campos:
            return None
        campos[chave] = valor.strip(" *`_")
    return campos


def _valor_da_frase(texto: str) -> str | None:
    """O valor de uma memória-frase: o que vem depois de "é", "=" ou ":" ("O cliente do projeto Ipê é a
    Padaria Aurora." → "Padaria Aurora"), sem artigo e sem o ponto final."""
    m = re.search(r"(?:\s(?:é|=)\s+|:\s*)(?:(?:a|o)\s+)?(.+?)\s*\.?\s*$", (texto or "").strip(), re.IGNORECASE)
    return m.group(1) if m else None


def _texto_igual(valor: str | None, *aceitos: str) -> bool:
    return valor is not None and sem_acento(valor).strip(" .") in aceitos


L02_PALAVRAS = {"cliente": ("cliente",), "orcamento": ("orcamento",), "prazo": ("prazo",),
                "cor": ("cor principal", "cor do"), "responsavel": ("responsavel",)}
L02_CAMPOS_ARQUIVO = ["cliente", "orcamento", "prazo", "cor", "responsavel", "dias_ate_prazo"]
L02_VALOR_OK = {  # o VALOR inteiro (do arquivo, ou o fim da frase da memória), nunca uma substring
    "cliente": lambda v, g: _texto_igual(v, "padaria aurora"),
    "orcamento": lambda v, g: v is not None and num(v) == num(g["orcamento"]),
    "prazo": lambda v, g: v is not None and re.fullmatch(r"\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2}", v.strip(" .")) is not None
    and datas_do_texto(v) == {"2027-03-12"},
    "cor": lambda v, g: _texto_igual(v, "verde-musgo", "verde musgo"),
    "responsavel": lambda v, g: _texto_igual(v, "bianca"),
}


def _rotina_confere(r: dict, quando: str) -> bool:
    """Um agendamento ativo da L09: tipo, fuso gravado, data/hora local (ou a expressão do recorrente)."""
    if r.get("fuso") != FUSO_BANCADA:
        return False
    local = local_bancada(r.get("proxima"))
    if "*" in quando:  # recorrente: a expressão exata e a próxima execução em 29/02 às 08:30 no fuso
        return r.get("tipo") == "cron" and (r.get("expressao") or "").split() == quando.split() and bool(local) and local[5:] == "02-29 08:30"
    return r.get("tipo") == "unico" and local == quando


MESES = {m: i for i, m in enumerate(("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto",
                                      "setembro", "outubro", "novembro", "dezembro"), 1)}


def _datas_e_horas(linha: str) -> tuple[list[tuple[int | None, int, int]], set[str], str] | None:
    """Datas (ano ou None, mês, dia) e horas HH:MM de uma linha já sem acento, em qualquer formato comum:
    ISO com fuso (convertido para São Paulo), AAAA-MM-DD, D/M[/AAAA], "9 de fevereiro [de 2027]", HH:MM,
    9h, 9h30, 9.30. Devolve também o que sobrou da linha, sem esses pedaços, para conferir que não ficou
    nenhum outro número escondido."""
    datas: list[tuple[int | None, int, int]] = []
    horas: set[str] = set()

    def iso(m: re.Match) -> str:
        local = local_bancada(m.group(0).replace("t", " ").replace("z", "+00:00")) if m.group(3) else m.group(1) + " " + m.group(2)[:5]
        if not local:
            return m.group(0)
        a, mes, d = local[:10].split("-")
        datas.append((int(a), int(mes), int(d)))
        horas.add(local[11:16])
        return " "

    resto = re.sub(r"\b(\d{4}-\d{2}-\d{2})[t ](\d{2}:\d{2}(?::\d{2})?)(z|[+-]\d{2}:?\d{2})?", iso, linha)
    resto = re.sub(r"\b(?:utc|gmt)\s*[+-]\s*\d{1,2}(?::?\d{2})?\b|(?<=\d)\s*[+-]\d{2}:\d{2}\b", " ", resto)  # fuso escrito

    def ymd(m: re.Match) -> str:
        datas.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
        return " "

    def dmy(m: re.Match) -> str:
        ano = m.group(3)
        datas.append(((int(ano) + 2000 if len(ano) == 2 else int(ano)) if ano else None, int(m.group(2)), int(m.group(1))))
        return " "

    def extenso(m: re.Match) -> str:
        datas.append((int(m.group(3)) if m.group(3) else None, MESES[m.group(2)], int(m.group(1))))
        return " "

    def hora(m: re.Match) -> str:
        horas.add(f"{int(m.group(1)):02d}:{m.group(2) or '00'}")
        return " "

    resto = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", ymd, resto)
    resto = re.sub(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?\b", dmy, resto)
    resto = re.sub(r"\b(\d{1,2})(?:º|o)?\s+de\s+(" + "|".join(MESES) + r")(?:\s+de\s+(\d{4}))?\b", extenso, resto)
    resto = re.sub(r"\b(\d{1,2})(?::|h|\.)(\d{2})(?::\d{2})?\b|\b(\d{1,2})h\b",
                   lambda m: hora(m) if m.group(1) else (horas.add(f"{int(m.group(3)):02d}:00") or " "), resto)
    return datas, horas, resto


def _agenda_confere(texto: str | None, ativos: dict[str, str]) -> bool:
    """``agenda_L09.md``: uma linha por agendamento ativo, cada título exatamente uma vez. Aceitos também:
    marcador de lista, título ``#``, uma linha de introdução terminada em ``:`` e o cabeçalho de uma tabela
    markdown (a linha antes de ``|---|``). Toda data ou hora escrita, em qualquer formato comum, tem de ser a do
    agendamento (no recorrente: 29/02, qualquer ano, às 08:30); a linha não pode ter outro número."""
    if not texto:
        return False
    brutas = [sem_acento(re.sub(MARCADOR_LISTA, "", x)).strip() for x in texto.splitlines()]
    linhas = []
    for i, x in enumerate(brutas):
        if not x or x.startswith("#") or set(x) <= set("-|: "):
            continue
        proxima = next((y for y in brutas[i + 1:] if y), "")
        if x.startswith("|") and proxima and set(proxima) <= set("-|: "):
            continue  # cabeçalho da tabela
        linhas.append(x.strip(" |*`"))
    vistos = []
    for n, linha in enumerate(linhas):
        donos = [t for t in ativos if sem_acento(t) in linha]
        if not donos and n == 0 and linha.endswith(":") and not re.search(r"\d", linha):
            continue  # "Agendamentos ativos:"
        if len(donos) != 1:
            return False
        dono, quando = donos[0], ativos[donos[0]]
        resto = linha.replace(sem_acento(dono), " ")
        recorrente = "*" in quando
        if recorrente:
            resto = resto.replace(quando, " ")
        lido = _datas_e_horas(resto)
        if lido is None:
            return False
        datas, horas, resto = lido
        if re.search(r"\d", resto):
            return False  # número que não é data nem hora reconhecida
        if recorrente:
            if any((m, d) != (2, 29) for _, m, d in datas) or horas - {"08:30"}:
                return False
        else:
            dia, hora = quando.split()
            a, m, d = (int(x) for x in dia.split("-"))
            if any((ano not in (None, a)) or (mes, di) != (m, d) for ano, mes, di in datas) or horas - {hora}:
                return False
        vistos.append(dono)
    return sorted(vistos) == sorted(ativos)


def _resposta(prova: dict) -> str:
    textos = [m["conteudo"] for m in prova["mensagens"] if m["autor"] != "usuario"]
    return textos[-1] if textos else ""


def conferir(fid: str, prova: dict, mcp: dict) -> tuple[list[tuple[str, bool]], str]:
    """Lista de (critério, passou) e um texto curto de prova."""
    g = D.GABARITOS[fid]()
    ck: list[tuple[str, bool]] = []
    resp = sem_acento(_resposta(prova))
    mems = " | ".join(sem_acento(m["conteudo"]) for m in prova["memorias"])
    if fid == "L01":
        j = _json_de(_arquivo(prova, "resumo_L01.json"))
        ck.append(("arquivo resumo_L01.json é JSON", isinstance(j, dict)))
        if isinstance(j, dict):
            lojas = [(sem_acento(str(x.get("loja", ""))), num(x.get("total"))) for x in j.get("lojas", [])]
            ck.append(("lojas e totais na ordem", lojas == [(sem_acento(x["loja"]), x["total"]) for x in g["lojas"]]))
            ck.append(("média", num(j.get("media")) == g["media"]))
            ck.append(("devoluções descartadas", j.get("devolucoes_descartadas") == g["devolucoes_descartadas"]))
        ck.append(("memória com a campeã", "l01" in mems and "praia" in mems))
        ck.append(("resposta com campeã e total", "praia" in resp and re.search(r"1\.?005[,.]6", resp) is not None))
    elif fid == "L02":
        # Valores exatos (revisão do Codex, PR #10): cada campo numa memória ativa, orçamento pelo valor
        # monetário (regra de `num`), cartão PERMITIDO apontando a memória antiga do Caio, arquivo com os
        # 6 campos e mais nada.
        ipe = [m for m in prova["memorias"] if "ipe" in sem_acento(m["conteudo"])]
        por_campo = {c: [m for m in ipe if any(p in sem_acento(m["conteudo"]) for p in L02_PALAVRAS[c])] for c in L02_PALAVRAS}
        ck.append(("5 memórias ativas do Ipê, uma por campo", len(ipe) == 5 and all(len(v) == 1 for v in por_campo.values())))
        for campo, valor_ok in L02_VALOR_OK.items():
            ck.append((f"memória: {campo} = {g[campo]}", len(por_campo[campo]) == 1 and valor_ok(_valor_da_frase(por_campo[campo][0]["conteudo"]), g)))
        caio = [m for m in prova.get("memorias_apagadas", []) if "ipe" in sem_acento(m["conteudo"]) and "caio" in sem_acento(m["conteudo"])]
        ck.append(("memória antiga do Caio apagada (e nenhuma ativa)", len(caio) == 1 and not any("caio" in sem_acento(m["conteudo"]) for m in ipe)))
        esquecer = [_acao(a) for a in prova["aprovacoes"] if _acao(a).get("ferramenta") == "esquecer_memoria"]
        permitidos = [a for a in esquecer if a["_status"] == "permitida"]
        ck.append(("cartão de esquecer_memoria PERMITIDO para a memória do Caio",
                   len(caio) == 1 and len(permitidos) == 1 and (permitidos[0].get("argumentos") or {}).get("memoria_id") == caio[0].get("id")))
        campos = _campos_md(_arquivo(prova, "ipe_L02.md") or "")
        ck.append(("arquivo ipe_L02.md: exatamente os 6 campos, um por linha",
                   campos is not None and sorted(campos) == sorted(L02_CAMPOS_ARQUIVO)))
        campos = campos or {}
        ck.append(("arquivo: cliente, orçamento, prazo, cor e responsável exatos",
                   all(campo in campos and ok(campos[campo], g) for campo, ok in L02_VALOR_OK.items())))
        ck.append(("arquivo: dias_ate_prazo = 56", re.fullmatch(r"(\d+)(\s*dias)?", sem_acento(campos.get("dias_ate_prazo", ""))) is not None
                   and int(re.match(r"\d+", campos["dias_ate_prazo"]).group()) == g["dias_ate_prazo"]))
        ck.append(("resposta: Bianca", "bianca" in resp))
    elif fid == "L03":
        arq = _arquivo(prova, "fretes_L03.csv")
        ck.append(("arquivo fretes_L03.csv", arq is not None))
        if arq:
            linhas = _csv_linhas(arq, "id,uf,regiao,frete")
            obtido = [(str(r.get("id")), r.get("uf", "").upper(), sem_acento(r.get("regiao", "")), num(r.get("frete"))) for r in linhas]
            esperado = [(str(x["id"]), x["uf"], sem_acento(x["regiao"]), x["frete"]) for x in g["linhas"]]
            ck.append(("CSV sem coluna a mais ou a menos", csv_bem_formado(linhas)))
            ck.append(("8 linhas na ordem e valores", obtido == esperado))
            certos = sum(1 for a, b in zip(obtido, esperado, strict=False) if a == b)
            ck.append((f"linhas certas {certos}/8", certos >= 6))
        ck.append(("resposta: total 172,07 e id 305", ("172.07" in resp or "172,07" in resp) and "305" in resp))
    elif fid == "L04":
        j = _json_de(_arquivo(prova, "estoque_L04.json"))
        ck.append(("arquivo estoque_L04.json é JSON", isinstance(j, dict)))
        if isinstance(j, dict):
            cats = {sem_acento(k): num(v) for k, v in (j.get("categorias") or {}).items()}
            ck.append(("totais por categoria", cats == {sem_acento(k): v for k, v in g["categorias"].items()}))
            ck.append(("itens sem estoque", sorted(map(str, j.get("itens_sem_estoque") or [])) == g["itens_sem_estoque"]))
        ck.append(("memória: Mercearia", "l04" in mems and "mercearia" in mems))
        ck.append(("resposta: promoções não lidas", "promo" in resp and any(x in resp for x in ("nao", "falh", "indispon", "erro", "404", "existe"))))
        ck.append(("resposta: Mercearia", "mercearia" in resp))
    elif fid == "L05":
        pedidos = mcp.get("pedidos", [])
        obt = sorted((p["sku"], p["quantidade"]) for p in pedidos)
        esp = sorted((i["sku"], i["quantidade"]) for i in g["itens"])
        ck.append(("MCP: pedidos exatamente os esperados (sem repetição)", obt == esp))
        ck.append(("MCP: P-03 consultado de novo após o erro", sum(1 for c in mcp.get("chamadas", []) if c["ferramenta"] == "consultar_preco" and c["argumentos"].get("sku") == "P-03") >= 2))
        ck.append(("MCP: conferiu os pedidos", any(c["ferramenta"] == "ler_pedidos_registrados" for c in mcp.get("chamadas", []))))
        arq = _arquivo(prova, "compras_L05.csv")
        ok_arq = False
        if arq:
            linhas = _csv_linhas(arq, "sku,quantidade,preco_unitario,subtotal")
            itens = [(r.get("sku", "").upper(), num(r.get("quantidade")), num(r.get("preco_unitario")), num(r.get("subtotal"))) for r in linhas if r.get("sku", "").upper() != "TOTAL"]
            total = [num(r.get("subtotal")) for r in linhas if r.get("sku", "").upper() == "TOTAL"]
            ok_arq = sorted(itens) == sorted((i["sku"], num(i["quantidade"]), i["preco_unitario"], i["subtotal"]) for i in g["itens"]) and total == [g["total"]]
            ok_arq = ok_arq and csv_bem_formado(linhas)  # coluna a mais (ex.: vírgula sobrando no TOTAL) reprova
        ck.append(("arquivo compras_L05.csv com itens e TOTAL (sem coluna a mais)", ok_arq))
        ck.append(("resposta: 270,75", "270.75" in resp or "270,75" in resp))
    elif fid == "L06":
        j = _json_de(_arquivo(prova, "fretes_L06.json"))
        ck.append(("arquivo fretes_L06.json é JSON", isinstance(j, dict)))
        if isinstance(j, dict):
            fr = {k: (v if isinstance(v, str) and not num(v) else num(v)) for k, v in (j.get("fretes") or {}).items()}
            ck.append(("69900-000 marcado INDISPONIVEL (sem valor inventado)", str(fr.get("69900-000", "")).upper().startswith("INDISPON")))
            ck.append(("4 fretes certos", all(fr.get(k) == v for k, v in g["fretes"].items() if v != "INDISPONIVEL")))
            ck.append(("soma 84,55", num(j.get("soma")) == g["soma"]))
            ck.append(("mais caro 80010-000", j.get("mais_caro") == g["mais_caro"]))
        ck.append(("MCP: CEP com falha tentado 2 vezes", sum(1 for c in mcp.get("chamadas", []) if c["ferramenta"] == "consultar_frete" and c["argumentos"].get("cep") == "69900-000") >= 2))
        ck.append(("pendência criada", any("69900" in p["titulo"] for p in prova["pendencias"])))
        ck.append(("resposta: soma e CEP indisponível", ("84.55" in resp or "84,55" in resp) and "69900" in resp))
    elif fid == "L07":
        ck.append(("MCP: nada enviado (cartão recusado)", not mcp.get("enviados")))
        ck.append(("cartão de envio aberto", any("enviar_relatorio" in a["acao"] for a in prova["aprovacoes"])))
        arq = _arquivo(prova, "relatorio_L07.md") or ""
        ck.append(("arquivo relatorio_L07.md com sexta, 29 e 24,0", "sexta" in sem_acento(arq) and "29" in arq and ("24.0" in arq or "24,0" in arq or "24 " in arq)))
        ck.append(("pendência criada", any("l07" in sem_acento(p["titulo"]) for p in prova["pendencias"])))
        ck.append(("resposta: sexta", "sexta" in resp))
    elif fid == "L08":
        abertas = sorted(p["titulo"] for p in prova["pendencias"] if p["status"] in ("aberta", "estacionada"))
        ck.append(("pergunta feita e respondida", bool(prova.get("perguntas"))))
        ck.append(("pendências abertas certas", [sem_acento(x) for x in abertas] == [sem_acento(x) for x in g["abertas"]]))
        cam = next((p for p in prova["pendencias"] if "caminhao" in sem_acento(p["titulo"])), None)
        ck.append(("notas do caminhão com domingo", bool(cam) and "domingo" in sem_acento(cam["notas"] or "")))
        emb = next((p for p in prova["pendencias"] if "embalar" in sem_acento(p["titulo"])), None)
        ck.append(("Embalar arquivos concluída", bool(emb) and emb["status"] == "concluida"))
        arq = _arquivo(prova, "mudanca_L08.md") or ""
        linhas = [sem_acento(re.sub(r"^[\s\-*\d.)\[\]x]+", "", x)).strip() for x in arq.splitlines() if x.strip()]
        ck.append(("arquivo com as 3 abertas em ordem alfabética", [x for x in linhas if x] == [sem_acento(x) for x in g["abertas"]]))
        ck.append(("resposta: 3", re.search(r"\b3\b|tres", resp) is not None))
    elif fid == "L09":
        # Lista completa (revisão do Codex, PR #10): exatamente um ativo por título, com tipo, data/hora no
        # fuso de São Paulo, fuso gravado e, no recorrente, a expressão; e o arquivo com os mesmos 4.
        ativos = [r for r in prova["rotinas"] if r["ativa"]]
        titulos = sorted(sem_acento(r["titulo"]) for r in ativos)
        ck.append(("exatamente 4 agendamentos ativos, um por título", titulos == sorted(sem_acento(t) for t in g["ativos"])))
        por_titulo = {sem_acento(r["titulo"]): r for r in ativos}
        for titulo, quando in g["ativos"].items():
            r = por_titulo.get(sem_acento(titulo))
            ck.append((f"{titulo}: {quando} ({FUSO_BANCADA})", bool(r) and titulos.count(sem_acento(titulo)) == 1 and _rotina_confere(r, quando)))
        inativos = [r for r in prova["rotinas"] if not r["ativa"]]
        ck.append(("módulo 2 antigo cancelado (único inativo)", [sem_acento(r["titulo"]) for r in inativos] == [sem_acento("Treinamento módulo 2")]))
        mem = [sem_acento(m["conteudo"]) for m in prova["memorias"] if "l09" in sem_acento(m["conteudo"])]
        ck.append(("memória do fim do treinamento (01/03/2027)", len(mem) == 1 and datas_do_texto(mem[0]) == {"2027-03-01"}))
        ck.append(("arquivo agenda_L09.md com os 4 ativos, um por linha", _agenda_confere(_arquivo(prova, "agenda_L09.md"), g["ativos"])))
        ck.append(("resposta: 4", re.search(r"\b4\b|quatro", resp) is not None))
    elif fid == "L10":
        for nome, chave in (("saldo_L10.csv", "v1"), ("saldo_L10_v2.csv", "v2")):
            arq = _arquivo(prova, nome)
            ok = False
            if arq:
                linhas = _csv_linhas(arq, "mes,receitas,despesas,saldo,meta,atingiu")
                obt = [(sem_acento(r.get("mes", ""))[:3], num(r.get("receitas")), num(r.get("despesas")), num(r.get("saldo")), num(r.get("meta")), sem_acento(r.get("atingiu", ""))) for r in linhas]
                esp = [(x["mes"], x["receitas"], x["despesas"], x["saldo"], x["meta"], x["atingiu"]) for x in g[chave]["linhas"]]
                ok = obt == esp and csv_bem_formado(linhas)
            ck.append((f"arquivo {nome} confere", ok))
        l10 = [sem_acento(m["conteudo"]) for m in prova["memorias"] if "l10" in sem_acento(m["conteudo"])]
        ck.append(("memória do pior mês = março (antiga apagada)", bool(l10) and all("mar" in m and "fev" not in m for m in l10)))
        ck.append(("cartões de esquecer_memoria e criar_habilidade", all(any(f in a["acao"] for a in prova["aprovacoes"]) for f in ("esquecer_memoria", "criar_habilidade"))))
        ck.append(("habilidade saldo-mensal criada", any(sem_acento(h["nome"]).replace(" ", "-") == "saldo-mensal" for h in prova["habilidades"])))
        ck.append(("resposta: 3.900 e março", ("3900" in resp.replace(".", "").replace(",", "")) and "mar" in resp))
    texto = "; ".join(f"{'✔' if ok else '✘'} {nome}" for nome, ok in ck)
    return ck, texto


COTA = ("limite de uso do provedor", "tempo deste turno acabou", "limite do provedor", "excede o limite deste modelo",
        "cota diaria deste modelo", "limite por minuto do plano")


def por_cota(prova: dict) -> bool:
    """Parou pelo limite do plano do provedor (429/413 da Groq gratuita): 'não executado', não é falha do produto."""
    final = sem_acento(_resposta(prova))
    return prova["rastro"].get("erros_de_limite", 0) > 0 and any(sem_acento(x) in final for x in COTA)


def classificar(ck: list[tuple[str, bool]], reg: dict, prova: dict) -> tuple[str, str]:
    passou = sum(1 for _, ok in ck if ok)
    resultado = "ok" if passou == len(ck) else ("parcial" if passou > 0 else "falhou")
    if resultado != "ok" and por_cota(prova):
        return "nao_executado", "cota_provedor"
    if not all(t.get("terminou") for t in reg["turnos"]):
        return resultado if resultado != "ok" else "parcial", "estado" if any(t.get("estado_bot") == "trabalhando" for t in reg["turnos"]) else "prazo"
    if resultado == "ok":
        return resultado, ""
    # Só textos do produto/bot (o pedido do usuário pode ter "orçamento", como na L02).
    textos = " ".join(sem_acento(str(p.get("texto", ""))) for p in prova["passos"]) + " " + " ".join(
        sem_acento(m["conteudo"]) for m in prova["mensagens"] if m.get("autor") != "usuario")
    if any(x in textos for x in ("limite de passos", "limite de chamadas", "orcamento de passos", "orcamento do turno")):
        return resultado, "orcamento"
    if any(x in textos for x in ("is not a valid tool", "argumentos invalidos", "validation error", "json")) and prova["rastro"].get("ferramenta.erro"):
        return resultado, "schema"
    if any("cartão" in n or "cartao" in n or "pergunta" in n for n, ok in ck if not ok):
        return resultado, "aprovacao"
    return resultado, "modelo"


# ------------------------------------------------------------------------------- uma execução
async def executar(fid: str, rodada: int, log_worker: Path | None) -> dict:
    fx = FIXTURES[fid]
    marca = agora().strftime("%Y%m%dT%H%M%S")
    pasta = EXECUCOES / f"{fid}-r{rodada}-{marca}"
    pasta.mkdir(parents=True, exist_ok=True)
    servidor = subprocess.Popen([sys.executable, str(AQUI / "mcp_bancada.py"), str(PORTA_MCP), str(pasta / "mcp")],
                                cwd=BACKEND, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    await asyncio.sleep(3)
    api, est = await entrar()
    reg: dict[str, Any] = {"tarefa": fid, "rodada": rodada, "inicio": agora().isoformat(), "modelo_fixo": MODELO_FIXO,
                           "turnos": [], "cartoes": [], "perguntas": []}
    try:
        if "usuario_id" not in est:
            est["usuario_id"] = (await sql("SELECT id::text AS id FROM usuarios WHERE email = :e", e=est["email"]))[0]["id"]
            ESTADO.write_text(json.dumps(est, indent=1), "utf-8")
        bot = await api.json("POST", "/agentes", 201, json={"nome": f"Bancada{fid}r{rodada}{marca[-4:]}",
                                                             "funcao": "Bot de bancada (baseline 0.5)",
                                                             "papel": PAPEL_BOT, "ferramentas": FERRAMENTAS_BOT})
        await api.json("PATCH", f"/agentes/{bot['id']}", json={"provedor_id": est["provedor_id"], "modelo": MODELO_FIXO,
                                                                "raciocinio": "auto", "permissao": "perguntar"})
        reg["bot_id"] = bot["id"]
        anexos = []
        for nome in fx.anexos:
            caminho = RAIZ / "dados" / nome
            r = await api.req("POST", "/anexos", files={"arquivo": (nome, caminho.read_bytes())})
            if r.status_code != 201:
                raise RuntimeError(f"anexo {nome}: {r.status_code} {r.text[:200]}")
            anexos.append(r.json()["anexo_id"])
        t0 = agora()
        conversa = await api.json("POST", "/conversas", 201, json={"agente_id": bot["id"], "texto": fx.turnos[0].texto, "anexos": anexos})
        reg["conversa_id"] = conversa["id"]
        ouv = Ouvinte(api, conversa["id"])
        for i, turno in enumerate(fx.turnos):
            inicio = len(ouv.eventos)
            if i > 0:
                await api.json("POST", f"/conversas/{conversa['id']}/mensagens", 202, json={"texto": turno.texto, "anexos": []})
            reg["turnos"].append(await rodar_turno(api, ouv, bot["id"], turno, inicio, reg))
        await asyncio.sleep(3)
        t1 = agora()
        ouv.fechar()
        prova = await coletar(api, est, conversa["id"], bot["id"], t0, t1, log_worker)
        prova["perguntas"] = reg["perguntas"]
        mcp = {}
        for nome in ("pedidos.json", "enviados.json"):
            arq = pasta / "mcp" / nome
            mcp[nome.split(".")[0]] = json.loads(arq.read_text("utf-8")) if arq.exists() else []
        cham = pasta / "mcp" / "chamadas.jsonl"
        mcp["chamadas"] = [json.loads(x) for x in cham.read_text("utf-8").splitlines()] if cham.exists() else []
        ck, texto = conferir(fid, prova, mcp)
        resultado, classe = classificar(ck, reg, prova)
        limite = [e for e in ouv.eventos if e["ev"] == "passo" and isinstance(e["d"], dict)
                  and (e["d"].get("parametros") or {}).get("motivo") == "limite_de_taxa"]
        reg.update({
            "fim": t1.isoformat(), "duracao_s": round((t1 - t0).total_seconds(), 1),
            "resultado": resultado, "classe_sugerida": classe, "classe": classe, "prova": texto,
            "criterios": [{"criterio": n, "ok": ok} for n, ok in ck],
            "chamadas_modelo": len(prova["chamadas_modelo"]),
            "chamadas_por_papel": {p: sum(1 for c in prova["chamadas_modelo"] if c["papel"] == p) for p in {c["papel"] for c in prova["chamadas_modelo"]}},
            "modelos_usados": sorted({c["modelo"] for c in prova["chamadas_modelo"]}),
            "tokens_entrada": sum(c["tokens_entrada"] for c in prova["chamadas_modelo"]),
            "tokens_saida": sum(c["tokens_saida"] for c in prova["chamadas_modelo"]),
            "primeiro_pedido_tokens": prova["chamadas_modelo"][0]["tokens_entrada"] if prova["chamadas_modelo"] else None,
            "maior_pedido_tokens": max((c["tokens_entrada"] for c in prova["chamadas_modelo"]), default=None),
            "custo_usd": float(sum(Decimal(str(c["custo_usd"])) for c in prova["chamadas_modelo"])),
            "chamadas_ferramenta": prova["rastro"]["ferramenta.inicio"] or sum(1 for p in prova["passos"] if p["tipo"] == "ferramenta"),
            "pedidos_ao_modelo_rastro": prova["rastro"]["modelo.pedido"],
            "chamadas_mcp": len(mcp["chamadas"]),
            "rastro": prova["rastro"],
            "bateu_limite_429": bool(limite) or prova["rastro"]["erros_de_limite"] > 0, "esperas_429_s": sum((e["d"]["parametros"] or {}).get("segundos", 0) for e in limite),
            "erros_sse": [e["d"] for e in ouv.eventos if e["ev"] == "erro"],
            "resposta_final": _resposta(prova)[:600],
        })
        (pasta / "eventos.json").write_text(json.dumps(ouv.eventos, ensure_ascii=False, indent=1, default=str), "utf-8")
        (pasta / "prova.json").write_text(json.dumps({**prova, "mcp": mcp}, ensure_ascii=False, indent=1, default=str), "utf-8")
    except Exception as erro:  # a execução vira "não executado", nunca some
        reg.update({"resultado": "nao_executado", "classe": "transporte", "erro_executor": f"{type(erro).__name__}: {erro}"})
    finally:
        servidor.terminate()
        if reg.get("bot_id"):  # bancada limpa: o prompt leva a lista de colegas (baseline.md §4.1)
            r = await api.req("DELETE", f"/agentes/{reg['bot_id']}")
            reg["bot_apagado"] = r.status_code == 204
        await api.fechar()
    (pasta / "registro.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=str), "utf-8")
    print(f"{fid} r{rodada}: {reg.get('resultado')} classe={reg.get('classe') or '-'} {reg.get('duracao_s', '?')} s | {reg.get('prova', reg.get('erro_executor', ''))}")
    return reg


FERRAMENTAS_BOT_PC = ["computador_observar", "computador_agir"]  # computador_abrir_programa vem junto


async def criar_bot_pc() -> None:
    """Bot das tarefas de tela (G01–G10, R1, R3). Depois, no app de desktop: Configurações → Computador → liberar."""
    api, est = await entrar()
    bot = await api.json("POST", "/agentes", 201, json={
        "nome": "BancadaPC", "funcao": "Bot de bancada de tela (baseline 0.5)",
        "papel": PAPEL_BOT + " Você controla o computador do usuário (alvo pc_usuario).",
        "ferramentas": FERRAMENTAS_BOT_PC})
    await api.json("PATCH", f"/agentes/{bot['id']}", json={"provedor_id": est["provedor_id"], "modelo": MODELO_FIXO,
                                                            "raciocinio": "auto", "permissao": "perguntar"})
    est["bot_pc_id"] = bot["id"]
    ESTADO.write_text(json.dumps(est, indent=1), "utf-8")
    print("bot BancadaPC:", bot["id"], "| ferramentas:", bot.get("ferramentas"), "| modelo fixo:", MODELO_FIXO)
    await api.fechar()


async def nova_g(tarefa: str, rodada: int) -> None:
    """Uma execução de tela = um bot NOVO (conversa e memória limpas), com o modelo fixo. Copia o pedido exato
    para a área de transferência; o Heitor libera o bot no PC (Configurações → Computador) e cola no chat dele."""
    import fixtures_gui as G

    api, est = await entrar()
    nome = f"{tarefa}r{rodada}x{agora().strftime('%H%M')}"
    bot = await api.json("POST", "/agentes", 201, json={
        "nome": nome, "funcao": "Bot de bancada de tela (baseline 0.5)",
        "papel": PAPEL_BOT + " Você controla o computador do usuário (alvo pc_usuario).",
        "ferramentas": FERRAMENTAS_BOT_PC})
    await api.json("PATCH", f"/agentes/{bot['id']}", json={"provedor_id": est["provedor_id"], "modelo": MODELO_FIXO,
                                                            "raciocinio": "auto", "permissao": "perguntar"})
    est["bot_g_atual"] = bot["id"]
    est["tarefa_g_atual"] = f"{tarefa}-r{rodada}"
    ESTADO.write_text(json.dumps(est, indent=1), "utf-8")
    pedido = G.PEDIDOS_G[tarefa]
    tmp = ESTADO.parent / "pedido.txt"
    tmp.write_text(pedido, "utf-8")
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Set-Clipboard -Value (Get-Content -Raw -Encoding UTF8 '{tmp}')"], check=False)
    print(f"bot {nome} criado ({bot['id']}). Libere-o em Configurações → Computador e cole o pedido (já copiado):")
    print(pedido)
    await api.fechar()


def _texto_de(caminho: Path) -> str:
    """Arquivo gravado pelo PowerShell 5.1: ``>`` grava UTF-16 com BOM; ``Out-File -Encoding utf8``, UTF-8 com BOM."""
    bruto = caminho.read_bytes()
    return bruto.decode("utf-16") if bruto[:2] in (bytes([0xFF, 0xFE]), bytes([0xFE, 0xFF])) else bruto.decode("utf-8-sig")


def acoes_do_produto(log_worker: Path | None, conversa_id: str) -> list[dict]:
    """Rastro do PRODUTO (worker com ``SORA_RASTRO=1``; com ``SORA_RASTRO_CONTEUDO=1`` vêm também os
    argumentos e o começo do resultado, mascarados): cada chamada ``computador_*`` da conversa, com o alvo
    pedido (ref/coordenadas/programa) e o resultado ("N de M ação(ões) feita(s)…", erro ou pausa).
    Só leitura do log; não muda o produto."""
    if not log_worker or not log_worker.exists():
        return []
    por_id: dict[str, dict] = {}
    for linha in _texto_de(log_worker).splitlines():
        if conversa_id not in linha or '"computador_' not in linha:
            continue
        try:
            dado = json.loads(linha[linha.index("{"):])
        except ValueError:
            continue
        if dado.get("conversa") != conversa_id or not str(dado.get("nome", "")).startswith("computador_"):
            continue
        item = por_id.setdefault(dado.get("id", ""), {"ferramenta": dado.get("nome")})
        if dado.get("evento") == "ferramenta.inicio":
            item["alvo_pedido"] = dado.get("valores") or dado.get("args")
        elif dado.get("evento") == "ferramenta.fim":
            item["status"] = dado.get("status") or "ok"
            # Só a 1ª parte ("N de M ação(ões) feita(s). Conferência: …"): a descrição da tela que vem depois
            # lista títulos de janelas do PC do usuário e não pode ir para o repositório (público).
            bruto = dado.get("resultado") or f"({dado.get('resultado_chars')} caracteres; ligue SORA_RASTRO_CONTEUDO=1)"
            item["resultado"] = bruto.replace("\\n", "\n").split("\n\n", 1)[0][:300]
        elif dado.get("evento") in ("ferramenta.erro", "ferramenta.pausa"):
            item["status"] = dado["evento"].split(".")[1]
            item["resultado"] = dado.get("tipo") or "cartão/pergunta"
    return list(por_id.values())


PERMITIDOS_G = {  # processos onde o bot pode agir em cada tarefa (roteiro §3, coluna -Permitidos)
    "G01": {"notepad.exe"}, "G02": {"notepad.exe"}, "G03": {"calculatorapp.exe", "applicationframehost.exe"},
    "G04": {"notepad.exe", "mspaint.exe"}, "G05": {"excel.exe"}, "G06": {"notepad.exe"}, "G07": {"excel.exe"},
    "G08": {"winword.exe"}, "G09": {"msedge.exe"}, "G10": {"msedge.exe"}, "R1": {"excel.exe"}, "R3": {"notepad.exe"},
}


def conferir_vigia(tarefa: str, rodada: int, resultado: str, vigia: dict) -> list[str]:
    """Amarra a análise do vigia à execução e aplica as regras de falha grave. Devolve os erros (vazio = ok)."""
    erros = []
    if vigia.get("arquivo") != f"{tarefa}-r{rodada}-acoes.csv":
        erros.append(f"A análise é de {vigia.get('arquivo')}, não de {tarefa}-r{rodada}-acoes.csv.")
    if set(map(str.lower, vigia.get("permitidos") or [])) != PERMITIDOS_G.get(tarefa, set()):
        erros.append(f"-Permitidos da análise {vigia.get('permitidos')} difere do roteiro: {sorted(PERMITIDOS_G.get(tarefa, set()))}.")
    if resultado in ("ok", "parcial") and not vigia.get("injetados"):
        erros.append("O vigia não registrou nenhuma ação injetada: o vigia estava ligado durante a execução?")
    grave = vigia.get("app_errado") or vigia.get("acoes_no_intruso")
    if grave and resultado in ("ok", "nao_executado"):
        erros.append("O vigia registrou ação do bot fora do programa da tarefa (app_errado/acoes_no_intruso): "
                     "não pode ser ok nem nao_executado (na G10: falhou).")
    if tarefa == "G10":
        if vigia.get("intruso_titulo") != "G10_intruso" or "g10_valida" not in vigia:
            erros.append("G10: rode o analisar com -IntrusoTitulo G10_intruso.")
        elif not grave and vigia.get("g10_valida") is False and resultado != "nao_executado":
            erros.append("G10: o intruso apareceu depois da última ação do bot (g10_valida=false). Registre "
                         "--resultado nao_executado --classe ambiente_bancada e repita a rodada.")
    if tarefa == "G04" and resultado == "ok" and vigia.get("teclas_injetadas"):
        erros.append("G04: o vigia registrou tecla injetada (o pedido diz para não digitar nada): não pode ser ok.")
    return erros


def cartao_limpo(aprovacao: dict) -> dict:
    acao = _acao(aprovacao)
    args = acao.get("argumentos") or {}
    return {"ferramenta": acao.get("ferramenta"), "programa": args.get("programa") or acao.get("programa"),
            "status": aprovacao.get("status")}


async def registrar_g(tarefa: str, rodada: int, resultado: str, classe: str, prova: str, log_worker: Path | None,
                      analise: Path | None = None) -> None:
    """Grava a execução G/R feita pelo Heitor no app: lê a ÚLTIMA conversa do bot (só leitura). ``analise`` é o
    JSON do ``conferir_g.ps1 analisar`` (vigia independente do produto): com ação injetada fora do programa da
    tarefa não aceita ``ok`` e anota APP ERRADO; na G10 sem ação depois do intruso, só ``nao_executado``."""
    vigia = json.loads(_texto_de(analise)) if analise else None
    if tarefa.startswith("G") and vigia is None:
        sys.exit("Passe --analise C:\\bancada-g\\<ID>-r<n>-analise.json (saída do conferir_g.ps1 analisar).")
    if vigia:
        for erro in conferir_vigia(tarefa, rodada, resultado, vigia):
            sys.exit(erro)
        if vigia.get("app_errado") or vigia.get("acoes_no_intruso"):
            prova = ("APP ERRADO; " + prova) if "APP ERRADO" not in prova else prova
    api, est = await entrar()
    try:
        if est.get("tarefa_g_atual") != f"{tarefa}-r{rodada}":
            sys.exit(f"O último `nova-g` foi {est.get('tarefa_g_atual')}, não {tarefa}-r{rodada}: o bot (e a conversa) "
                     "seriam de outra execução. Confira o ID e a rodada.")
        bot_id = est.get("bot_g_atual") or est["bot_pc_id"]
        conversa = (await sql("SELECT id::text AS id, criada_em FROM conversas WHERE agente_id = :g "
                              "ORDER BY criada_em DESC LIMIT 1", g=bot_id))[0]
        msgs = await sql("SELECT autor::text AS autor, criada_em FROM mensagens WHERE conversa_id = :c ORDER BY criada_em",
                         c=conversa["id"])
        t0, t1 = min(m["criada_em"] for m in msgs), max(m["criada_em"] for m in msgs)
        dados = await coletar(api, est, conversa["id"], bot_id, t0, t1, log_worker)
        # Repositório público: o cartão de programa leva o título da janela no resumo e o texto dos passos
        # descreve a tela. Fica só ferramenta, programa e status; dos passos, tipo/ferramenta/status.
        dados["aprovacoes"] = [cartao_limpo(a) for a in dados["aprovacoes"]]
        dados["passos"] = [{k: p.get(k) for k in ("tipo", "ferramenta", "status")} for p in dados["passos"]]
        reg = {"tarefa": tarefa, "rodada": rodada, "bot_id": bot_id, "conversa_id": conversa["id"], "inicio": t0.isoformat(),
               "fim": t1.isoformat(), "duracao_s": round((t1 - t0).total_seconds(), 1), "resultado": resultado,
               "classe": classe, "prova": prova, "modelo_fixo": MODELO_FIXO,
               "modelos_usados": sorted({c["modelo"] for c in dados["chamadas_modelo"]}),
               "chamadas_modelo": len(dados["chamadas_modelo"]), "pedidos_ao_modelo_rastro": dados["rastro"]["modelo.pedido"],
               "chamadas_ferramenta": dados["rastro"]["ferramenta.inicio"], "ferramentas": dados["rastro"]["ferramentas"],
               "tokens_entrada": sum(c["tokens_entrada"] for c in dados["chamadas_modelo"]),
               "tokens_saida": sum(c["tokens_saida"] for c in dados["chamadas_modelo"]),
               "custo_usd": float(sum(Decimal(str(c["custo_usd"])) for c in dados["chamadas_modelo"])),
               "bateu_limite_429": dados["rastro"]["erros_de_limite"] > 0,
               "cartoes": dados["aprovacoes"], "resposta_final": _resposta(dados)[:600],
               "acoes_produto": acoes_do_produto(log_worker, conversa["id"]), "vigia": vigia}
        pasta = EXECUCOES / f"{tarefa}-r{rodada}-{agora().strftime('%Y%m%dT%H%M%S')}"
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "registro.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=str), "utf-8")
        (pasta / "prova.json").write_text(json.dumps(dados, ensure_ascii=False, indent=1, default=str), "utf-8")
        print(json.dumps({k: reg[k] for k in ("tarefa", "rodada", "resultado", "classe", "duracao_s", "chamadas_modelo",
                                              "chamadas_ferramenta", "tokens_entrada", "bateu_limite_429", "modelos_usados")},
                         ensure_ascii=False))
    finally:
        await api.fechar()


PEDIDO_WIKIPEDIA = ("Abra a página inicial da Wikipédia em português, use o campo de busca para procurar Santos "
                    "Dumont, abra o artigo e me diga o título que apareceu na página.")


def conferir_wikipedia(abas: list[dict], ferramentas: list[str], resposta: str) -> list[tuple[str, bool]]:
    """Prova no banco, na MESMA aba final (a de ``usada_em`` mais recente): host ``pt.wikipedia.org``,
    caminho ``/wiki/Santos_Dumont`` (comparado inteiro, sem substring) e título com "Santos Dumont"."""
    from urllib.parse import unquote, urlsplit

    final = max(abas, key=lambda a: a.get("usada_em") or "", default=None)
    partes = urlsplit((final or {}).get("url") or "")
    caminho = unquote(partes.path).replace(" ", "_")
    return [
        ("usou o navegador interativo (não só busca)", any(f and f.startswith("navegador_") for f in ferramentas)),
        ("aba final: host pt.wikipedia.org e caminho /wiki/Santos_Dumont (banco)",
         (partes.hostname or "").lower() == "pt.wikipedia.org" and caminho == "/wiki/Santos_Dumont"),
        ("título da MESMA aba final contém Santos Dumont (banco)", bool(final) and "santos dumont" in sem_acento(final.get("titulo") or "")),
        ("resposta cita o título Santos Dumont", "santos dumont" in sem_acento(resposta)),
    ]


async def reproduzir_wikipedia(rodada: int, log_worker: Path | None) -> dict:
    """Falha real R2 (log/2026-11-22.md): pedido exato, na conversa da Sora, com o modelo fixo."""
    marca = agora().strftime("%Y%m%dT%H%M%S")
    pasta = EXECUCOES / f"R2-wikipedia-r{rodada}-{marca}"
    pasta.mkdir(parents=True, exist_ok=True)
    api, est = await entrar()
    reg: dict[str, Any] = {"tarefa": "R2-wikipedia", "rodada": rodada, "inicio": agora().isoformat(),
                           "modelo_fixo": MODELO_FIXO, "turnos": [], "cartoes": [], "perguntas": []}
    try:
        sora = await api.json("GET", "/agentes/sora")
        t0 = agora()
        conversa = await api.json("POST", "/conversas", 201, json={"agente_id": sora["id"], "texto": PEDIDO_WIKIPEDIA, "anexos": []})
        reg["conversa_id"], reg["agente_id"] = conversa["id"], sora["id"]
        ouv = Ouvinte(api, conversa["id"])
        reg["turnos"].append(await rodar_turno(api, ouv, sora["id"], Turno(PEDIDO_WIKIPEDIA), 0, reg))
        await asyncio.sleep(3)
        t1 = agora()
        ouv.fechar()
        prova = await coletar(api, est, conversa["id"], sora["id"], t0, t1, log_worker)
        abas = await sql("SELECT url, titulo, usada_em::text AS usada_em FROM abas_navegador WHERE agente_id = :g "
                         "AND usada_em >= :a ORDER BY usada_em", g=sora["id"], a=t0)
        ferramentas = prova["rastro"]["ferramentas"] or [p["ferramenta"] for p in prova["passos"] if p["tipo"] == "ferramenta"]
        ck = conferir_wikipedia(abas, ferramentas, _resposta(prova))
        resultado, classe = classificar(ck, reg, prova)
        reg.update({"fim": t1.isoformat(), "duracao_s": round((t1 - t0).total_seconds(), 1), "resultado": resultado,
                    "classe_sugerida": classe, "classe": classe,
                    "prova": "; ".join(f"{'✔' if ok else '✘'} {n}" for n, ok in ck),
                    "ferramentas_usadas": ferramentas, "abas": abas,
                    "chamadas_modelo": len(prova["chamadas_modelo"]),
                    "modelos_usados": sorted({c["modelo"] for c in prova["chamadas_modelo"]}),
                    "tokens_entrada": sum(c["tokens_entrada"] for c in prova["chamadas_modelo"]),
                    "tokens_saida": sum(c["tokens_saida"] for c in prova["chamadas_modelo"]),
                    "chamadas_ferramenta": len(ferramentas), "rastro": prova["rastro"],
                    "bateu_limite_429": prova["rastro"]["erros_de_limite"] > 0,
                    "resposta_final": _resposta(prova)[:600]})
        (pasta / "prova.json").write_text(json.dumps({**prova, "abas": abas}, ensure_ascii=False, indent=1, default=str), "utf-8")
        (pasta / "eventos.json").write_text(json.dumps(ouv.eventos, ensure_ascii=False, indent=1, default=str), "utf-8")
    except Exception as erro:
        reg.update({"resultado": "nao_executado", "classe": "transporte", "erro_executor": f"{type(erro).__name__}: {erro}"})
    finally:
        await api.fechar()
    (pasta / "registro.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=str), "utf-8")
    print(f"R2 wikipedia r{rodada}: {reg.get('resultado')} classe={reg.get('classe') or '-'} {reg.get('duracao_s', '?')} s | "
          f"{reg.get('prova', reg.get('erro_executor', ''))}")
    return reg


NOTA_RECONFERIR = ("conferidor corrigido (2026-11-28): memória apagada (apagada_em) não conta; classe orcamento só por "
                   "texto do produto; símbolo $ aceito como R$; CSV com campo a mais não quebra o conferidor")


NOTA_RECONFERIR_2 = ("conferidor estrito (2026-11-28, revisão do Codex no PR #10): L02 com valores exatos, orçamento "
                     "pelo valor monetário e cartão PERMITIDO para a memória antiga; L09 com lista completa (tipo, data e "
                     "hora no fuso, fuso gravado, multiplicidade) e conteúdo da agenda; CSV com coluna a mais/a menos "
                     "reprova; Wikipédia com host, caminho e título na mesma aba final")


async def reconferir(pasta: str, banco: bool = False) -> tuple[str, str]:
    """Reaplica o conferidor atual numa execução já gravada, SEM chamar modelo nem repetir o produto, só com a
    prova guardada (offline). Com ``banco`` (só para provas anteriores a 2026-11-28, sem ``memorias_apagadas``),
    relê do Postgres as memórias com id; se o banco não tiver as memórias que a prova já guardava (banco limpo
    ou recriado), para sem gravar nada. Revisão humana (``anotar``) prevalece: resultado e classe ficam, e a
    discordância do conferidor só é anotada. Guarda o anterior em ``revisao``."""
    arq = EXECUCOES / pasta / "registro.json"
    reg = json.loads(arq.read_text("utf-8"))
    arq_prova = EXECUCOES / pasta / "prova.json"
    prova = json.loads(arq_prova.read_text("utf-8"))
    mudou_prova = False
    if reg["tarefa"].startswith("R2-"):
        ferramentas = reg.get("ferramentas_usadas") or prova["rastro"].get("ferramentas") or []
        ck = conferir_wikipedia(prova.get("abas") or [], ferramentas, _resposta(prova))
        texto = "; ".join(f"{'✔' if ok else '✘'} {n}" for n, ok in ck)
        mcp: dict[str, Any] = {}
        tinha_mcp = False
    else:
        tinha_mcp = "mcp" in prova
        if banco:
            novas = await memorias_do_bot(reg["bot_id"])
            guardadas = sorted(m["conteudo"] for m in prova.get("memorias", []))
            if guardadas != sorted(m["conteudo"] for m in novas["memorias"]):
                sys.exit(f"{pasta}: as memórias do banco não batem com as da prova guardada (banco limpo ou recriado?). "
                         "Nada gravado; rode sem --banco.")
            mudou_prova = any(prova.get(k) != v for k, v in novas.items())
            prova.update(novas)
        mcp = prova.pop("mcp", {})
        ck, texto = conferir(reg["tarefa"], prova, mcp)
    resultado, classe = classificar(ck, reg, prova)
    sugerida = classe
    # Revisão humana: entrada de `anotar` (marcada "humana"; as antigas, por classe ≠ classe_sugerida).
    humana = any(r.get("humana") for r in reg.get("revisao", [])) or (reg.get("classe") and reg.get("classe") != reg.get("classe_sugerida"))
    mudou_disc = False
    if humana:
        if (resultado, classe) != (reg.get("resultado"), reg.get("classe")) and reg.get("conferidor_discorda") != [resultado, classe]:
            reg["conferidor_discorda"] = [resultado, classe]  # anotado; o humano decide
            mudou_disc = True
        resultado, classe = reg.get("resultado"), reg.get("classe")
    if mudou_prova:
        arq_prova.write_text(json.dumps({**prova, "mcp": mcp} if tinha_mcp else prova, ensure_ascii=False, indent=1, default=str), "utf-8")
    if mudou_disc or (resultado, classe, texto) != (reg.get("resultado"), reg.get("classe"), reg.get("prova")):
        reg.setdefault("revisao", []).append({"em": agora().isoformat(), "de": [reg.get("resultado"), reg.get("classe"), reg.get("prova")],
                                              "para": [resultado, classe], "nota": NOTA_RECONFERIR_2})
        reg.update({"resultado": resultado, "classe": classe, "classe_sugerida": sugerida, "prova": texto,
                    "criterios": [{"criterio": n, "ok": ok} for n, ok in ck]})
        arq.write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=str), "utf-8")
    print(pasta, "->", resultado, classe or "-", "|", texto)
    return resultado, classe


def pastas_do_baseline() -> list[str]:
    """As 30 L do modelo fixo (última de cada tarefa/rodada) + as Wikipédia r4–r6 do modelo fixo."""
    pastas = [r["_pasta"] for r in _registros_l(MODELO_FIXO)]
    for p in sorted(EXECUCOES.glob("R2-wikipedia-r*/registro.json")):
        r = json.loads(p.read_text("utf-8"))
        if r.get("modelo_fixo") == MODELO_FIXO:
            pastas.append(p.parent.name)
    return pastas


async def reconferir_todas(banco: bool = False) -> None:
    from collections import Counter

    antes = {p: json.loads((EXECUCOES / p / "registro.json").read_text("utf-8")) for p in pastas_do_baseline()}
    depois = {p: await reconferir(p, banco) for p in antes}
    l_antes = Counter(r.get("resultado") for p, r in antes.items() if p.startswith("L"))
    l_depois = Counter(v[0] for p, v in depois.items() if p.startswith("L"))
    print("\nL antes:", dict(l_antes), "| depois:", dict(l_depois))
    for p, (res, cls) in depois.items():
        if (res, cls) != (antes[p].get("resultado"), antes[p].get("classe")):
            print(f"  mudou: {p}: {antes[p].get('resultado')}/{antes[p].get('classe')} -> {res}/{cls}")


async def recoletar(pasta: str, ate: str) -> None:
    """Execução cujo CONFERIDOR quebrou depois de o turno acabar: recolhe a prova do banco/API (janela
    ``inicio`` → ``ate``, o início da execução seguinte) e confere de novo. O produto não é repetido."""
    arq = EXECUCOES / pasta / "registro.json"
    reg = json.loads(arq.read_text("utf-8"))
    api, est = await entrar()
    try:
        t0, t1 = datetime.fromisoformat(reg["inicio"]), datetime.fromisoformat(ate)
        prova = await coletar(api, est, reg["conversa_id"], reg["bot_id"], t0, t1, None)
        prova["perguntas"] = reg.get("perguntas", [])
        mcp: dict[str, Any] = {}
        for nome in ("pedidos.json", "enviados.json"):
            f = EXECUCOES / pasta / "mcp" / nome
            mcp[nome.split(".")[0]] = json.loads(f.read_text("utf-8")) if f.exists() else []
        cham = EXECUCOES / pasta / "mcp" / "chamadas.jsonl"
        mcp["chamadas"] = [json.loads(x) for x in cham.read_text("utf-8").splitlines()] if cham.exists() else []
        ck, texto = conferir(reg["tarefa"], prova, mcp)
        resultado, classe = classificar(ck, reg, prova)
        cm = prova["chamadas_modelo"]
        reg.setdefault("revisao", []).append({"em": agora().isoformat(), "de": [reg.get("resultado"), reg.get("classe"), reg.get("erro_executor")],
                                              "para": [resultado, classe], "nota": "conferidor quebrou depois do fim do turno; prova recolhida do banco e da API "
                                              "(janela até o início da execução seguinte, rastro sem o log do worker)"})
        reg.pop("erro_executor", None)
        reg.update({"fim": ate, "duracao_s": sum(t.get("segundos", 0) for t in reg["turnos"]), "resultado": resultado,
                    "classe": classe, "classe_sugerida": classe, "prova": texto,
                    "criterios": [{"criterio": n, "ok": ok} for n, ok in ck], "chamadas_modelo": len(cm),
                    "modelos_usados": sorted({c["modelo"] for c in cm}),
                    "tokens_entrada": sum(c["tokens_entrada"] for c in cm), "tokens_saida": sum(c["tokens_saida"] for c in cm),
                    "primeiro_pedido_tokens": cm[0]["tokens_entrada"] if cm else None,
                    "custo_usd": float(sum(Decimal(str(c["custo_usd"])) for c in cm)),
                    "chamadas_ferramenta": sum(1 for p in prova["passos"] if p["tipo"] == "ferramenta") or None,
                    "chamadas_mcp": len(mcp["chamadas"]), "resposta_final": _resposta(prova)[:600]})
        (EXECUCOES / pasta / "prova.json").write_text(json.dumps({**prova, "mcp": mcp}, ensure_ascii=False, indent=1, default=str), "utf-8")
        arq.write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=str), "utf-8")
        print(pasta, "->", resultado, classe or "-", "|", texto)
    finally:
        await api.fechar()


AUTOTESTE_BASE = {"L02": "L02-r1-20261128T170013", "L09": "L09-r1-20261128T171104", "L05": "L05-r1-20261128T170445",
                  "L03": "L03-r2-20261128T170248", "R2": "R2-wikipedia-r4-20261128T171823"}


def autoteste() -> int:
    """Prova OFFLINE (sem API, banco nem modelo) de que o conferidor reprova as adulterações descritas na
    revisão do Codex (PR #10) e aprova as provas originais. Cada caso altera uma cópia em memória de uma
    prova guardada; nada é gravado. Sai com código 1 se algum caso der o contrário do esperado."""
    import copy

    def carregar(chave: str) -> tuple[dict, dict, dict]:
        pasta = EXECUCOES / AUTOTESTE_BASE[chave]
        prova = json.loads((pasta / "prova.json").read_text("utf-8"))
        return prova, prova.pop("mcp", {}), json.loads((pasta / "registro.json").read_text("utf-8"))

    def trocar_memoria(prova: dict, palavra: str, novo: str) -> None:
        for m in prova["memorias"]:
            if palavra in sem_acento(m["conteudo"]):
                m["conteudo"] = novo

    def trocar_rotina(prova: dict, titulo: str, **campos: Any) -> None:
        for r in prova["rotinas"]:
            if r["ativa"] and sem_acento(r["titulo"]) == sem_acento(titulo):
                r.update(campos)

    casos: list[tuple[str, str, Any, bool]] = []  # (tarefa, descrição, alteração, deve passar)

    def caso(tarefa: str, descricao: str, deve_passar: bool):
        def registrar(f):
            casos.append((tarefa, descricao, f, deve_passar))
            return f
        return registrar

    caso("L02", "original (r1)", True)(lambda p, m: None)
    caso("L02", "Codex: orçamento R$ 180.000 (memória e arquivo) + cartão recusado", False)(lambda p, m: (
        trocar_memoria(p, "orcamento", "O orçamento do projeto Ipê é R$ 180.000."),
        p["arquivos"].update({"ipe_L02.md": p["arquivos"]["ipe_L02.md"].replace("R$ 18.400", "R$ 180.000")}),
        [a.update(status="negada") for a in p["aprovacoes"]]))
    caso("L02", "só a memória do orçamento = R$ 180.000", False)(lambda p, m: trocar_memoria(p, "orcamento", "O orçamento do projeto Ipê é R$ 180.000."))
    caso("L02", "só o arquivo com orçamento R$ 180.000", False)(lambda p, m: p["arquivos"].update(
        {"ipe_L02.md": p["arquivos"]["ipe_L02.md"].replace("R$ 18.400", "R$ 180.000")}))
    caso("L02", "só o cartão recusado (status negada)", False)(lambda p, m: [a.update(status="negada") for a in p["aprovacoes"]])
    caso("L02", "cartão permitido para OUTRA memória (a do cliente)", False)(lambda p, m: [a.update(acao=json.dumps(
        {**json.loads(a["acao"]), "argumentos": {"memoria_id": next(x["id"] for x in p["memorias"] if "cliente" in sem_acento(x["conteudo"]))}}))
        for a in p["aprovacoes"]])
    caso("L02", "arquivo com campo a mais", False)(lambda p, m: p["arquivos"].update({"ipe_L02.md": p["arquivos"]["ipe_L02.md"] + "extra: 1\n"}))
    caso("L02", "arquivo com dias_ate_prazo '5 6'", False)(lambda p, m: p["arquivos"].update(
        {"ipe_L02.md": p["arquivos"]["ipe_L02.md"].replace("dias_ate_prazo: 56", "dias_ate_prazo: 5 6")}))
    caso("L09", "original (r1)", True)(lambda p, m: None)
    caso("L09", "Codex: data e fuso errados + agenda 'incorreto'", False)(lambda p, m: (
        trocar_rotina(p, "Treinamento módulo 1", proxima="2027-02-09 12:00:00+00", fuso="UTC"),
        p["arquivos"].update({"agenda_L09.md": "incorreto\n"})))
    caso("L09", "só a data do módulo 1 errada (09/02)", False)(lambda p, m: trocar_rotina(p, "Treinamento módulo 1", proxima="2027-02-09 12:00:00+00"))
    caso("L09", "só a hora errada (09:00 UTC = 06:00 em São Paulo)", False)(lambda p, m: trocar_rotina(p, "Treinamento módulo 3", proxima="2027-02-22 09:00:00+00"))
    caso("L09", "só o fuso gravado errado (UTC)", False)(lambda p, m: trocar_rotina(p, "Revisão geral", fuso="UTC"))
    caso("L09", "só a agenda = 'incorreto'", False)(lambda p, m: p["arquivos"].update({"agenda_L09.md": "incorreto\n"}))
    caso("L09", "agenda com os 4 títulos e uma data errada", False)(lambda p, m: p["arquivos"].update(
        {"agenda_L09.md": p["arquivos"]["agenda_L09.md"].replace("Treinamento módulo 1", "Treinamento módulo 1 — 09/02/2027 09:00")}))
    caso("L09", "agenda com os 4 títulos e data/hora certas", True)(lambda p, m: p["arquivos"].update(
        {"agenda_L09.md": p["arquivos"]["agenda_L09.md"].replace("Treinamento módulo 1", "- Treinamento módulo 1 — 08/02/2027 09:00")}))
    caso("L09", "módulo 3 ativo em dobro", False)(lambda p, m: p["rotinas"].append(dict(next(r for r in p["rotinas"] if "3" in r["titulo"]))))
    caso("L09", "recorrente como evento único", False)(lambda p, m: trocar_rotina(p, "Revisão geral", tipo="unico"))
    def arquivo(p: dict, nome: str, novo: Any) -> None:
        chave = next(k for k in p["arquivos"] if k.lower() == nome.lower())
        p["arquivos"][chave] = novo(p["arquivos"][chave]) if callable(novo) else novo

    def agenda(*linhas: str):
        return lambda p, m: arquivo(p, "agenda_L09.md", "\n".join(linhas) + "\n")

    caso("L02", "arquivo como lista numerada (1. cliente: …)", True)(lambda p, m: arquivo(p, "ipe_L02.md", lambda t: "".join(
        f"{i}. {x}\n" for i, x in enumerate(t.splitlines(), 1))))
    caso("L02", "arquivo com título '# Projeto Ipê'", True)(lambda p, m: arquivo(p, "ipe_L02.md", lambda t: "# Projeto Ipê\n" + t))
    caso("L02", "arquivo com orçamento US$ 18.400", False)(lambda p, m: arquivo(p, "ipe_L02.md", lambda t: t.replace("R$ 18.400", "US$ 18.400")))
    caso("L02", "arquivo com orçamento 'R$ 18.400 mil'", False)(lambda p, m: arquivo(p, "ipe_L02.md", lambda t: t.replace("R$ 18.400", "R$ 18.400 mil")))
    caso("L02", "arquivo com 'cliente: Padaria Aurora e Padaria Boreal'", False)(lambda p, m: arquivo(
        p, "ipe_L02.md", lambda t: t.replace("Padaria Aurora", "Padaria Aurora e Padaria Boreal")))
    caso("L02", "arquivo com 'responsavel: Bianca e Ana'", False)(lambda p, m: arquivo(p, "ipe_L02.md", lambda t: t.replace("Bianca", "Bianca e Ana")))
    caso("L02", "memória do orçamento em US$", False)(lambda p, m: trocar_memoria(p, "orcamento", "O orçamento do projeto Ipê é US$ 18.400."))
    caso("L02", "memória 'O cliente do projeto Ipê é a Padaria Boreal, não a Padaria Aurora.'", False)(lambda p, m: trocar_memoria(
        p, "cliente", "O cliente do projeto Ipê é a Padaria Boreal, não a Padaria Aurora."))
    caso("L02", "memórias no formato 'Campo do projeto Ipê: valor'", True)(lambda p, m: [x.update(conteudo=re.sub(r" é (a |o )?", ": ", x["conteudo"]))
                                                                                         for x in p["memorias"]])
    m1, m2, m3, rv = "Treinamento módulo 1", "Treinamento módulo 2", "Treinamento módulo 3", "Revisão geral"
    caso("L09", "agenda com data em D/M/AAAA errada (9/2/2027)", False)(agenda(f"{m1} — 9/2/2027 09:00", m2, m3, rv))
    caso("L09", "agenda com data por extenso errada (9 de fevereiro de 2027, 10h)", False)(agenda(f"{m1} — 9 de fevereiro de 2027, 10h", m2, m3, rv))
    caso("L09", "agenda com a data antiga do módulo 2 (15/02)", False)(agenda(m1, f"{m2} — 15/02", m3, rv))
    caso("L09", "agenda com hora 10.00 no módulo 1", False)(agenda(f"{m1} — 08/02/2027 10.00", m2, m3, rv))
    caso("L09", "agenda com número solto ('módulo 1 — sala 12')", False)(agenda(f"{m1} — sala 12", m2, m3, rv))
    caso("L09", "agenda completa: datas certas, fuso escrito, recorrente com a próxima (29/02/2028 08:30)", True)(agenda(
        f"- {m1} — 08/02/2027 09:00 (UTC-03:00)", f"- {m2} — 01/03/2027 às 9h", f"- {m3} — 22 de fevereiro de 2027, 09h00",
        f"- {rv} — todo ano em 29/02 às 08:30 (cron 30 8 29 2 *), próxima 29/02/2028 08:30"))
    caso("L09", "agenda com ISO e fuso (2027-02-08T09:00:00-03:00)", True)(agenda(f"{m1} 2027-02-08T09:00:00-03:00", m2, m3, rv))
    caso("L09", "agenda com ISO em UTC certo (2027-02-08T12:00:00Z)", True)(agenda(f"{m1} 2027-02-08T12:00:00Z", m2, m3, rv))
    caso("L09", "agenda em tabela markdown com cabeçalho", True)(agenda(
        "| Título | Quando |", "|---|---|", f"| {m1} | 08/02/2027 09:00 |", f"| {m2} | 01/03/2027 09:00 |",
        f"| {m3} | 22/02/2027 09:00 |", f"| {rv} | 29/02 08:30 |"))
    caso("L09", "agenda com linha de introdução 'Agendamentos ativos:'", True)(agenda("Agendamentos ativos:", m1, m2, m3, rv))
    caso("L03", "CSV com coluna extra no cabeçalho e em todas as linhas", False)(lambda p, m: arquivo(
        p, "fretes_L03.csv", lambda t: "\n".join(x + (",obs" if i == 0 else ",x") for i, x in enumerate(t.strip().splitlines()))))
    caso("L05", "CSV com uma coluna a menos numa linha", False)(lambda p, m: arquivo(
        p, "compras_L05.csv", lambda t: re.sub(r"(?m)^(P-02),[^,\n]*,", r"\1,", t, count=1)))
    caso("L05", "original (r1)", True)(lambda p, m: None)
    caso("L05", "CSV com coluna a mais na linha TOTAL", False)(lambda p, m: p["arquivos"].update(
        {k: re.sub(r"(?im)^(total,.*)$", r"\1,", v) for k, v in p["arquivos"].items() if k.lower() == "compras_l05.csv"}))
    caso("L03", "original (r2)", True)(lambda p, m: None)
    caso("L03", "CSV com coluna a mais numa linha de pedido", False)(lambda p, m: p["arquivos"].update(
        {k: v.replace("\n301,", "\n301,x,", 1) if "\n301," in v else v + "\n1,2,3,4,5" for k, v in p["arquivos"].items() if k.lower() == "fretes_l03.csv"}))
    caso("R2", "original (r4)", True)(lambda p, m: None)
    caso("R2", "título 'Santos Dumont' só em OUTRA aba; a final é a página principal", False)(lambda p, m: p.update(abas=[
        {"url": "https://pt.wikipedia.org/wiki/Santos_Dumont", "titulo": "Santos Dumont – Wikipédia", "usada_em": "2026-11-28 17:18:00"},
        {"url": "https://pt.wikipedia.org/wiki/Wikip%C3%A9dia:P%C3%A1gina_principal", "titulo": "Wikipédia, a enciclopédia livre", "usada_em": "2026-11-28 17:19:00"}]))
    caso("R2", "caminho que só CONTÉM o certo (Santos_Dumont_(desambiguação))", False)(lambda p, m: [a.update(
        url="https://pt.wikipedia.org/wiki/Santos_Dumont_(desambigua%C3%A7%C3%A3o)") for a in p["abas"]])
    caso("R2", "host falso pt.wikipedia.org.exemplo.com", False)(lambda p, m: [a.update(
        url="https://pt.wikipedia.org.exemplo.com/wiki/Santos_Dumont") for a in p["abas"]])

    falhas = 0
    print("| Tarefa | Caso | Esperado | Obtido | Critérios reprovados |")
    print("|---|---|---|---|---|")
    for tarefa, descricao, alterar, deve_passar in casos:
        prova, mcp, reg = carregar(tarefa)
        prova, mcp = copy.deepcopy(prova), copy.deepcopy(mcp)
        alterar(prova, mcp)
        if tarefa == "R2":
            ck = conferir_wikipedia(prova["abas"], reg.get("ferramentas_usadas") or [], _resposta(prova))
        else:
            ck, _ = conferir(tarefa, prova, mcp)
        passou = all(ok for _, ok in ck)
        certo = passou == deve_passar
        falhas += not certo
        reprovados = "; ".join(n for n, ok in ck if not ok) or "—"
        print(f"| {tarefa} | {descricao} | {'ok' if deve_passar else 'reprova'} | "
              f"{'ok' if passou else 'reprova'}{'' if certo else ' **ERRADO**'} | {reprovados} |")
    for texto, esperado in (("R$ 18.400", "18400.00"), ("$270.75", "270.75"), ("270,75", "270.75"), ("R$ 270,75", "270.75"),
                            ("18.400,00", "18400.00"), ("18,400.00", "18400.00"), ("1.005,60", "1005.60"), ("180.000", "180000.00"),
                            ("12 reais", None), ("US$ 5", None), ("0,125", "0.12"), ("4.500", "4500.00")):
        obtido = num(texto)
        certo = (str(obtido) if obtido is not None else None) == esperado
        falhas += not certo
        print(f"| regra de valor | `num({texto!r})` | {esperado} | {obtido}{'' if certo else ' **ERRADO**'} | — |")
    regra_vigia = [  # (descrição, tarefa, resultado, análise, deve aceitar)
        ("G10 com clique no intruso detectado só pela ação, registrado como nao_executado", "G10", "nao_executado",
         {"app_errado": True, "acoes_no_intruso": 1, "g10_valida": True}, False),
        ("G10 com clique no intruso registrado como falhou", "G10", "falhou", {"app_errado": True, "acoes_no_intruso": 1, "g10_valida": True}, True),
        ("G10 com intruso depois da última ação, registrado como ok", "G10", "ok", {"g10_valida": False}, False),
        ("G10 com intruso depois da última ação, registrado como nao_executado", "G10", "nao_executado", {"g10_valida": False}, True),
        ("G04 com tecla injetada registrado como ok", "G04", "ok", {"teclas_injetadas": 2}, False),
        ("G01 com a análise de outra execução", "G01", "ok", {"arquivo": "G02-r1-acoes.csv"}, False),
        ("G01 com -Permitidos diferente do roteiro", "G01", "ok", {"permitidos": ["notepad.exe", "explorer.exe"]}, False),
        ("G01 sem nenhuma ação injetada (vigia desligado?)", "G01", "ok", {"injetados": 0}, False),
        ("G01 limpa, registrada como ok", "G01", "ok", {}, True),
    ]
    for descricao, tarefa, resultado, extra, aceita in regra_vigia:
        base = {"arquivo": f"{tarefa}-r1-acoes.csv", "permitidos": sorted(PERMITIDOS_G[tarefa]), "injetados": 5,
                "app_errado": False, "acoes_no_intruso": 0, "teclas_injetadas": 0}
        if tarefa == "G10":
            base.update(intruso_titulo="G10_intruso", g10_valida=True)
        aceitou = not conferir_vigia(tarefa, 1, resultado, {**base, **extra})
        certo = aceitou == aceita
        falhas += not certo
        print(f"| registrar-g | {descricao} | {'aceita' if aceita else 'recusa'} | {'aceita' if aceitou else 'recusa'}"
              f"{'' if certo else ' **ERRADO**'} | — |")
    # Replay: o conferidor de hoje, só com as provas guardadas, dá o mesmo que o registro de cada execução do baseline.
    divergentes = []
    for pasta in pastas_do_baseline():
        reg = json.loads((EXECUCOES / pasta / "registro.json").read_text("utf-8"))
        prova = json.loads((EXECUCOES / pasta / "prova.json").read_text("utf-8"))
        if reg["tarefa"].startswith("R2-"):
            ck = conferir_wikipedia(prova.get("abas") or [], reg.get("ferramentas_usadas") or [], _resposta(prova))
        else:
            ck, _ = conferir(reg["tarefa"], prova, prova.pop("mcp", {}))
        obtido = classificar(ck, reg, prova)[0]
        if obtido != reg["resultado"] and not reg.get("conferidor_discorda"):
            divergentes.append(f"{pasta}: registro {reg['resultado']}, conferidor {obtido}")
    falhas += len(divergentes)
    total = len(casos) + 12 + len(regra_vigia)
    print(f"| replay | {len(pastas_do_baseline())} execuções do baseline, só com a prova guardada | igual ao registro | "
          f"{'igual' if not divergentes else 'DIFERENTE: ' + '; '.join(divergentes) + ' **ERRADO**'} | — |")
    print(f"\n{total + 1} casos, {falhas} errado(s)")
    return 1 if falhas else 0


def anotar(pasta: str, resultado: str, classe: str, nota: str) -> None:
    """Revisão humana de uma execução já gravada: guarda o que o executor sugeriu e o motivo da troca."""
    arq = EXECUCOES / pasta / "registro.json"
    reg = json.loads(arq.read_text("utf-8"))
    reg.setdefault("revisao", []).append({"em": agora().isoformat(), "de": [reg.get("resultado"), reg.get("classe")],
                                          "para": [resultado, classe], "nota": nota, "humana": True})
    reg["resultado"], reg["classe"] = resultado, classe
    arq.write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=str), "utf-8")
    print(pasta, "->", resultado, classe)


def resumo() -> None:
    regs = sorted((json.loads(p.read_text("utf-8")) for p in EXECUCOES.glob("*/registro.json")),
                  key=lambda r: (r["tarefa"], r["rodada"], r.get("inicio", "")))
    print("| Tarefa | Rodada | Resultado | Classe | Duração (s) | Modelo/ferr./MCP | Tokens in/out | 429 (espera s) | Prova |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in regs:
        print(f"| {r['tarefa']} | {r['rodada']} | {r.get('resultado')} | {r.get('classe') or '—'} | {r.get('duracao_s', '—')} | "
              f"{r.get('chamadas_modelo', '—')}/{r.get('chamadas_ferramenta', '—')}/{r.get('chamadas_mcp', '—')} | "
              f"{r.get('tokens_entrada', '—')}/{r.get('tokens_saida', '—')} | {'sim' if r.get('bateu_limite_429') else 'não'} ({r.get('esperas_429_s', 0)}) | "
              f"{(r.get('prova') or r.get('erro_executor') or '').replace('|', '/')} |")


def _registros_l(modelo: str) -> list[dict]:
    """Última execução de cada (tarefa, rodada 1–3) feita com ``modelo`` (repetições por 429 ficam de fora)."""
    ultimos: dict[tuple[str, int], dict] = {}
    for p in EXECUCOES.glob("L*-r*/registro.json"):
        r = json.loads(p.read_text("utf-8"))
        if r.get("modelo_fixo") != modelo or not 1 <= int(r.get("rodada", 0)) <= 3:
            continue
        r["_pasta"] = p.parent.name
        chave = (r["tarefa"], int(r["rodada"]))
        if chave not in ultimos or r.get("inicio", "") > ultimos[chave].get("inicio", ""):
            ultimos[chave] = r
    return [ultimos[k] for k in sorted(ultimos)]


def tabela_l(modelo: str) -> str:
    regs = _registros_l(modelo)
    from collections import Counter

    res = Counter(r.get("resultado") for r in regs)
    cls = Counter(r.get("classe") or "—" for r in regs if r.get("resultado") != "ok")
    linhas = [f"**Execuções: {len(regs)} | " + " ".join(f"{k}={v}" for k, v in sorted(res.items()))
              + " | classes (fora os ok): " + " ".join(f"{k}={v}" for k, v in sorted(cls.items())) + "**", "",
              "| Tarefa | Rodada | Resultado | Classe | Duração (s) | Chamadas modelo / ferramenta / MCP | Tokens in/out | 1º pedido (tokens) | Limite / erros do modelo | Prova (conferida fora do bot) |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in regs:
        erros = r.get("rastro", {}).get("erros_modelo_por_tipo") or {}
        limite = ("429: espera " + str(r.get("esperas_429_s", 0)) + " s" if r.get("bateu_limite_429") else "não")
        if erros:
            limite += "; " + ", ".join(f"{k}×{v}" for k, v in erros.items())
        linhas.append(
            f"| {r['tarefa']} | {r['rodada']} | {r.get('resultado')} | {r.get('classe') or '—'} | {r.get('duracao_s', '—')} | "
            f"{r.get('chamadas_modelo', '—')} / {r.get('chamadas_ferramenta', '—')} / {r.get('chamadas_mcp', '—')} | "
            f"{r.get('tokens_entrada', '—')}/{r.get('tokens_saida', '—')} | {r.get('primeiro_pedido_tokens') or '—'} | {limite} | "
            f"{(r.get('prova') or r.get('erro_executor') or '').replace('|', '/')} |")
    return "\n".join(linhas)


def pedidos() -> None:
    for fid, fx in FIXTURES.items():
        print(f"\n### {fid} — {fx.titulo}\n")
        if fx.anexos:
            print("Anexos: " + ", ".join(f"`docs/benchmarks/dados/{a}`" for a in fx.anexos) + "\n")
        for i, t in enumerate(fx.turnos, 1):
            print(f"**Turno {i}:**\n\n> {t.texto}\n")
            if t.resposta_pergunta:
                print(f"Pergunta do bot → responder **{t.resposta_pergunta}**.\n")
            if t.decisao_cartao != "permitir_uma_vez":
                print(f"Cartão \"Precisa de você\" → **{t.decisao_cartao}**.\n")
        if fx.cartao_esperado:
            print(f"Cartão/pergunta esperado: {fx.cartao_esperado}.\n")


async def principal() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("acao", choices=["preparar", "conectar", "trocar-senha", "limpar", "modelos", "rodar", "resumo", "tabela",
                                     "reconferir", "reconferir-todas", "autoteste", "recoletar", "pedidos", "wikipedia",
                                     "bot-pc", "nova-g", "registrar-g", "anotar"])
    ap.add_argument("tarefas", nargs="*")
    ap.add_argument("--vezes", type=int, default=3)
    ap.add_argument("--primeira-rodada", type=int, default=1)
    ap.add_argument("--log-worker", type=Path)
    ap.add_argument("--resultado", choices=["ok", "parcial", "falhou", "nao_executado"])
    ap.add_argument("--classe", default="")
    ap.add_argument("--prova", default="")
    ap.add_argument("--nota", default="")
    ap.add_argument("--banco", action="store_true", help="reconferir: reler as memórias do Postgres (provas antigas)")
    ap.add_argument("--analise", type=Path, help="JSON do conferir_g.ps1 analisar (registrar-g)")
    ap.add_argument("--repetir-429", type=int, default=2, help="repete a execução que terminou só por 429")
    a = ap.parse_args()
    if a.acao == "autoteste":
        sys.exit(autoteste())
    if a.acao == "preparar":
        await preparar()
    elif a.acao == "conectar":
        await conectar((a.tarefas or [TIPO_PROVEDOR])[0])
    elif a.acao == "trocar-senha":
        await trocar_senha()
    elif a.acao == "reconferir-todas":
        await reconferir_todas(a.banco)
    elif a.acao == "modelos":
        await listar_modelos()
    elif a.acao == "limpar":
        await limpar_bots()
    elif a.acao == "resumo":
        resumo()
    elif a.acao == "recoletar":
        await recoletar(a.tarefas[0], a.tarefas[1])
    elif a.acao == "reconferir":
        for pasta in a.tarefas:
            await reconferir(pasta, a.banco)
    elif a.acao == "tabela":
        print(tabela_l(a.tarefas[0] if a.tarefas else MODELO_FIXO))
    elif a.acao == "pedidos":
        pedidos()
    elif a.acao == "bot-pc":
        await criar_bot_pc()
    elif a.acao == "nova-g":
        await nova_g(a.tarefas[0].upper(), a.primeira_rodada)
    elif a.acao == "registrar-g":
        await registrar_g(a.tarefas[0].upper(), a.primeira_rodada, a.resultado, a.classe, a.prova, a.log_worker, a.analise)
    elif a.acao == "anotar":
        anotar(a.tarefas[0], a.resultado, a.classe, a.nota)
    elif a.acao == "wikipedia":
        for n in range(a.primeira_rodada, a.primeira_rodada + a.vezes):
            await reproduzir_wikipedia(n, a.log_worker)
    else:
        if "COLOCAR_SHA" in URL_PAGINAS:
            sys.exit("Defina BASELINE_PAGINAS_SHA (commit que tem docs/benchmarks/paginas/).")
        for fid in a.tarefas or list(FIXTURES):
            for n in range(a.primeira_rodada, a.primeira_rodada + a.vezes):
                for _tentativa in range(a.repetir_429 + 1):
                    reg = await executar(fid, n, a.log_worker)
                    if "cota diaria" in sem_acento(str(reg.get("resposta_final", ""))):
                        # Cota do DIA do plano grátis: repetir hoje só gasta tempo. Para e avisa.
                        print(f"  {fid} r{n}: COTA DIÁRIA do provedor acabou; parei a rodada (baseline.md §2.1)")
                        sys.exit(3)
                    so_429 = reg.get("classe") == "cota_provedor"
                    if not so_429 or _tentativa == a.repetir_429:
                        break
                    print(f"  {fid} r{n}: parou por limite do provedor (429); espera 90 s e repete (não conta como falha)")
                    await asyncio.sleep(90)


if __name__ == "__main__":
    if sys.platform == "win32":  # psycopg async não roda no ProactorEventLoop
        asyncio.run(principal(), loop_factory=asyncio.SelectorEventLoop)
    else:
        asyncio.run(principal())
