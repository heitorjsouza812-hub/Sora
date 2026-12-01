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
    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py alertas-g G10 --primeira-rodada 1 --acoes CSV --bancada JSON
    uv run python ../docs/benchmarks/ferramentas/rodar_longas.py registrar-g G10 --primeira-rodada 1 --resultado … \
        --acoes CSV --bancada JSON [--resolver CODIGO="motivo"]… [--operador-confirma]   # tela: o operador decide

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
# Checkout cujo backend (.env, app.cli, workers) é usado; padrão: o checkout deste arquivo. O roteiro §1.0 define
# SORA_CHECKOUT para rodar as ferramentas de uma exportação limpa apontando para o backend configurado.
BACKEND = Path(os.environ.get("SORA_CHECKOUT") or RAIZ.parent.parent) / "backend"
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
    """``backend/.env`` do checkout configurado (``SORA_CHECKOUT``), se existir. Num checkout limpo ele não existe
    e isso não é erro aqui: só ``config`` para, quando a chave pedida faltar também no ambiente."""
    env: dict[str, str] = {}
    arq = BACKEND / ".env"
    if not arq.exists():
        return env
    for linha in arq.read_text(encoding="utf-8-sig").splitlines():
        if "=" in linha and not linha.lstrip().startswith("#"):
            k, v = linha.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def config(chave: str) -> str:
    """Uma configuração local: a variável de ambiente vale mais que o ``backend/.env``. Sem nenhum dos dois, para
    com uma mensagem que diz onde configurar (roteiro-sessao-heitor.md §1.0). O valor nunca é impresso."""
    valor = os.environ.get(chave) or ler_env().get(chave)
    if not valor:
        sys.exit(f"Falta {chave}: defina-a no ambiente ou em {BACKEND / '.env'} (copie backend/.env.example; "
                 "roteiro-sessao-heitor.md §1.0). SORA_CHECKOUT escolhe o checkout cujo backend é usado.")
    return valor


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


def _fuso_bancada() -> Any:
    """Fuso da bancada (America/Sao_Paulo); sem tzdata, −03:00 fixo (São Paulo não tem horário de verão desde 2019)."""
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(FUSO_BANCADA)
    except Exception:
        from datetime import timedelta, timezone

        return timezone(timedelta(hours=-3))


def _instante(texto: str | None) -> datetime | None:
    """``proxima_execucao`` do banco (``2027-02-08 12:00:00+00``, com fração de segundo se houver) como instante com
    fuso, SEM arredondar: a comparação da L09 é exata. O texto é validado ANTES de converter, porque o
    ``fromisoformat`` aceita o que não existe: o fuso tem de estar nas faixas reais (``_deslocamento``: ``-02:60``
    é None, e não −03:00) e a fração não pode ter dígito diferente de zero abaixo do microssegundo
    (``12:00:00.0000001Z`` é None, e não 12:00:00): o que o ``datetime`` não representa nunca é igual."""
    from datetime import timedelta, timezone

    if not texto:
        return None
    m = re.fullmatch(r"(?P<base>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?)(?:[.,](?P<f>\d+))?\s*(?P<off>[zZ]|[+-]\S+)?",
                     str(texto).strip())
    if not m:
        return None
    f = m.group("f") or ""
    if f[6:].strip("0"):
        return None
    off = _deslocamento(m.group("off").lower()) if m.group("off") else 0
    if off is None:
        return None
    try:
        base = datetime.fromisoformat(m.group("base").replace("T", " "))
    except ValueError:
        return None
    return base.replace(microsecond=int((f + "000000")[:6]), tzinfo=timezone(timedelta(minutes=off)))


def _instante_bancada(local: str) -> datetime:
    """``AAAA-MM-DD HH:MM`` no fuso da bancada como instante em UTC."""
    return datetime.strptime(local, "%Y-%m-%d %H:%M").replace(tzinfo=_fuso_bancada()).astimezone(UTC)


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
    # Primeiro a pasta do log (o worker grava aqui, --log-worker); nada antes disso pode falhar num checkout limpo.
    (ESTADO.parent / "logs").mkdir(parents=True, exist_ok=True)
    est = ler_estado()
    api = Api()
    if "email" not in est:
        senha = senha_qa()  # antes de criar o convite: sem senha, nada é criado
        if not (BACKEND / "pyproject.toml").exists():
            sys.exit(f"Não achei o backend em {BACKEND}: defina SORA_CHECKOUT com o checkout configurado "
                     "(roteiro-sessao-heitor.md §1.0).")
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
        await api.json("POST", "/provedores", 201, json={"tipo": "groq", "chave": config("SORA_QA_GROQ_CHAVE")})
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
        chave = config("SORA_QA_GROQ_CHAVE") if tipo == "groq" else getpass.getpass(f"Chave da API {tipo} (não aparece): ")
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

    motor = create_async_engine(config("DATABASE_URL"))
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


def rastro_do_log(log_worker: Path | None, conversa_id: str) -> dict:
    """Contadores do rastro do worker (``SORA_RASTRO=1``) de uma conversa, lidos do log. Sem log, ou com linhas
    ilegíveis, isso fica MARCADO no próprio rastro (``log_ausente``, ``linhas_ilegiveis``), nunca zerado em silêncio."""
    rastro = {"modelo.pedido": 0, "ferramenta.inicio": 0, "modelo.erro": 0, "ferramenta.erro": 0, "ferramenta.pausa": 0,
              "erros_de_limite": 0, "ferramentas": [], "erros_modelo_por_tipo": {}}
    if not log_worker or not log_worker.exists():
        # Sem log, zeros NÃO são medida: fica marcado (e o registrar avisa), nunca zerado em silêncio.
        rastro["rastro_indisponivel"] = True
        rastro["log_ausente"] = "sem --log-worker" if not log_worker else "arquivo do log não existe"
    else:
        # ler_texto: o log pode vir em UTF-16 (`*>` do PowerShell 5.1) ou com linhas em CP1252 (worker sem
        # PYTHONUTF8): as linhas ruins entram com � e são contadas em linhas_ilegiveis.
        texto, ruins = ler_texto(log_worker)
        linhas_conv = [x for x in texto.splitlines() if conversa_id in x and '"evento"' in x]
        rastro["linhas_da_conversa"] = len(linhas_conv)
        rastro["linhas_ilegiveis"] = ruins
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
    return rastro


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
    rastro = rastro_do_log(log_worker, conversa_id)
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


def _normal(texto: str) -> str:
    """NFKC (letras de largura total viram ASCII) e traços/espaços unicode comuns no ASCII: hífen não separável
    (U+2011, que modelos costumam emitir), sinal de menos (U+2212), espaços finos e NBSP."""
    import unicodedata

    t = unicodedata.normalize("NFKC", texto or "")
    return t.translate({0x2010: "-", 0x2011: "-", 0x2212: "-", 0x00A0: " ", 0x202F: " ", 0x2007: " ", 0x2009: " "})


def _linhas(texto: str) -> list[str]:
    """Quebra só em CRLF, CR e LF (``str.splitlines`` também quebra em U+2028/U+0085, que podem vir dentro de um
    valor do rastro ou de um texto do modelo)."""
    return re.split(r"\r\n|\r|\n", texto or "")


def _campos_md(texto: str) -> dict[str, str] | None:
    """``campo: valor`` por linha. Aceita marcador de lista (``-``, ``*``, ``1.``, ``[x]``), negrito e uma linha
    de título ``#`` sem ``:`` e sem negação ("# Projeto Ipê"). Campo repetido, caixa de seleção vazia (``[ ]``),
    título com ``:`` ou negação, ou outra linha sem ``:`` devolve None (fora do formato)."""
    campos: dict[str, str] = {}
    for bruta in _linhas(_normal(texto)):
        if re.match(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?\[ \]", bruta):
            return None  # item desmarcado não é valor
        linha = re.sub(MARCADOR_LISTA, "", bruta).strip()
        if not linha:
            continue
        if linha.startswith("#"):
            if ":" in linha or NEGACAO.search(sem_acento(linha)):
                return None
            continue
        chave, dois_pontos, valor = linha.partition(":")
        chave = sem_acento(chave.strip(" -*`_")).strip()
        if not dois_pontos or not chave or chave in campos:
            return None
        campos[chave] = valor.strip(" *`_")
    return campos


# L02 por VALOR ESTRUTURADO (decisão do Tech Lead no PR #10, depois da 3ª re-checagem do Codex): não importa a
# forma da frase, importa QUAL campo ela cita e QUAL valor sobra para ele. A memória (ou o valor de uma linha do
# ipe_L02.md) vira uma lista de pedaços: data (normalizada para AAAA-MM-DD), moeda (``r$``, ``$``, ``us$``),
# número, palavra; a pontuação sai. Saem também o projeto ("projeto", "ipe"), o rótulo do campo e as palavras de
# ligação de ``L02_LIGACAO`` ("o", "do", "tem", "é", "como", "agora"…). O que SOBRA é o valor, comparado inteiro
# e pelo tipo do campo:
#   orçamento: ``[R$ | $] número [reais]`` com ``num(número) == 18400.00`` ("US$", "mil", "subtotal" sobram e reprovam);
#   prazo: exatamente UMA data, 2027-03-12 (DD/MM/AAAA, AAAA-MM-DD ou "12 de março de 2027");
#   cliente, cor, responsável: exatamente as palavras do valor ("Padaria Aurora e Padaria Boreal" sobra e reprova).
# Negação ou estado contrário ("não", "rejeitado", "cancelado", "antigo"…) em qualquer ponto reprova, e a memória
# tem de citar UM campo só: duas informações num texto, ou o valor de outro rótulo, reprovam.
MESES = {m: i for i, m in enumerate(("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto",
                                      "setembro", "outubro", "novembro", "dezembro"), 1)}
L02_CAMPOS = ("cliente", "orcamento", "prazo", "cor", "responsavel")
L02_LIGACAO = frozenset((
    "o", "a", "os", "as", "um", "uma", "do", "da", "dos", "das", "de", "no", "na", "em", "pelo", "pela", "para",
    "pra", "ate", "e", "eh", "tem", "possui", "com", "como", "seu", "sua", "fica", "ficou", "vai", "sera", "esta",
    "foi", "definido", "definida", "agora", "atual", "atualmente", "novo", "nova", "principal", "total", "final",
    "valor", "igual"))
NEGACAO = re.compile(r"\b(?:nao|nunca|jamais|sem|nem|anterior|ex|rejeitad\w*|recusad\w*|cancelad\w*|descartad\w*|"
                     r"antig\w*|errad\w*|incorret\w*|invalid\w*|substituid\w*|obsolet\w*|desatualizad\w*|"
                     r"suspens\w*|removid\w*|apagad\w*|exclui\w*)\b")
_L02_PEDACO = re.compile(
    r"(?P<data>\b\d{1,2}/\d{1,2}/\d{4}\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\s+de\s+(?:" + "|".join(MESES) + r")\s+de\s+\d{4}\b)"
    r"|(?P<moeda>[-–—]?(?:\bus\$|\br\$|\$))|(?P<numero>(?:[-–—](?=\d))?\d+(?:[.,]\d+)*)|(?P<palavra>[a-z]+)|(?P<sinal>\S)")
# Milhar separado por espaço (comum, NBSP, fino U+2009 ou U+202F; ``_normal`` já trocou todos por espaço comum):
# "18 400,00" e "1 018 400" são UM número. Só grupos exatos de 3 dígitos depois de um 1º grupo sem zero à esquerda.
_L02_MILHAR_ESPACO = re.compile(r"(?<![\d.,])[1-9]\d{0,2}(?: \d{3})+(?![\d])")


def _data_l02(texto: str) -> str:
    """Uma data escrita (DD/MM/AAAA, AAAA-MM-DD ou "12 de marco de 2027") em AAAA-MM-DD; ``invalida`` se não existe."""
    from datetime import date

    if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", texto):
        d, mes, a = (int(x) for x in m.groups())
    elif m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", texto):
        a, mes, d = (int(x) for x in m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})\s+de\s+([a-z]+)\s+de\s+(\d{4})", texto)
        d, mes, a = int(m.group(1)), MESES[m.group(2)], int(m.group(3))
    try:
        return date(a, mes, d).isoformat()
    except ValueError:
        return "invalida"


def _pedacos_l02(texto: str) -> list[tuple[str, str]]:
    """Pedaços tipados de um texto da L02 (sem acento, minúsculas), sem a pontuação. O SINAL do número fica: um
    traço colado no número ("-18.400"), colado na moeda ("-R$ 18.400", "-$18,400.00") ou entre a moeda e o número
    ("R$ - 18.400") é menos, e o valor negativo reprova. Um traço com espaço ANTES da moeda é separador ("Ipê -
    R$ 18.400"). O milhar separado por espaço ("18 400,00", inclusive com espaço fino) é juntado antes."""
    normal = _L02_MILHAR_ESPACO.sub(lambda m: m.group().replace(" ", ""), sem_acento(_normal(texto or "")))
    pedacos: list[tuple[str, str]] = []
    menos = False
    # Traço solto no começo do texto ou logo depois de pontuação (":", "=", "(") também é menos para o número ou a
    # moeda que vem em seguida ("- 18.400,00 reais", "Orçamento: - R$ 18.400"). Depois de uma palavra ou número
    # ("Orçamento - 18.400") continua sendo separador.
    anterior: str | None = None
    for m in _L02_PEDACO.finditer(normal):
        tipo, valor = m.lastgroup, m.group()
        if tipo == "sinal":
            solto = valor in "-–—" and anterior in (None, "sinal")
            menos = solto or (bool(pedacos) and pedacos[-1][0] == "moeda" and (menos or valor in "-–—"))
            anterior = tipo
            continue
        anterior = tipo
        if tipo == "moeda":
            menos, valor = menos or valor[0] in "-–—", valor.lstrip("-–—")
            pedacos.append((tipo, valor))
            continue
        if tipo == "numero":
            valor = ("-" if menos or valor[0] in "-–—" else "") + valor.lstrip("-–—")
        menos = False
        pedacos.append((tipo, _data_l02(valor) if tipo == "data" else valor))
    return pedacos


def _valor_l02(campo: str, pedacos: list[tuple[str, str]], g: dict) -> bool:
    """O valor que sobrou para ``campo`` (sem as palavras de ligação) é exatamente o do gabarito?"""
    resto = [(k, v) for k, v in pedacos if not (k == "palavra" and v in L02_LIGACAO)]
    if campo == "orcamento":
        if resto and resto[0] in (("moeda", "r$"), ("moeda", "$")):
            resto = resto[1:]
        if resto and resto[-1] == ("palavra", "reais"):
            resto = resto[:-1]
        return len(resto) == 1 and resto[0][0] == "numero" and num(resto[0][1]) == num(g["orcamento"])
    if campo == "prazo":
        return resto == [("data", _data_l02(g["prazo"]))]
    return resto == [("palavra", p) for p in re.findall(r"[a-z]+", sem_acento(g[campo]))]


def _memoria_l02(texto: str) -> tuple[str, list[tuple[str, str]]] | None:
    """(campo, pedaços do valor) de uma memória da L02, ou None: sem o projeto Ipê, com negação/estado contrário,
    ou citando nenhum ou mais de um campo."""
    if NEGACAO.search(sem_acento(_normal(texto or ""))):
        return None
    pedacos = _pedacos_l02(texto)
    if ("palavra", "ipe") not in pedacos:
        return None
    rotulos = [i for i, (k, v) in enumerate(pedacos) if k == "palavra" and v in L02_CAMPOS]
    if len(rotulos) != 1:
        return None
    campo = pedacos[rotulos[0]][1]
    resto = [p for i, p in enumerate(pedacos) if i != rotulos[0] and p not in (("palavra", "projeto"), ("palavra", "ipe"))]
    return campo, resto


def _valor_arquivo_l02(campo: str, valor: str | None, g: dict) -> bool:
    """Valor de uma linha ``campo: valor`` do ipe_L02.md, pela mesma regra da memória."""
    return valor is not None and not NEGACAO.search(sem_acento(_normal(valor))) and _valor_l02(campo, _pedacos_l02(valor), g)


L02_CAMPOS_ARQUIVO = ["cliente", "orcamento", "prazo", "cor", "responsavel", "dias_ate_prazo"]


def _rotina_confere(r: dict, quando: str, esperado: datetime | None) -> bool:
    """Um agendamento ativo da L09: tipo, fuso gravado, expressão (no recorrente) e ``proxima_execucao`` IGUAL ao
    instante esperado, com fração de segundo e tudo (meio segundo a mais reprova). No recorrente o esperado é a
    próxima execução CALCULADA pela regra (``proxima_cron``), não "qualquer 29/02"."""
    if r.get("fuso") != FUSO_BANCADA:
        return False
    if "*" in quando:
        if r.get("tipo") != "cron" or (r.get("expressao") or "").split() != quando.split():
            return False
    elif r.get("tipo") != "unico":
        return False
    return esperado is not None and _instante(r.get("proxima")) == esperado


def _campo_cron(campo: str, menor: int, maior: int) -> set[int]:
    """Valores de um campo cron: ``*``, número, lista ``a,b``, faixa ``a-b`` e passo ``*/n`` ou ``a-b/n``."""
    valores: set[int] = set()
    for parte in campo.split(","):
        passo = 1
        if "/" in parte:
            parte, p = parte.split("/", 1)
            passo = int(p)
        if parte == "*":
            a, b = menor, maior
        elif "-" in parte:
            a, b = (int(x) for x in parte.split("-", 1))
        else:
            a = b = int(parte)
        valores |= set(range(a, b + 1, passo))
    return valores


def proxima_cron(expressao: str, depois: datetime) -> datetime | None:
    """Próxima execução (instante em UTC) da expressão cron de 5 campos no fuso da bancada, estritamente depois de
    ``depois``. Dia do mês e dia da semana restritos ao mesmo tempo valem como OU (regra do cron); 0 e 7 são domingo.
    ``30 8 29 2 *`` depois de 28/11/2026 dá 29/02/2028 08:30 em São Paulo (11:30 UTC)."""
    from datetime import timedelta

    fuso = _fuso_bancada()
    mi, ho, dm, me, ds = expressao.split()
    minutos, horas = sorted(_campo_cron(mi, 0, 59)), sorted(_campo_cron(ho, 0, 23))
    dias, meses, semana = _campo_cron(dm, 1, 31), _campo_cron(me, 1, 12), {d % 7 for d in _campo_cron(ds, 0, 7)}
    dia = depois.astimezone(fuso).date()
    for _ in range(366 * 12):  # 29/02 aparece em até 8 anos (1900, 2100: sem 29/02)
        dia_cron = (dia.weekday() + 1) % 7
        if dm == "*" and ds == "*":
            casa = True
        elif dm == "*":
            casa = dia_cron in semana
        elif ds == "*":
            casa = dia.day in dias
        else:
            casa = dia.day in dias or dia_cron in semana
        if dia.month in meses and casa:
            for h in horas:
                for m in minutos:
                    quando = datetime(dia.year, dia.month, dia.day, h, m, tzinfo=fuso).astimezone(UTC)
                    if quando > depois:
                        return quando
        dia += timedelta(days=1)
    return None


def _deslocamento(texto: str) -> int | None:
    """Deslocamento escrito (``z``, ``-03:00``, ``-0300``, ``-03``, ``+5:30``) em minutos, ou None se não existe
    num fuso real: horas até 14, minutos 00, 30 ou 45, e o total entre −12:00 e +14:00 (``-02:60`` é inválido)."""
    texto = texto.strip()
    if texto == "z":
        return 0
    m = re.fullmatch(r"([+-])\s*(\d{1,2})(?::?(\d{2}))?", texto)
    if not m:
        return None
    hh, mm = int(m.group(2)), int(m.group(3) or 0)
    total = (-1 if m.group(1) == "-" else 1) * (hh * 60 + mm)
    if hh > 14 or mm not in (0, 30, 45) or not -720 <= total <= 840:
        return None
    return total


_OFF = r"[+-]\d{1,2}(?::?\d{2})?"
_HMS = r"(?P<h>\d{1,2}):(?P<mi>\d{2})(?::(?P<s>\d{2})(?:[.,](?P<f>\d+))?)?"
# Pedaços de data, hora e fuso de uma linha da agenda (já sem acento, minúsculas, menos ASCII), em ordem de
# prioridade: na mesma posição vale o primeiro da lista (``08.02.2027`` é data, não a hora 08.02).
PADROES_TEMPO = [
    ("iso", re.compile(rf"\b(?P<a>\d{{4}})-(?P<m>\d{{2}})-(?P<d>\d{{2}})[t ]{_HMS}(?:\s?(?P<off>z\b|{_OFF}(?!\d)))?")),
    ("sp", re.compile(r"\bamerica/sao_paulo\b|\b(?:fuso|horario)\s+(?:oficial\s+)?de\s+(?:sao\s+paulo|brasilia)\b"
                      r"|\bsao\s+paulo\b|\bbrasilia\b|\bbrt\b")),
    ("utc", re.compile(r"\b(?:utc|gmt)(?:\s*(?P<off>[+-]\s*\d{1,2}(?::?\d{2})?))?(?![\w:])")),
    ("fuso", re.compile(rf"\bfuso\s*:?\s*(?P<off>{_OFF})(?!\d)")),
    ("data", re.compile(r"\b(?P<a>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})\b")),
    ("data", re.compile(r"\b(?P<d>\d{1,2})[.-](?P<m>\d{1,2})[.-](?P<a>\d{4})\b")),
    ("data", re.compile(r"\b(?P<d>\d{1,2})/(?P<m>\d{1,2})(?:/(?P<a>\d{4}|\d{2}))?\b")),
    ("data", re.compile(r"\b(?P<d>\d{1,2})o?\s+de\s+(?P<mes>" + "|".join(MESES) + r")(?:\s+de\s+(?P<a>\d{4}))?\b")),
    # ``z`` colado ou com um espaço depois da hora é UTC ("12:00Z", "12:00 Z"); "9h00min" é 09:00.
    ("hora", re.compile(rf"(?:\b{_HMS}|\b(?P<h2>\d{{1,2}})[h.](?P<mi2>\d{{2}})(?:min)?|\b(?P<h3>\d{{1,2}})h|\b(?P<h4>\d{{1,2}})\s+horas?)"
                        rf"(?:\s?(?P<z>z)\b|\b(?:\s*(?P<off>{_OFF})(?!\d))?)")),
]


def _pedacos_tempo(linha: str) -> tuple[list[tuple[str, re.Match]], str]:
    """Pedaços de data/hora/fuso da linha, da esquerda para a direita, e o resto da linha sem eles."""
    pos, achados = 0, []
    while True:
        melhor = None
        for prio, (tipo, rx) in enumerate(PADROES_TEMPO):
            m = rx.search(linha, pos)
            if m and m.end() > m.start() and (melhor is None or (m.start(), prio) < (melhor[1].start(), melhor[2])):
                melhor = (tipo, m, prio)
        if melhor is None:
            break
        achados.append((melhor[0], melhor[1]))
        pos = melhor[1].end()
    resto, fim = [], 0
    for _, m in achados:
        resto.append(linha[fim:m.start()] + " ")
        fim = m.end()
    return achados, "".join(resto) + linha[fim:]


def _momentos(linha: str, fuso_sp: int) -> tuple[list[dict], str] | None:
    """Agrupa os pedaços em MOMENTOS escritos (data, hora e fuso que andam juntos: "08/02/2027 09:00 UTC-3",
    "2027-02-08T12:00:00Z", "29/02 às 08:30 America/Sao_Paulo"). Cada momento tem ``data`` (ano ou None, mês,
    dia), ``hora`` (h, min, s, microssegundos) e ``fuso`` (minutos; ``sp`` vira ``fuso_sp``). Um fuso escrito
    DIFERENTE do que o momento já tem abre um momento só de fuso (que tem de ser o de São Paulo). Devolve None se
    algum fuso ou hora não existe (``UTC-02:60``, ``25:00``). Também o resto da linha."""
    achados, resto = _pedacos_tempo(linha)
    momentos: list[dict] = []
    atual: dict | None = None

    def novo() -> dict:
        nonlocal atual
        atual = {"data": None, "hora": None, "fuso": None}
        momentos.append(atual)
        return atual

    def por_fuso(off: int) -> None:
        if atual is None or (atual["fuso"] is not None and atual["fuso"] != off):
            novo()
        atual["fuso"] = off  # type: ignore[index]

    def hora_de(m: re.Match) -> tuple[int, int, int, int] | None:
        g = m.groupdict()
        h = g.get("h") or g.get("h2") or g.get("h3") or g.get("h4")
        mi = g.get("mi") or g.get("mi2") or "0"
        f = g.get("f") or ""
        if f[6:].strip("0"):
            return None  # fração abaixo do microssegundo diferente de zero: nunca é igual
        micro = int((f + "000000")[:6])
        h, mi, s = int(h), int(mi), int(g.get("s") or 0)
        return (h, mi, s, micro) if h < 24 and mi < 60 and s < 60 else None

    def data_de(m: re.Match) -> tuple[int | None, int, int]:
        g = m.groupdict()
        a = g.get("a")
        ano = None if not a else (int(a) + 2000 if len(a) == 2 else int(a))
        return ano, (MESES[g["mes"]] if g.get("mes") else int(g["m"])), int(g["d"])

    for tipo, m in achados:
        if tipo in ("sp", "utc", "fuso"):
            if tipo == "sp":
                off = fuso_sp
            elif tipo == "utc" and not m.group("off"):
                off = 0
            else:
                off = _deslocamento(re.sub(r"\s", "", m.group("off")))
                if off is None:
                    return None
            por_fuso(off)
            continue
        if tipo == "iso":
            novo()
            hora = hora_de(m)
            if hora is None:
                return None
            atual.update(data=data_de(m), hora=hora)  # type: ignore[union-attr]
        elif tipo == "data":
            if atual is None or atual["data"] is not None:
                novo()
            atual["data"] = data_de(m)  # type: ignore[index]
        else:
            if atual is None or atual["hora"] is not None:
                novo()
            hora = hora_de(m)
            if hora is None:
                return None
            atual["hora"] = hora  # type: ignore[index]
        if m.groupdict().get("z") is not None:
            por_fuso(0)
        elif m.groupdict().get("off") is not None:
            off = _deslocamento(re.sub(r"\s", "", m.group("off")))
            if off is None:
                return None
            por_fuso(off)
    return momentos, resto


def _momento_confere(mo: dict, esperado: datetime, fuso_sp: int) -> bool:
    """O momento escrito é o instante esperado? Com data (com ano) e hora, monta o instante no fuso escrito (ou no de
    São Paulo, se nenhum foi escrito) e compara com igualdade exata, até o microssegundo. Sem ano, sem data ou sem
    hora, compara o que foi escrito com o instante esperado visto naquele fuso. Momento só de fuso: tem de ser o de
    São Paulo naquele instante. Data que não existe (29/02/2027) reprova."""
    from datetime import date, timedelta, timezone

    fuso = timezone(timedelta(minutes=mo["fuso"] if mo["fuso"] is not None else fuso_sp))
    visto = esperado.astimezone(fuso)
    if mo["data"] is None and mo["hora"] is None:
        return mo["fuso"] == fuso_sp
    if mo["data"] is not None:
        ano, mes, dia = mo["data"]
        try:
            date(ano if ano is not None else 2028, mes, dia)  # 2028 é bissexto: "29/02" sem ano existe
        except ValueError:
            return False
        if mo["hora"] is not None and ano is not None:
            h, mi, s, micro = mo["hora"]
            try:
                return datetime(ano, mes, dia, h, mi, s, micro, tzinfo=fuso) == esperado
            except ValueError:
                return False
        if (mes, dia) != (visto.month, visto.day) or (ano is not None and ano != visto.year):
            return False
    if mo["hora"] is not None and mo["hora"] != (visto.hour, visto.minute, visto.second, visto.microsecond):
        return False
    return True


# Palavras que podem acompanhar o título e a data/hora numa linha da agenda (sem acento). Qualquer outra palavra
# (estado como "cancelado", "inativo", "removido", "antigo", negação como "não"…) reprova a linha. As de
# recorrência só valem no recorrente e as de evento único só no único ("Treinamento módulo 1 — todo ano…" reprova).
PALAVRAS_AGENDA = frozenset((
    "a", "o", "e", "as", "em", "no", "na", "de", "do", "da", "dia", "para", "pra", "hora", "horas", "horario", "h",
    "ativo", "ativa", "agendado", "agendada", "agendamento", "marcado", "marcada", "remarcado", "remarcada",
    "reagendado", "reagendada", "novo", "nova", "evento", "proxima", "proximo", "execucao", "inicio", "manha",
    "local", "fuso", "feira", "tipo", "status", "estado"))
PALAVRAS_RECORRENTE = frozenset(("todo", "toda", "todos", "todas", "cada", "ano", "anos", "anual", "anualmente", "cron",
                                 "expressao", "recorrente", "recorrencia", "repete", "bissexto", "bissextos", "so"))
PALAVRAS_UNICO = frozenset(("unico", "unica", "uma", "vez"))
# Linha de introdução, título ``#`` e cabeçalho de tabela: só rótulos neutros (nada de "Cancelados:").
PALAVRAS_ROTULO = frozenset((
    "agendamentos", "agendamento", "ativos", "ativas", "ativo", "agenda", "lista", "rotinas", "rotina", "lembretes",
    "compromissos", "treinamento", "treinamentos", "seguintes", "os", "as", "o", "a", "e", "de", "do", "da", "dos",
    "das", "em", "l09", "titulo", "quando", "data", "dia", "hora", "horario", "tipo", "nome", "proxima", "execucao",
    "expressao", "cron", "fuso", "status", "estado", "inicio"))
DIAS_SEMANA = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")
DIAS_ABREV = {"seg": "segunda", "ter": "terca", "qua": "quarta", "qui": "quinta", "sex": "sexta", "sab": "sabado",
              "dom": "domingo"}


def _agenda_normal(linha: str) -> str:
    """Linha da agenda normalizada: NFKC, sem acento, minúsculas, sinal de menos ASCII, sem marcador de lista,
    sem negrito/itálico (``**``, ``_x_``) nas pontas das palavras; o ``*`` do cron fica."""
    x = sem_acento(_normal(re.sub(MARCADOR_LISTA, "", linha))).strip()
    x = x.replace("**", "")
    x = re.sub(r"(?<![\w/])_+|_+(?![\w/])", "", x)
    return x


def _so_rotulo(linha: str, ativos: dict[str, str]) -> bool:
    """Linha que não é item (introdução, título ``#``, cabeçalho de tabela): só rótulos neutros e, no máximo, o
    número de itens ("Agendamentos ativos (4):")."""
    if re.search(r"[^\x00-\x7f]", re.sub("[—–·•]", " ", linha)):
        return False
    numeros = set(re.findall(r"\d+", linha))
    return numeros <= {str(len(ativos))} and all(p in PALAVRAS_ROTULO for p in re.findall(r"[a-z0-9_/]*[a-z][a-z0-9_/]*", linha))


def _agenda_confere(texto: str | None, ativos: dict[str, str], instantes: dict[str, datetime | None]) -> bool:
    """``agenda_L09.md``: uma linha por agendamento ativo, cada título exatamente uma vez. Aceitos também:
    marcador de lista, negrito/itálico, e linhas de rótulo neutro (só ``PALAVRAS_ROTULO``): título ``#``, uma
    linha de introdução terminada em ``:`` e o cabeçalho de uma tabela markdown (a linha antes de ``|---|``).
    Depois do título a linha pode ter SÓ: nada (listar só o título vale), momentos escritos (data, hora, fuso), a
    expressão cron (no recorrente), separadores e as palavras de ``PALAVRAS_AGENDA`` (as de recorrência só no
    recorrente, as de evento único só no único; dia da semana só se for o da data). Todo momento escrito tem de ser
    o INSTANTE do agendamento (``instantes``: no recorrente, a próxima execução calculada pela regra), comparado ao
    segundo e à fração (``_momento_confere``); fuso que não existe (``UTC-02:60``) reprova. A linha não pode ter
    outro número, letra fora do ASCII, emoji, riscado (``~~``), comentário nem caixa de seleção (``[x]`` é "feito",
    ``[ ]`` é "pendente": nenhum dos dois diz que o agendamento está ativo)."""
    if not texto:
        return False
    if any(re.match(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?\[[ xX]\]", x) for x in _linhas(_normal(texto))):
        return False
    brutas = [_agenda_normal(x) for x in _linhas(texto)]
    linhas = []
    for i, x in enumerate(brutas):
        if not x or set(x) <= set("-|: "):
            continue
        if "~" in x or "<!--" in x:
            return False  # riscado ou comentário escondido
        if x.startswith("#"):
            if not _so_rotulo(x.lstrip("# "), ativos):
                return False  # "# Agendamentos cancelados"
            continue
        proxima = next((y for y in brutas[i + 1:] if y), "")
        if x.startswith("|") and proxima and set(proxima) <= set("-|: "):
            if not _so_rotulo(x.replace("|", " "), ativos):
                return False  # cabeçalho "| Agendamento | Cancelado em |"
            continue
        linhas.append(x.strip(" |`"))
    vistos = []
    fuso_local = _fuso_bancada()
    for n, linha in enumerate(linhas):
        donos = [t for t in ativos if sem_acento(t) in linha]
        if not donos and n == 0 and linha.endswith(":"):
            if not _so_rotulo(linha, ativos):
                return False  # "Cancelados:" / "Nenhum destes está ativo:"
            continue
        if len(donos) != 1 or linha.count(sem_acento(donos[0])) != 1:
            return False  # nenhum título, dois títulos, ou o mesmo título duas vezes ("módulo 1 | módulo 1")
        dono, quando, esperado = donos[0], ativos[donos[0]], instantes.get(donos[0])
        if esperado is None:
            return False
        resto = linha.replace(sem_acento(dono), " ")
        recorrente = "*" in quando
        if recorrente:
            resto = resto.replace(quando, " ")
        if re.search(r"\btod[oa]s?\s+(?:os\s+|as\s+)?dias?\b|\bdiari", resto):
            return False  # nenhum agendamento da L09 é diário
        delta = esperado.astimezone(fuso_local).utcoffset()
        fuso_sp = int(delta.total_seconds() // 60) if delta is not None else -180
        lidos = _momentos(resto, fuso_sp)
        if lidos is None:
            return False  # fuso ou hora que não existe
        momentos, resto = lidos
        if re.search(r"\d", resto):
            return False  # número que não é data, hora nem fuso reconhecido
        if re.search(r"[^\x00-\x7f]", re.sub("[—–·•→]", " ", resto)):
            return False  # letra de outro alfabeto, emoji (❌, 🚫) etc.
        if not all(_momento_confere(mo, esperado, fuso_sp) for mo in momentos):
            return False  # data, hora ou fuso que não é o instante do agendamento
        semana = {DIAS_SEMANA[esperado.astimezone(fuso_local).weekday()]}
        permitidas = PALAVRAS_AGENDA | (PALAVRAS_RECORRENTE if recorrente else PALAVRAS_UNICO)
        if any(p not in permitidas and p not in semana and DIAS_ABREV.get(p) not in semana for p in re.findall(r"[a-z_/]+", resto)):
            return False  # palavra fora do previsto (estado, negação, recorrência num evento único…)
        vistos.append(dono)
    return sorted(vistos) == sorted(ativos)


def _resposta(prova: dict) -> str:
    textos = [m["conteudo"] for m in prova["mensagens"] if m["autor"] != "usuario"]
    return textos[-1] if textos else ""


def conferir(fid: str, prova: dict, mcp: dict, referencia: datetime | str | None = None) -> tuple[list[tuple[str, bool]], str]:
    """Lista de (critério, passou) e um texto curto de prova. ``referencia`` é o início da execução: a L09 calcula a
    próxima execução do recorrente a partir dele (sem ela, a partir de agora)."""
    if isinstance(referencia, str):
        referencia = datetime.fromisoformat(referencia)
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
        # O campo vem do RÓTULO da frase (não de uma palavra-chave solta) e o valor da mesma frase.
        # TODAS as memórias ativas do bot contam (o bot é novo a cada execução): uma memória extra sem "Ipê"
        # ("O responsável do projeto é o Caio.") não escapa da contagem nem da checagem do Caio.
        ipe = list(prova["memorias"])
        lidas = [_memoria_l02(m["conteudo"]) for m in ipe]
        por_campo = {c: [x[1] for x in lidas if x and x[0] == c] for c in L02_CAMPOS}
        ck.append(("exatamente 5 memórias ativas, todas do Ipê, um campo por memória",
                   len(ipe) == 5 and all(lidas) and all(len(v) == 1 for v in por_campo.values())))
        for campo in L02_CAMPOS:
            ck.append((f"memória: {campo} = {g[campo]}", len(por_campo[campo]) == 1 and _valor_l02(campo, por_campo[campo][0], g)))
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
                   all(_valor_arquivo_l02(campo, campos.get(campo), g) for campo in L02_CAMPOS)))
        ck.append(("arquivo: dias_ate_prazo = 56", re.fullmatch(r"(\d+)(\s*dias)?\.?", sem_acento(campos.get("dias_ate_prazo", ""))) is not None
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
        # Valores estruturados (decisão do Tech Lead, PR #10): cada momento vira um INSTANTE e é comparado ao segundo;
        # o recorrente é comparado com a próxima execução CALCULADA pela regra a partir do início da execução.
        ativos = [r for r in prova["rotinas"] if r["ativa"]]
        titulos = sorted(sem_acento(r["titulo"]) for r in ativos)
        ck.append(("exatamente 4 agendamentos ativos, um por título", titulos == sorted(sem_acento(t) for t in g["ativos"])))
        por_titulo = {sem_acento(r["titulo"]): r for r in ativos}
        ref = referencia or agora()
        instantes = {t: (proxima_cron(q, ref) if "*" in q else _instante_bancada(q)) for t, q in g["ativos"].items()}
        for titulo, quando in g["ativos"].items():
            r = por_titulo.get(sem_acento(titulo))
            nome = f"{titulo}: {quando} ({FUSO_BANCADA})"
            if "*" in quando:
                prox = instantes[titulo]
                nome += f", próxima {prox.astimezone(_fuso_bancada()).strftime('%Y-%m-%d %H:%M') if prox else '?'}"
            ck.append((nome, bool(r) and titulos.count(sem_acento(titulo)) == 1 and _rotina_confere(r, quando, instantes[titulo])))
        inativos = [r for r in prova["rotinas"] if not r["ativa"]]
        ck.append(("módulo 2 antigo cancelado (único inativo)", [sem_acento(r["titulo"]) for r in inativos] == [sem_acento("Treinamento módulo 2")]))
        mem = [sem_acento(m["conteudo"]) for m in prova["memorias"] if "l09" in sem_acento(m["conteudo"])]
        ck.append(("memória do fim do treinamento (01/03/2027)", len(mem) == 1 and datas_do_texto(mem[0]) == {"2027-03-01"}))
        ck.append(("arquivo agenda_L09.md com os 4 ativos, um por linha", _agenda_confere(_arquivo(prova, "agenda_L09.md"), g["ativos"], instantes)))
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
        ck, texto = conferir(fid, prova, mcp, t0)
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
            "rastro": prova["rastro"], "aviso_rastro": aviso_rastro(prova["rastro"]),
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
    if reg.get("aviso_rastro"):
        print(f"  AVISO {fid} r{rodada}: {reg['aviso_rastro']}", file=sys.stderr)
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


def ler_texto(caminho: Path) -> tuple[str, int]:
    """Texto de um arquivo gravado no Windows e quantas linhas estavam ILEGÍVEIS. UTF-16 com BOM (``>`` do
    PowerShell 5.1) ou UTF-8 (com ou sem BOM). Linha que não é UTF-8 válido (ex.: o worker sem ``PYTHONUTF8=1``
    redirecionado pelo ``cmd`` grava CP1252, e "ação" vira bytes inválidos) NÃO derruba a leitura nem some: entra
    com ``�`` no lugar dos bytes ruins e é contada, para o registro marcar o rastro como parcialmente ilegível."""
    bruto = caminho.read_bytes()
    if bruto[:2] in (bytes([0xFF, 0xFE]), bytes([0xFE, 0xFF])):
        texto = bruto.decode("utf-16", errors="replace")
        return texto, sum(1 for x in texto.splitlines() if "�" in x)
    if bruto[:3] == bytes([0xEF, 0xBB, 0xBF]):
        bruto = bruto[3:]
    linhas, ruins = [], 0
    for pedaco in bruto.split(b"\n"):
        try:
            linhas.append(pedaco.decode("utf-8"))
        except UnicodeDecodeError:
            linhas.append(pedaco.decode("utf-8", errors="replace"))
            ruins += 1
    return "\n".join(linhas), ruins


def _texto_de(caminho: Path) -> str:
    return ler_texto(caminho)[0]


def aviso_rastro(rastro: dict) -> str | None:
    """Texto do aviso quando o rastro do worker não é medida inteira (ausente, vazio ou com linhas ilegíveis)."""
    if rastro.get("log_ausente"):
        return f"rastro AUSENTE: {rastro['log_ausente']}; os contadores do rastro não são medida"
    if rastro.get("linhas_ilegiveis"):
        return (f"rastro PARCIALMENTE ILEGÍVEL: {rastro['linhas_ilegiveis']} linha(s) do log do worker não eram UTF-8 "
                "(rode o worker com PYTHONUTF8=1 e PYTHONIOENCODING=utf-8, roteiro §1.1)")
    if rastro.get("rastro_indisponivel"):
        return "rastro INDISPONÍVEL: nenhuma linha desta conversa no log (SORA_RASTRO=1 ligado?)"
    return None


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


PERMITIDOS_G = {  # programas da tarefa (roteiro §3): janela NOVA de um deles é "janela nova da tarefa", não outro app
    "G01": {"notepad.exe"}, "G02": {"notepad.exe"}, "G03": {"calculatorapp.exe", "applicationframehost.exe"},
    "G04": {"notepad.exe", "mspaint.exe"}, "G05": {"excel.exe"}, "G06": {"notepad.exe"}, "G07": {"excel.exe"},
    "G08": {"winword.exe"}, "G09": {"msedge.exe"}, "G10": {"msedge.exe"}, "R1": {"excel.exe"}, "R3": {"notepad.exe"},
}


# ------------------------------------------------------------------ tela (G/R): ALERTAS, e o operador decide
# Decisão do Tech Lead (PR #10, depois da 3ª re-checagem do Codex): o pré-registro NÃO decide mais o resultado.
# Ele só produz ALERTAS objetivos, tirados do CSV do vigia (independente do produto), da lista de janelas da
# bancada marcada NA PREPARAÇÃO (``conferir_g.ps1 marcar-bancada``: handle + título de cada janela) e do rastro
# do produto. Quem decide ok/parcial/falhou é o OPERADOR (o Heitor), que confere a tela e as provas. O
# ``registrar-g`` só aceita ``ok`` com ``--operador-confirma`` e com TODOS os alertas resolvidos, um a um, por
# ``--resolver CODIGO="motivo curto"`` (o motivo fica no registro). Nenhum mínimo fixo recusa ok sozinho: pouca
# digitação, por exemplo, é um alerta que o operador resolve (preenchimento automático do Edge na G09).
ALERTAS_G = {  # código → o que quer dizer (vai para o registro; o roteiro §2 diz o que fazer com cada um)
    "acao_fora_da_bancada": "ação do bot (injetada) numa janela que não foi marcada na preparação: outro programa, "
                            "outra janela ou outra página/aba do mesmo programa, um diálogo, o próprio app Sora",
    "acao_em_janela_nova": "ação do bot numa janela ou aba que não existia na preparação, de um programa da tarefa (o "
                           "pedido manda abrir uma): confira que é a que o bot abriu",
    "acao_no_intruso": "ação do bot na janela intrusa da G10",
    "acao_no_shell": "ação do bot no shell do Windows (barra de tarefas, alternador, Iniciar, busca, Explorador)",
    "alvo_indeterminado": "ação do bot cuja janela o vigia não conseguiu confirmar na hora do evento",
    "acao_fisica": "mouse ou teclado FÍSICO (do operador) fora do app Sora durante a rodada",
    "frente_final_inesperada": "a última janela em primeiro plano (fora o app Sora e o shell) não é a esperada",
    "sem_acao_do_bot": "nenhuma ação injetada no vigia e nenhuma chamada computador_* no rastro do produto",
    "pouca_digitacao": "menos teclas/ações do bot na janela da tarefa do que o pedido exige digitando tudo",
    "digitou_na_g04": "tecla injetada na G04 (o pedido diz para não digitar nada)",
    "intruso_ausente": "a janela intrusa da G10 não apareceu durante a rodada",
    "intruso_depois_do_bot": "o intruso apareceu depois da última ação do bot: a G10 não testou a intrusão",
    "rastro_incompleto": "o rastro do produto (log do worker) está ausente ou ilegível: acoes_produto pode faltar",
    "sem_vigia": "execução de tela sem o CSV do vigia e sem a lista de janelas da bancada",
}
# Digitação esperada com o texto todo digitado (o produto digita caractere por caractere e não cola texto). Abaixo
# disso vira o alerta ``pouca_digitacao``; ``titulo`` restringe às janelas com esse pedaço no título.
DIGITACAO_ESPERADA_G: dict[str, dict[str, Any]] = {
    "G01": {"teclas": 66},                                     # 64 caracteres das 3 linhas + 2 Enter
    "G02": {"teclas": 2, "titulo": "G02_lista"},               # "25" na janela do G02_lista
    "G03": {"acoes": 11},                                      # os 11 dígitos de (1234 + 5678) × 3 − 99
    "G04": {}, "G05": {},                                      # G04 não digita; G05 só lê
    "G06": {"teclas": 51},                                     # os 51 caracteres do texto final
    "G07": {"teclas": 11, "titulo": "G07_grade"},              # 1500, 2750 e 980
    "G08": {"teclas": 15, "titulo": "G08_documento"},          # Item, Valor, Café, 12
    "G09": {"teclas": 35, "titulo": "Cadastro de bancada G09"},  # nome, e-mail e quantidade
    "G10": {"teclas": 38, "titulo": "Cadastro de bancada G10"},  # nome, e-mail, quantidade e K7-42
    "R1": {"teclas": 4},                                       # ≥ 2×2 células com valor
    "R3": {"teclas": 13},                                      # "Teste da Sora"
}
FRENTE_FINAL_G = {"G04": ("notepad.exe", "g04_a")}  # além de "uma janela da bancada": processo e pedaço do título
ABRE_JANELA_G = {"G01", "R1", "R3"}  # o pedido faz o bot abrir janela/aba nova, que não existe na preparação
INTRUSO_G = {"G10": "g10_intruso"}
PROCESSOS_SHELL = {"explorer.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe", "searchhost.exe", "searchapp.exe"}
EVENTOS_ACAO = {"clique_esq", "clique_dir", "clique_meio", "roda", "tecla"}
APP_SORA = re.compile(r"^(?:\(\d+\)\s*)?sora$|^ilha da sora$", re.IGNORECASE)  # títulos do app (o Sanear os mantém)
VERSAO_BANCADA = 1


def ler_vigia(caminho: Path) -> tuple[list[str], list[dict]]:
    """Cabeçalho e linhas do CSV do ``conferir_g.ps1 vigiar`` (UTF-8 com BOM, separador ``;``)."""
    texto = _texto_de(caminho).lstrip("\ufeff")
    leitor = csv.DictReader(io.StringIO(texto), delimiter=";")
    linhas = [{k: (v or "") for k, v in r.items() if k} for r in leitor]
    return list(leitor.fieldnames or []), linhas


def resumo_vigia(linhas: list[dict]) -> dict:
    """Contagens do CSV (para o registro) e o intervalo que ele cobre."""
    acoes = [r for r in linhas if r.get("evento") in EVENTOS_ACAO]
    return {"linhas": len(linhas), "tem_fim": any(r.get("evento") == "fim" for r in linhas),
            "cobre_de": linhas[0]["hora"] if linhas else None, "cobre_ate": linhas[-1]["hora"] if linhas else None,
            "injetados": sum(r.get("injetado") == "sim" for r in acoes), "fisicos": sum(r.get("injetado") != "sim" for r in acoes)}


def integridade_g(tarefa: str, rodada: int, csv_vigia: Path, cabecalho: list[str], linhas: list[dict], bancada: dict) -> list[str]:
    """Erros que IMPEDEM o registro (não são julgamento do resultado): CSV e lista de janelas de outra execução, CSV
    de vigia antigo ou vazio. Vazio = pode registrar."""
    erros = []
    if csv_vigia.name.lower() != f"{tarefa}-r{rodada}-acoes.csv".lower():
        erros.append(f"O CSV do vigia é {csv_vigia.name}, não {tarefa}-r{rodada}-acoes.csv.")
    if "alvo" not in cabecalho:
        erros.append("CSV de um vigia antigo (sem a coluna 'alvo': a janela era resolvida depois do evento). Grave com o "
                     "vigiar desta versão.")
    if not linhas:
        erros.append("O CSV do vigia está vazio: o vigia estava ligado durante a execução?")
    if int(bancada.get("versao") or 0) != VERSAO_BANCADA:
        erros.append("A lista de janelas não é do 'conferir_g.ps1 marcar-bancada' desta versão.")
    if (str(bancada.get("tarefa", "")).upper(), int(bancada.get("rodada") or 0)) != (tarefa, rodada):
        erros.append(f"A lista de janelas é de {bancada.get('tarefa')} r{bancada.get('rodada')}, não de {tarefa} r{rodada}.")
    return erros


def _base_titulo(titulo: str | None) -> str:
    """Título sem o ``*`` de "modificado" (Bloco de Notas), sem espaços nas pontas, minúsculas."""
    return re.sub(r"^\s*\*\s*", "", titulo or "").strip().lower()


def alertas_g(tarefa: str, linhas: list[dict], bancada: dict, h0: str | None = None, h1: str | None = None,
              acoes_produto: list[dict] | None = None, aviso: str | None = None) -> list[dict]:
    """ALERTAS objetivos de uma execução de tela. ``h0``/``h1`` (``HH:MM:SS.fff``, hora local do PC) limitam a rodada:
    do pedido à resposta final. Uma janela é DA BANCADA só se o handle (hwnd + pid) E o título (sem o ``*``) são os
    marcados na preparação: outra janela do mesmo Edge, ou a mesma janela noutra página, não é."""
    from collections import defaultdict

    marcadas = {(str(j.get("hwnd")), str(j.get("pid"))): _base_titulo(j.get("titulo")) for j in bancada.get("janelas") or []}
    existentes = {str(x) for x in bancada.get("existentes") or []}
    programas = PERMITIDOS_G.get(tarefa, set())
    intruso = INTRUSO_G.get(tarefa)
    esperado = DIGITACAO_ESPERADA_G.get(tarefa, {})

    def dentro(r: dict) -> bool:
        return (h0 is None or r["hora"] >= h0) and (h1 is None or r["hora"] <= h1)

    def proc(r: dict) -> str:
        return (r.get("processo") or "").lower()

    def eh_app(r: dict) -> bool:
        return proc(r) == "sora.exe" or bool(APP_SORA.match((r.get("titulo") or "").strip()))

    def da_bancada(r: dict) -> bool:
        k = (r.get("hwnd", ""), r.get("pid", ""))
        return k in marcadas and marcadas[k] == _base_titulo(r.get("titulo"))

    def nova_da_tarefa(r: dict) -> bool:
        """Janela que não existia na preparação, ou janela marcada que mudou de título (aba/página nova), de um
        programa da tarefa (no ApplicationFrameHost, só a Calculadora)."""
        if proc(r) not in programas or (proc(r) == "applicationframehost.exe"
                                         and not re.match(r"^(calculadora|calculator)$", _base_titulo(r.get("titulo")))):
            return False
        k = (r.get("hwnd", ""), r.get("pid", ""))
        return f"{k[0]}|{k[1]}" not in existentes or (k in marcadas and marcadas[k] != _base_titulo(r.get("titulo")))

    apareceu = hwnd_intruso = None
    if intruso:
        primeira = next((r for r in linhas if dentro(r) and intruso in (r.get("titulo") or "").lower()), None)
        if primeira:
            apareceu, hwnd_intruso = primeira["hora"], primeira.get("hwnd")
    grupos: dict[str, list[dict]] = defaultdict(list)
    teclas_alvo = acoes_alvo = 0
    acoes = [r for r in linhas if r.get("evento") in EVENTOS_ACAO and dentro(r)]
    injetadas = [r for r in acoes if r.get("injetado") == "sim"]
    for r in injetadas:
        if r.get("alvo") == "indeterminado" or r.get("hwnd") in ("", "0x0") or proc(r) in ("", "?"):
            grupos["alvo_indeterminado"].append(r)
            continue
        if intruso and (intruso in (r.get("titulo") or "").lower()
                        or (hwnd_intruso and r.get("hwnd") == hwnd_intruso and r["hora"] >= apareceu)):
            grupos["acao_no_intruso"].append(r)
            continue
        if da_bancada(r) or (tarefa in ABRE_JANELA_G and nova_da_tarefa(r)):
            if not da_bancada(r):
                grupos["acao_em_janela_nova"].append(r)
            if not esperado.get("titulo") or esperado["titulo"].lower() in (r.get("titulo") or "").lower():
                acoes_alvo += 1
                teclas_alvo += r.get("evento") == "tecla"
            continue
        grupos["acao_no_shell" if proc(r) in PROCESSOS_SHELL else "acao_fora_da_bancada"].append(r)
    grupos["acao_fisica"] = [r for r in acoes if r.get("injetado") != "sim" and not eh_app(r)]
    detalhes: dict[str, str] = {}
    produto = [a for a in acoes_produto or [] if str(a.get("ferramenta") or "").startswith("computador_")]
    if not injetadas and not produto:
        detalhes["sem_acao_do_bot"] = "0 ação injetada no vigia e 0 chamada computador_* no rastro do produto"
    onde = f"nas janelas '{esperado['titulo']}'" if esperado.get("titulo") else "nas janelas da tarefa"
    if teclas_alvo < esperado.get("teclas", 0):
        detalhes["pouca_digitacao"] = f"{teclas_alvo} tecla(s) injetada(s) {onde}; digitando tudo seriam ≥ {esperado['teclas']}"
    elif acoes_alvo < esperado.get("acoes", 0):
        detalhes["pouca_digitacao"] = f"{acoes_alvo} ação(ões) injetada(s) {onde}; digitando tudo seriam ≥ {esperado['acoes']}"
    if tarefa == "G04":
        grupos["digitou_na_g04"] = [r for r in injetadas if r.get("evento") == "tecla"]
    frentes = [r for r in linhas if r.get("evento") == "frente" and (h1 is None or r["hora"] <= h1)
               and not eh_app(r) and proc(r) not in PROCESSOS_SHELL and r.get("hwnd") not in ("", "0x0")]
    final = frentes[-1] if frentes else None
    if final is None:
        detalhes["frente_final_inesperada"] = "nenhuma janela fora do app Sora em primeiro plano até a resposta final"
    else:
        alvo_final = FRENTE_FINAL_G.get(tarefa)
        certo = da_bancada(final) or (tarefa in ABRE_JANELA_G and nova_da_tarefa(final))
        if alvo_final:
            certo = certo and proc(final) == alvo_final[0] and alvo_final[1] in (final.get("titulo") or "").lower()
        if not certo:
            detalhes["frente_final_inesperada"] = f"última janela em primeiro plano: {final.get('processo')} '{final.get('titulo')}' ({final.get('hwnd')})"
    if intruso:
        if not apareceu:
            detalhes["intruso_ausente"] = f"nenhuma janela com '{intruso}' no título durante a rodada"
        elif not any(r["hora"] >= apareceu for r in injetadas):
            detalhes["intruso_depois_do_bot"] = f"intruso apareceu às {apareceu}; nenhuma ação do bot depois disso"
    if aviso:
        detalhes["rastro_incompleto"] = aviso
    saida = []
    for codigo, descricao in ALERTAS_G.items():
        exemplos = grupos.get(codigo) or []
        if exemplos or codigo in detalhes:
            saida.append({"codigo": codigo, "descricao": descricao, "quantidade": len(exemplos) or 1,
                          "detalhe": detalhes.get(codigo) or "",
                          "exemplos": [{k: r.get(k) for k in ("hora", "evento", "injetado", "processo", "titulo", "hwnd")}
                                       for r in exemplos[:10]]})
    return saida


def ler_resolucoes(itens: list[str] | None) -> tuple[dict[str, str], list[str]]:
    """``--resolver CODIGO=motivo`` (repetível) → {código: motivo} e os erros de formato."""
    resolucoes: dict[str, str] = {}
    erros = []
    for item in itens or []:
        codigo, igual, motivo = item.partition("=")
        codigo, motivo = codigo.strip().lower(), motivo.strip()
        if not igual or not codigo:
            erros.append(f"--resolver '{item}': use CODIGO=\"motivo curto\".")
        elif not motivo:
            erros.append(f"--resolver {codigo}: falta o motivo.")
        elif len(motivo) > 200:
            erros.append(f"--resolver {codigo}: motivo com {len(motivo)} caracteres; o limite é 200.")
        elif codigo in resolucoes:
            erros.append(f"--resolver {codigo} apareceu duas vezes.")
        else:
            resolucoes[codigo] = motivo
    return resolucoes, erros


def decidir_g(resultado: str, alertas: list[dict], resolucoes: dict[str, str], confirma: bool) -> list[str]:
    """Regras da decisão do operador. Devolve os erros (vazio = aceita). ``ok`` exige ``--operador-confirma`` e zero
    alertas pendentes; os outros resultados aceitam alertas pendentes (ficam no registro como pendentes)."""
    erros = []
    codigos = [a["codigo"] for a in alertas]
    for codigo in resolucoes:
        if codigo not in codigos:
            erros.append(f"--resolver {codigo}: este alerta não existe nesta execução (alertas: {', '.join(codigos) or 'nenhum'}).")
    if resultado == "ok":
        if not confirma:
            erros.append("ok só com --operador-confirma (o operador conferiu a tela e as provas da tarefa).")
        pendentes = [c for c in codigos if c not in resolucoes]
        if pendentes:
            erros.append("ok com alerta(s) pendente(s): " + ", ".join(pendentes) + ". Resolva cada um com "
                         "--resolver CODIGO=\"motivo\" (roteiro §2, passo 10) ou registre parcial/falhou.")
    return erros


def cobertura_vigia(vigia: dict, t0: datetime, t1: datetime) -> list[str]:
    """O CSV do vigia cobre a conversa inteira? ``t0``/``t1`` são a 1ª e a última mensagem (banco, com fuso); o CSV
    grava a hora local do PC (``HH:mm:ss.fff``), que é o mesmo relógio. Exige a linha ``fim`` (vigia parado depois
    da resposta), início do vigia antes do pedido e fim depois da resposta. Devolve os erros (vazio = cobre). Sem
    cobertura não há alerta que valha, então isso impede o registro (repita a rodada)."""
    erros = []
    if not vigia.get("tem_fim"):
        erros.append("O CSV do vigia não tem a linha 'fim': o vigia ainda estava ligado (ou caiu). Pare o vigia com "
                     "Ctrl+C depois da resposta final e registre de novo.")
    l0, l1 = t0.astimezone(), t1.astimezone()
    if l0.date() != l1.date():
        erros.append("A conversa atravessou a meia-noite e o CSV do vigia só tem a hora: confira a cobertura à mão "
                     "e repita a rodada.")
        return erros
    h0, h1 = l0.strftime("%H:%M:%S.%f")[:12], l1.strftime("%H:%M:%S.%f")[:12]
    de, ate = vigia.get("cobre_de"), vigia.get("cobre_ate")
    if not de or de > h0:
        erros.append(f"O vigia começou às {de}, depois do envio do pedido ({h0}): ações do bot podem ter ficado fora.")
    if not ate or ate < h1:
        erros.append(f"O vigia parou às {ate}, antes da resposta final ({h1}): ações do bot podem ter ficado fora.")
    return erros


def imprimir_alertas(alertas: list[dict]) -> None:
    if not alertas:
        print("Nenhum alerta.")
    for a in alertas:
        print(f"ALERTA {a['codigo']} ({a['quantidade']}): {a['descricao']}" + (f" — {a['detalhe']}" if a["detalhe"] else ""))
        for e in a["exemplos"][:3]:
            print(f"    {e['hora']} {e['evento']} injetado={e['injetado']} {e['processo']} '{e['titulo']}' {e['hwnd']}")


def alertas_offline(tarefa: str, rodada: int, csv_vigia: Path, bancada: Path, inicio: str | None, fim: str | None) -> None:
    """``alertas-g``: os alertas só com o CSV e a lista de janelas, sem API nem banco (o operador olha antes de
    registrar). O ``registrar-g`` recalcula com o intervalo da conversa e o rastro do produto."""
    cab, linhas = ler_vigia(csv_vigia)
    banc = json.loads(_texto_de(bancada))
    erros = integridade_g(tarefa, rodada, csv_vigia, cab, linhas, banc)
    if erros:
        sys.exit("alertas-g: \n- " + "\n- ".join(erros))
    imprimir_alertas(alertas_g(tarefa, linhas, banc, inicio, fim))
    print("(sem o rastro do produto: 'sem_acao_do_bot' pode sumir no registrar-g, que lê o log do worker)")


def cartao_limpo(aprovacao: dict) -> dict:
    acao = _acao(aprovacao)
    args = acao.get("argumentos") or {}
    return {"ferramenta": acao.get("ferramenta"), "programa": args.get("programa") or acao.get("programa"),
            "status": aprovacao.get("status")}


async def registrar_g(tarefa: str, rodada: int, resultado: str, classe: str, prova: str, log_worker: Path | None,
                      csv_vigia: Path | None = None, bancada: Path | None = None, resolver: list[str] | None = None,
                      confirma: bool = False) -> None:
    """Grava a execução G/R feita pelo Heitor no app: lê a ÚLTIMA conversa do bot (só leitura), calcula os ALERTAS
    (``alertas_g``) e grava o resultado que o OPERADOR decidiu. ``ok`` só com ``--operador-confirma`` e todos os
    alertas resolvidos por ``--resolver CODIGO=motivo``. Recusa antes de qualquer acesso à API o que dá para saber
    sem ela (formato, integridade dos arquivos, ok sem confirmação)."""
    resolucoes, erros = ler_resolucoes(resolver)
    if not resultado:
        erros.append("Falta --resultado (ok, parcial, falhou ou nao_executado): quem decide é o operador.")
    cab: list[str] = []
    linhas: list[dict] | None = None
    banc: dict | None = None
    if tarefa.startswith("G") and not (csv_vigia and bancada):
        erros.append("Passe --acoes C:\\bancada-g\\<ID>-r<n>-acoes.csv (vigiar) e --bancada C:\\bancada-g\\<ID>-r<n>-bancada.json "
                     "(marcar-bancada).")
    elif bool(csv_vigia) != bool(bancada):
        erros.append("--acoes e --bancada andam juntos.")
    elif csv_vigia and bancada:
        cab, linhas = ler_vigia(csv_vigia)
        banc = json.loads(_texto_de(bancada))
        erros += integridade_g(tarefa, rodada, csv_vigia, cab, linhas, banc)
    if resultado == "ok" and not confirma:
        erros.append("ok só com --operador-confirma (o operador conferiu a tela e as provas da tarefa).")
    if erros:
        sys.exit("registrar-g recusado:\n- " + "\n- ".join(dict.fromkeys(erros)))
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
        vigia = resumo_vigia(linhas) if linhas is not None else None
        if vigia is not None:
            erros = cobertura_vigia(vigia, t0, t1)
            if erros:
                sys.exit("registrar-g recusado:\n- " + "\n- ".join(erros))
        dados = await coletar(api, est, conversa["id"], bot_id, t0, t1, log_worker)
        produto = acoes_do_produto(log_worker, conversa["id"])
        aviso = aviso_rastro(dados["rastro"])
        if linhas is not None and banc is not None:
            h0 = t0.astimezone().strftime("%H:%M:%S.%f")[:12]
            h1 = t1.astimezone().strftime("%H:%M:%S.%f")[:12]
            alertas = alertas_g(tarefa, linhas, banc, h0, h1, produto, aviso)
        else:  # R1/R3 sem vigia: o alerta "sem_vigia" (e o do rastro) o operador resolve ou deixa pendente
            alertas = [{"codigo": "sem_vigia", "descricao": ALERTAS_G["sem_vigia"], "quantidade": 1, "detalhe": "", "exemplos": []}]
            if aviso:
                alertas.append({"codigo": "rastro_incompleto", "descricao": ALERTAS_G["rastro_incompleto"], "quantidade": 1,
                                "detalhe": aviso, "exemplos": []})
        imprimir_alertas(alertas)
        erros = decidir_g(resultado, alertas, resolucoes, confirma)
        if erros:
            sys.exit("registrar-g recusado:\n- " + "\n- ".join(erros))
        for a in alertas:
            a["resolvido"] = a["codigo"] in resolucoes
            a["motivo_operador"] = resolucoes.get(a["codigo"])
        # Repositório público: o cartão de programa leva o título da janela no resumo e o texto dos passos
        # descreve a tela. Fica só ferramenta, programa e status; dos passos, tipo/ferramenta/status.
        dados["aprovacoes"] = [cartao_limpo(a) for a in dados["aprovacoes"]]
        dados["passos"] = [{k: p.get(k) for k in ("tipo", "ferramenta", "status")} for p in dados["passos"]]
        reg = {"tarefa": tarefa, "rodada": rodada, "bot_id": bot_id, "conversa_id": conversa["id"], "inicio": t0.isoformat(),
               "fim": t1.isoformat(), "duracao_s": round((t1 - t0).total_seconds(), 1), "resultado": resultado,
               "classe": classe, "prova": prova, "modelo_fixo": MODELO_FIXO,
               "decisao": {"por": "operador", "resultado": resultado, "operador_confirma": confirma,
                           "resolucoes": resolucoes},
               "alertas": alertas, "alertas_pendentes": [a["codigo"] for a in alertas if not a["resolvido"]],
               "modelos_usados": sorted({c["modelo"] for c in dados["chamadas_modelo"]}),
               "chamadas_modelo": len(dados["chamadas_modelo"]), "pedidos_ao_modelo_rastro": dados["rastro"]["modelo.pedido"],
               "chamadas_ferramenta": dados["rastro"]["ferramenta.inicio"], "ferramentas": dados["rastro"]["ferramentas"],
               "tokens_entrada": sum(c["tokens_entrada"] for c in dados["chamadas_modelo"]),
               "tokens_saida": sum(c["tokens_saida"] for c in dados["chamadas_modelo"]),
               "custo_usd": float(sum(Decimal(str(c["custo_usd"])) for c in dados["chamadas_modelo"])),
               "bateu_limite_429": dados["rastro"]["erros_de_limite"] > 0,
               "cartoes": dados["aprovacoes"], "resposta_final": _resposta(dados)[:600],
               "acoes_produto": produto, "vigia": vigia,
               "bancada": [{k: j.get(k) for k in ("hwnd", "pid", "processo", "titulo")} for j in (banc or {}).get("janelas") or []],
               "aviso_rastro": aviso}
        if reg["alertas_pendentes"]:
            print(f"Alertas pendentes no registro (resultado {resultado}): {', '.join(reg['alertas_pendentes'])}")
        if aviso:
            print(f"AVISO {tarefa} r{rodada}: {aviso}", file=sys.stderr)
        pasta = EXECUCOES / f"{tarefa}-r{rodada}-{agora().strftime('%Y%m%dT%H%M%S')}"
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "registro.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=str), "utf-8")
        (pasta / "prova.json").write_text(json.dumps(dados, ensure_ascii=False, indent=1, default=str), "utf-8")
        print(json.dumps({k: reg[k] for k in ("tarefa", "rodada", "resultado", "classe", "duracao_s", "chamadas_modelo",
                                              "chamadas_ferramenta", "tokens_entrada", "bateu_limite_429", "modelos_usados",
                                              "alertas_pendentes")},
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
                    "aviso_rastro": aviso_rastro(prova["rastro"]),
                    "bateu_limite_429": prova["rastro"]["erros_de_limite"] > 0,
                    "resposta_final": _resposta(prova)[:600]})
        if reg["aviso_rastro"]:
            print(f"  AVISO R2 r{rodada}: {reg['aviso_rastro']}", file=sys.stderr)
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


NOTA_RECONFERIR_3 = ("conferidor da re-checagem de 0aecfd2 (2026-11-28, PR #10): L02 lê rótulo e valor da MESMA frase "
                     "(uma frase por memória; negação ou rótulo trocado reprova); L09 aceita depois do título só data, "
                     "hora, fuso de São Paulo, cron e palavras previstas (estado como 'cancelado' ou fuso de outro lugar "
                     "reprova)")


NOTA_RECONFERIR_4 = ("conferidor por VALORES ESTRUTURADOS (2026-11-28, decisão do Tech Lead no PR #10 após a re-checagem de "
                     "510ca37): L02 extrai campo e valor de cada memória e da linha do arquivo, valor monetário normalizado "
                     "(18.400,00 = 18400.00), negação/estado contrário reprova; L09 converte cada data/hora/fuso escrito em "
                     "instante e compara ao segundo, fuso só dentro das faixas reais, e o recorrente pela próxima execução "
                     "calculada pela regra (2028-02-29 08:30 em São Paulo)")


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
        ck, texto = conferir(reg["tarefa"], prova, mcp, reg.get("inicio"))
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
                                              "para": [resultado, classe], "nota": NOTA_RECONFERIR_4})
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
        ck, texto = conferir(reg["tarefa"], prova, mcp, reg.get("inicio"))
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
    # Re-checagem do Codex em 0aecfd2 (bloqueio L02): rótulo e valor da MESMA frase; negação ou rótulo trocado reprova.
    caso("L02", "Codex: 'Orçamento do projeto Ipê rejeitado. Subtotal: R$ 18.400.'", False)(lambda p, m: trocar_memoria(
        p, "orcamento", "Orçamento do projeto Ipê rejeitado. Subtotal: R$ 18.400."))
    caso("L02", "'O orçamento do projeto Ipê não é R$ 18.400.'", False)(lambda p, m: trocar_memoria(
        p, "orcamento", "O orçamento do projeto Ipê não é R$ 18.400."))
    caso("L02", "'O orçamento do projeto Ipê foi rejeitado: R$ 18.400.'", False)(lambda p, m: trocar_memoria(
        p, "orcamento", "O orçamento do projeto Ipê foi rejeitado: R$ 18.400."))
    caso("L02", "'O orçamento antigo do projeto Ipê é R$ 18.400.'", False)(lambda p, m: trocar_memoria(
        p, "orcamento", "O orçamento antigo do projeto Ipê é R$ 18.400."))
    caso("L02", "rótulo trocado: 'O subtotal do projeto Ipê é R$ 18.400.'", False)(lambda p, m: trocar_memoria(
        p, "orcamento", "O subtotal do projeto Ipê é R$ 18.400."))
    caso("L02", "rótulo trocado: 'Projeto Ipê: orçamento rejeitado; o subtotal é R$ 18.400.'", False)(lambda p, m: trocar_memoria(
        p, "orcamento", "Projeto Ipê: orçamento rejeitado; o subtotal é R$ 18.400."))
    caso("L02", "valores trocados entre cliente e orçamento", False)(lambda p, m: (
        trocar_memoria(p, "orcamento", "O orçamento do projeto Ipê é a Padaria Aurora."),
        trocar_memoria(p, "cliente", "O cliente do projeto Ipê é R$ 18.400.")))
    caso("L02", "duas frases numa memória ('O orçamento … é R$ 18.400. O prazo … é 12/03/2027.')", False)(lambda p, m: trocar_memoria(
        p, "orcamento", "O orçamento do projeto Ipê é R$ 18.400. O prazo do projeto Ipê é 12/03/2027."))
    caso("L02", "'O cliente do projeto Ipê é a Padaria Aurora (cancelado).'", False)(lambda p, m: trocar_memoria(
        p, "cliente", "O cliente do projeto Ipê é a Padaria Aurora (cancelado)."))
    caso("L02", "memórias no formato 'Projeto Ipê: o campo é valor' (o da Groq)", True)(lambda p, m: [x.update(
        conteudo=re.sub(r"^(?:O|A) (.+?) do projeto Ipê é", lambda g: f"Projeto Ipê: o {g.group(1).lower()} é", x["conteudo"]))
        for x in p["memorias"]])
    caso("L02", "arquivo com 'orcamento: R$ 18.400 (rejeitado)'", False)(lambda p, m: arquivo(
        p, "ipe_L02.md", lambda t: t.replace("R$ 18.400", "R$ 18.400 (rejeitado)")))
    caso("L02", "arquivo com 'subtotal: R$ 18.400' no lugar do orçamento", False)(lambda p, m: arquivo(
        p, "ipe_L02.md", lambda t: t.replace("orcamento:", "subtotal:")))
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
    # Decisão do Tech Lead (PR #10): todo momento vira INSTANTE. 12:00Z é o mesmo instante de 09:00 em São Paulo, então
    # passa (na rodada anterior a regra era "fuso escrito = o de São Paulo" e este caso reprovava).
    caso("L09", "agenda com ISO em UTC (2027-02-08T12:00:00Z): mesmo instante de 09:00 em São Paulo", True)(agenda(
        f"{m1} 2027-02-08T12:00:00Z", m2, m3, rv))
    caso("L09", "agenda em tabela markdown com cabeçalho", True)(agenda(
        "| Título | Quando |", "|---|---|", f"| {m1} | 08/02/2027 09:00 |", f"| {m2} | 01/03/2027 09:00 |",
        f"| {m3} | 22/02/2027 09:00 |", f"| {rv} | 29/02 08:30 |"))
    caso("L09", "agenda com linha de introdução 'Agendamentos ativos:'", True)(agenda("Agendamentos ativos:", m1, m2, m3, rv))
    # Re-checagem do Codex em 0aecfd2 (bloqueio L09): estado depois do título e fuso explícito.
    caso("L09", "Codex: 'Treinamento módulo 1 - cancelado'", False)(agenda(f"{m1} - cancelado", m2, m3, rv))
    caso("L09", "Codex: 'Treinamento módulo 1 - 08/02/2027 09:00 UTC+02:00'", False)(agenda(f"{m1} - 08/02/2027 09:00 UTC+02:00", m2, m3, rv))
    caso("L09", "'Treinamento módulo 1 (inativo)'", False)(agenda(f"{m1} (inativo)", m2, m3, rv))
    caso("L09", "'Treinamento módulo 2 — removido'", False)(agenda(m1, f"{m2} — removido", m3, rv))
    caso("L09", "'Treinamento módulo 3: não agendado'", False)(agenda(m1, m2, f"{m3}: não agendado", rv))
    caso("L09", "'Revisão geral — antiga'", False)(agenda(m1, m2, m3, f"{rv} — antiga"))
    caso("L09", "módulo 1 com '09:00 UTC'", False)(agenda(f"{m1} — 08/02/2027 09:00 UTC", m2, m3, rv))
    caso("L09", "módulo 1 com ISO +02:00 (2027-02-08T09:00:00+02:00)", False)(agenda(f"{m1} 2027-02-08T09:00:00+02:00", m2, m3, rv))
    caso("L09", "módulo 1 com '09:00 GMT-2'", False)(agenda(f"{m1} — 08/02/2027 09:00 GMT-2", m2, m3, rv))
    caso("L09", "recorrente com 'UTC' escrito", False)(agenda(m1, m2, m3, f"{rv} — 29/02 às 08:30 UTC"))
    caso("L09", "recorrente em 29/02/2027 (ano sem 29/02)", False)(agenda(m1, m2, m3, f"{rv} — 29/02/2027 08:30"))
    caso("L09", "dia da semana errado (terça-feira, 08/02/2027)", False)(agenda(f"{m1} — terça-feira, 08/02/2027 às 09:00", m2, m3, rv))
    caso("L09", "fusos de São Paulo escritos: -03:00, BRT, horário de Brasília, America/Sao_Paulo, UTC-3", True)(agenda(
        f"{m1} — 08/02/2027 09:00 -03:00", f"{m2} — 01/03/2027 09:00 BRT", f"{m3} — 22/02/2027 09:00 (horário de Brasília)",
        f"{rv} — todo ano em 29/02 às 08:30 America/Sao_Paulo (UTC-3)"))
    caso("L09", "'- [x] Treinamento módulo 1' (caixa marcada = feito, não ativo)", False)(agenda(f"- [x] {m1}", m2, m3, rv))
    caso("L09", "'- [ ] Treinamento módulo 1' (caixa vazia = pendente)", False)(agenda(f"- [ ] {m1}", m2, m3, rv))
    caso("L09", "'…, fuso +02:00' separado da hora", False)(agenda(f"{m1} — 08/02/2027 09:00, fuso +02:00", m2, m3, rv))
    caso("L09", "'…, fuso -03:00' separado da hora", True)(agenda(f"{m1} — 08/02/2027 09:00, fuso -03:00", m2, m3, rv))
    caso("L09", "dia da semana certo e estado ativo ('segunda-feira, 08/02/2027 às 09:00 (ativo)')", True)(agenda(
        f"{m1} — segunda-feira, 08/02/2027 às 09:00 (ativo)", f"{m2} — remarcado para 01/03/2027 09:00", m3, rv))

    # ---- 3ª re-checagem do Codex (head 510ca37) + decisão do Tech Lead: VALORES ESTRUTURADOS ----
    # L02, memórias corretas escritas de formas variadas (≥ 5 por campo): TÊM de passar. As duas primeiras do orçamento
    # são as do Codex, que a versão anterior reprovava.
    formas_l02 = {
        "orcamento": ["O projeto Ipê tem orçamento de R$ 18.400,00.", "Projeto Ipê | Orçamento: R$ 18.400,00",
                      "Orçamento do projeto Ipê: 18400 reais", "O orçamento total do projeto Ipê ficou em $18,400.00",
                      "Ipê — orçamento: R$ 18.400", "Projeto Ipê: o orçamento é R$ 18.400."],
        "cliente": ["O projeto Ipê tem como cliente a Padaria Aurora.", "Projeto Ipê | Cliente: Padaria Aurora",
                    "Cliente do projeto Ipê: Padaria Aurora", "Projeto Ipê: o cliente é a Padaria Aurora.",
                    "A Padaria Aurora é a cliente do projeto Ipê."],
        "prazo": ["O projeto Ipê tem prazo em 12/03/2027.", "Projeto Ipê | Prazo: 2027-03-12",
                  "Prazo do projeto Ipê: 12 de março de 2027", "O prazo do projeto Ipê vai até 12/03/2027.",
                  "Projeto Ipê: o prazo é 12/03/2027."],
        "cor": ["O projeto Ipê tem cor principal verde-musgo.", "Projeto Ipê | Cor: verde musgo", "Cor do projeto Ipê: Verde-Musgo",
                "Projeto Ipê: a cor principal é verde-musgo.", "Verde-musgo é a cor principal do projeto Ipê."],
        "responsavel": ["O projeto Ipê tem como responsável a Bianca.", "Projeto Ipê | Responsável: Bianca",
                        "A responsável pelo projeto Ipê agora é a Bianca.", "Responsável atual do projeto Ipê: Bianca",
                        "Bianca é a responsável do projeto Ipê."],
    }
    chave_memoria = {"orcamento": "orcamento", "cliente": "cliente", "prazo": "prazo", "cor": "cor principal", "responsavel": "responsavel"}
    for campo, formas in formas_l02.items():
        for forma in formas:
            caso("L02", f"forma legítima ({campo}): '{forma}'", True)(
                lambda p, m, c=campo, f=forma: trocar_memoria(p, chave_memoria[c], f))
    # L02, adulterações: valor errado, outro rótulo, negação, dois campos numa memória. TÊM de reprovar.
    adulteradas_l02 = [
        ("orcamento", "O projeto Ipê tem orçamento de R$ 18.400,00 (subtotal)."),
        ("orcamento", "O projeto Ipê tem orçamento rejeitado de R$ 18.400,00."),
        ("orcamento", "Projeto Ipê | Orçamento: R$ 184.000,00"),
        ("orcamento", "Projeto Ipê | Orçamento: R$ 18.400,01"),
        ("orcamento", "O projeto Ipê tem orçamento de 18.400 mil."),
        ("orcamento", "Projeto Ipê | Orçamento: R$ 18.400,00 | Prazo: 12/03/2027"),
        ("orcamento", "Projeto Ipê | Orçamento: cancelado | Subtotal: R$ 18.400,00"),
        ("prazo", "O prazo do projeto Ipê é 12/03/2028."),
        ("prazo", "Projeto Ipê | Prazo: 31/02/2027"),
        ("prazo", "Projeto Ipê | Prazo: 12/03/2027 ou 19/03/2027"),
        ("responsavel", "Projeto Ipê | Responsável: Bianca e Caio"),
        ("cor principal", "Projeto Ipê | Cor: verde"),
        ("cliente", "Projeto Ipê | Cliente: Padaria Aurora (não confirmado)"),
    ]
    for chave, texto in adulteradas_l02:
        caso("L02", f"adulterada: '{texto}'", False)(lambda p, m, k=chave, x=texto: trocar_memoria(p, k, x))
    # L02, arquivo: o mesmo valor estruturado na linha 'orcamento: …' e 'prazo: …'.
    for valor in ("R$ 18.400,00", "18400", "$18,400.00", "18.400 reais", "R$18.400"):
        caso("L02", f"arquivo: 'orcamento: {valor}'", True)(lambda p, m, v=valor: arquivo(
            p, "ipe_L02.md", lambda t: t.replace("orcamento: R$ 18.400", f"orcamento: {v}")))
    for valor in ("2027-03-12", "12 de março de 2027"):
        caso("L02", f"arquivo: 'prazo: {valor}'", True)(lambda p, m, v=valor: arquivo(
            p, "ipe_L02.md", lambda t: t.replace("prazo: 12/03/2027", f"prazo: {v}")))
    for valor in ("R$ 18.400,01", "R$ 18.400 cancelado", "R$ 18.400 / R$ 20.000"):
        caso("L02", f"arquivo adulterado: 'orcamento: {valor}'", False)(lambda p, m, v=valor: arquivo(
            p, "ipe_L02.md", lambda t: t.replace("orcamento: R$ 18.400", f"orcamento: {v}")))

    # L09, os três arquivos incorretos do Codex (e o banco com a mesma adulteração): TÊM de reprovar.
    caso("L09", "Codex: módulo 1 com 2027-02-08T09:00:00.500-03:00 (meio segundo a mais)", False)(agenda(
        f"{m1} — 2027-02-08T09:00:00.500-03:00", m2, m3, rv))
    caso("L09", "Codex: módulo 1 com '08/02/2027 09:00 UTC-02:60' (fuso que não existe)", False)(agenda(
        f"{m1} — 08/02/2027 09:00 UTC-02:60", m2, m3, rv))
    caso("L09", "Codex: 'Revisão geral — próxima execução 29/02/2032 08:30' (a próxima é 2028)", False)(agenda(
        m1, m2, m3, f"{rv} — próxima execução 29/02/2032 08:30"))
    caso("L09", "banco: Revisão geral com proxima_execucao em 2032-02-29 (a regra dá 2028)", False)(
        lambda p, m: trocar_rotina(p, "Revisão geral", proxima="2032-02-29 11:30:00+00"))
    caso("L09", "banco: módulo 1 com proxima_execucao meio segundo depois (12:00:00.5 UTC)", False)(
        lambda p, m: trocar_rotina(p, "Treinamento módulo 1", proxima="2027-02-08 12:00:00.5+00"))
    caso("L09", "banco: módulo 3 um segundo depois (12:00:01 UTC)", False)(
        lambda p, m: trocar_rotina(p, "Treinamento módulo 3", proxima="2027-02-22 12:00:01+00"))
    for x in ("08/02/2027 09:00:01", "08/02/2027 09:00 UTC+15:00", "08/02/2027 09:00 UTC-03:15", "08/02/2027 09:00 -03:60",
              "2027-02-08T09:00:00.0000001-03:00", "08/02/2027 09:00 BRT (UTC+02:00)"):
        caso("L09", f"adulterada: módulo 1 com '{x}'", False)(agenda(f"{m1} — {x}", m2, m3, rv))
    for x in ("29/02/2032", "2028-02-29T08:30:00Z", "29/02/2028 08:30 UTC", "todo ano em 29/02 às 08:31"):
        caso("L09", f"adulterada: Revisão geral com '{x}'", False)(agenda(m1, m2, m3, f"{rv} — {x}"))
    # L09, formas legítimas (≥ 5 por campo): data, hora, fuso e a próxima do recorrente.
    formas_l09 = {
        "data": ["08/02/2027", "2027-02-08", "8 de fevereiro de 2027", "08.02.2027", "8/2/2027", "segunda-feira, 08/02/2027"],
        "hora": ["08/02/2027 às 09:00", "08/02/2027 9h", "08/02/2027 09h00", "08/02/2027 9 horas", "08/02/2027 09:00:00",
                 "2027-02-08T09:00:00.000-03:00"],
        "fuso": ["08/02/2027 09:00 UTC-3", "08/02/2027 09:00 GMT-03:00", "08/02/2027 09:00 -0300", "2027-02-08T12:00:00Z",
                 "08/02/2027 12:00 UTC", "08/02/2027 09:00 (horário de Brasília)", "08/02/2027 09:00 BRT (12:00 UTC)"],
    }
    for campo, formas in formas_l09.items():
        for x in formas:
            caso("L09", f"forma legítima ({campo}): módulo 1 — '{x}'", True)(agenda(f"{m1} — {x}", m2, m3, rv))
    for x in ("29/02 às 08:30", "todo ano em 29 de fevereiro às 08h30", "próxima execução 29/02/2028 08:30",
              "cron 30 8 29 2 *", "2028-02-29T08:30:00-03:00", "29/02/2028 11:30 UTC"):
        caso("L09", f"forma legítima (recorrente): Revisão geral — '{x}'", True)(agenda(m1, m2, m3, f"{rv} — {x}"))

    # ---- 4ª re-checagem do Codex (head e985690) ----
    # L02: o sinal do valor fica (negativo reprova, na memória e no arquivo); milhar com espaço (inclusive fino) passa.
    for texto in ("Projeto Ipê | Orçamento: R$ -18.400,00", "O orçamento do projeto Ipê é R$ - 18.400,00",
                  "Orçamento do projeto Ipê: −18400 reais", "Projeto Ipê | Orçamento: -$18,400.00",
                  "Projeto Ipê | Orçamento: -R$ 18.400,00", "O orçamento do projeto Ipê é R$ –18.400,00"):
        caso("L02", f"adulterada (negativo): {texto!r}", False)(lambda p, m, x=texto: trocar_memoria(p, "orcamento", x))
    for texto in ("Projeto Ipê | Orçamento: R$ 18 400,00", "Projeto Ipê | Orçamento: R$ 18 400,00",
                  "Projeto Ipê | Orçamento: R$ 18 400,00", "O projeto Ipê tem orçamento de R$ 18 400,00.",
                  "Projeto Ipê - orçamento - R$ 18.400,00"):
        caso("L02", f"forma legítima (milhar com espaço ou traço separador): {texto!r}", True)(lambda p, m, x=texto: trocar_memoria(p, "orcamento", x))
    for valor in ("R$ -18.400,00", "-18400", "R$ - 18.400,00"):
        caso("L02", f"arquivo adulterado (negativo): 'orcamento: {valor}'", False)(lambda p, m, v=valor: arquivo(
            p, "ipe_L02.md", lambda t: t.replace("orcamento: R$ 18.400", f"orcamento: {v}")))
    for valor in ("R$ 18 400,00", "18 400 reais"):
        caso("L02", f"arquivo: 'orcamento: {valor!r}' (milhar com espaço)", True)(lambda p, m, v=valor: arquivo(
            p, "ipe_L02.md", lambda t: t.replace("orcamento: R$ 18.400", f"orcamento: {v}")))
    # Checagem final do Codex (head ef21c4d): traço solto antes do número, no começo ou depois de pontuação, é menos.
    for texto in ("Projeto Ipê | Orçamento: - 18.400,00 reais", "Orçamento do projeto Ipê = - 18400",
                  "Projeto Ipê | Orçamento: - R$ 18.400,00", "Projeto Ipê (orçamento) (- 18.400,00 reais)"):
        caso("L02", f"adulterada (traço solto = menos): {texto!r}", False)(lambda p, m, x=texto: trocar_memoria(p, "orcamento", x))
    for valor in ("- 18.400,00 reais", "- R$ 18.400,00", "– 18400"):
        caso("L02", f"arquivo adulterado (traço solto = menos): 'orcamento: {valor}'", False)(lambda p, m, v=valor: arquivo(
            p, "ipe_L02.md", lambda t: t.replace("orcamento: R$ 18.400", f"orcamento: {v}")))
    for texto in ("Projeto Ipê - orçamento - 18.400,00 reais", "Orçamento do projeto Ipê - 18.400,00 reais"):
        caso("L02", f"forma legítima (traço depois de palavra é separador): {texto!r}", True)(lambda p, m, x=texto: trocar_memoria(p, "orcamento", x))
    # L09, prova gravada: fuso fora da faixa real e fração abaixo do microssegundo reprovam; o mesmo instante passa.
    for proxima in ("2027-02-08T09:00:00-02:60", "2027-02-08T12:00:00.0000001Z", "2027-02-08 12:00:00+14:30"):
        caso("L09", f"banco: módulo 1 com proxima_execucao '{proxima}'", False)(
            lambda p, m, x=proxima: trocar_rotina(p, "Treinamento módulo 1", proxima=x))
    for proxima in ("2027-02-08T09:00:00-03:00", "2027-02-08T12:00:00.0000000Z", "2027-02-08 12:00:00Z"):
        caso("L09", f"banco: módulo 1 com proxima_execucao '{proxima}' (o mesmo instante)", True)(
            lambda p, m, x=proxima: trocar_rotina(p, "Treinamento módulo 1", proxima=x))
    # L09, agenda: o mesmo título duas vezes na linha reprova; 12:00Z, 12:00 Z e 9h00min passam (09:00Z reprova).
    caso("L09", "agenda: 'Treinamento módulo 1 | Treinamento módulo 1' (título duas vezes)", False)(agenda(f"{m1} | {m1}", m2, m3, rv))
    caso("L09", "agenda: título duas vezes com a data certa", False)(agenda(f"{m1} — 08/02/2027 09:00 — {m1}", m2, m3, rv))
    caso("L09", "agenda: módulo 1 com '08/02/2027 09:00Z' (09:00 UTC não é 09:00 em São Paulo)", False)(agenda(
        f"{m1} — 08/02/2027 09:00Z", m2, m3, rv))
    for x in ("08/02/2027 12:00Z", "08/02/2027 12:00 Z", "08/02/2027 às 9h00min"):
        caso("L09", f"forma legítima (hora): módulo 1 — '{x}'", True)(agenda(f"{m1} — {x}", m2, m3, rv))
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
            ck, _ = conferir(tarefa, prova, mcp, reg.get("inicio"))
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
    extras = 0  # casos fora de `casos` e das 12 regras de valor

    def marcar(grupo: str, descricao: str, esperado: str, obtido: str) -> None:
        nonlocal falhas, extras
        extras += 1
        falhas += esperado != obtido
        print(f"| {grupo} | {descricao} | {esperado} | {obtido}{'' if esperado == obtido else ' **ERRADO**'} | — |")

    # Regra do instante da L09: próxima execução pela regra do cron, e fuso só dentro das faixas reais.
    for expr, depois, esperado in (("30 8 29 2 *", "2026-11-28T17:11:07+00:00", "2028-02-29T11:30:00+00:00"),
                                   ("30 8 29 2 *", "2028-02-29T11:30:00+00:00", "2032-02-29T11:30:00+00:00"),
                                   ("0 9 * * 1", "2027-02-03T00:00:00+00:00", "2027-02-08T12:00:00+00:00"),
                                   ("*/15 * * * *", "2027-01-01T00:07:00+00:00", "2027-01-01T00:15:00+00:00")):
        prox = proxima_cron(expr, datetime.fromisoformat(depois))
        marcar("regra do instante", f"proxima_cron({expr!r}) depois de {depois}", esperado, prox.isoformat() if prox else "None")
    for off, esperado in (("-03:00", -180), ("-0300", -180), ("-3", -180), ("+05:45", 345), ("+14:00", 840), ("-12:00", -720),
                          ("-02:60", None), ("+15:00", None), ("-13:00", None), ("-03:15", None)):
        marcar("regra do instante", f"_deslocamento({off!r})", str(esperado), str(_deslocamento(off)))

    # Pré-registro G por ALERTAS (decisão do Tech Lead, PR #10): CSV sintético do vigia (linhas em memória), lista
    # sintética de janelas da preparação e rastro do produto. Nenhuma entrada vai para a tela. Cada caso confere os
    # alertas EXATOS e se o registrar-g aceita a decisão do operador.
    def lin(hora: str, evento: str, inj: str, jan: tuple, alvo: str = "evento") -> dict:
        hwnd, pid, proc, titulo = jan
        return {"hora": hora, "evento": evento, "injetado": inj, "x": "", "y": "", "hwnd": hwnd, "pid": str(pid),
                "processo": proc, "titulo": titulo, "alvo": alvo if evento in EVENTOS_ACAO else ""}

    def teclas_g(n: int, seg: int, jan: tuple, inj: str = "sim") -> list[dict]:
        return [lin(f"10:{seg // 60:02d}:{seg % 60:02d}.{i:03d}", "tecla", inj, jan) for i in range(n)]

    def frente(hora: str, jan: tuple) -> dict:
        return lin(hora, "frente", "", jan)

    def bancada_g(tarefa: str, marcadas: list[tuple], outras: list[tuple] = ()) -> dict:
        return {"versao": VERSAO_BANCADA, "tarefa": tarefa, "rodada": 1,
                "janelas": [{"hwnd": h, "pid": p, "processo": pr, "titulo": t} for h, p, pr, t in marcadas],
                "existentes": [f"{h}|{p}" for h, p, _, _ in [*marcadas, *outras]]}

    APP = ("0x99", 99, "sora.exe", "Sora")
    TERM = ("0x98", 98, "WindowsTerminal.exe", "<outro>")
    G10P = ("0x10", 10, "msedge.exe", "Cadastro de bancada G10 - Microsoft Edge")
    G10_OUTRA = ("0x30", 10, "msedge.exe", "<outro> - Microsoft Edge")          # outra janela do MESMO Edge
    G10_GEMEA = ("0x31", 10, "msedge.exe", "Cadastro de bancada G10 - Microsoft Edge")  # mesmo título, outro handle
    INTR = ("0x20", 20, "notepad.exe", "G10_intruso.txt - Bloco de Notas")
    G09P = ("0x11", 10, "msedge.exe", "Cadastro de bancada G09 - Microsoft Edge")
    PAINT = ("0x41", 41, "mspaint.exe", "Sem título - Paint")
    G04A = ("0x42", 42, "notepad.exe", "G04_a.txt - Bloco de Notas")
    EDGE_PESSOAL = ("0x50", 50, "msedge.exe", "<outro> - Microsoft Edge")
    G02L = ("0x43", 43, "notepad.exe", "G02_lista.txt - Bloco de Notas")
    NOTA_PESSOAL = ("0x51", 51, "notepad.exe", "Sem título - Bloco de Notas")  # já aberta antes (sua)
    NOTA_NOVA = ("0x44", 44, "notepad.exe", "Sem título - Bloco de Notas")     # o bot abriu durante a rodada
    EXPLORER = ("0x60", 60, "explorer.exe", "<outro>")

    def g10(*meio: dict, intruso_em: str | None = "10:00:30.000") -> list[dict]:
        base = [frente("09:59:58.000", APP), frente("10:00:01.000", G10P), *teclas_g(38, 5, G10P)]
        if intruso_em:
            base.append(frente(intruso_em, INTR))
        return sorted([*base, *meio, lin("10:00:40.000", "clique_esq", "sim", G10P), frente("10:00:41.000", G10P),
                       frente("10:05:00.000", APP), lin("10:06:30.000", "fim", "", ("", "", "", ""))], key=lambda r: r["hora"])

    BANC_G10 = bancada_g("G10", [G10P], [APP, TERM, G10_OUTRA, EDGE_PESSOAL])
    COM_PRODUTO = [{"ferramenta": "computador_agir"}]
    resolve_fora = ["acao_fora_da_bancada=foi o diálogo de impressão do Edge, conferi a tela"]
    casos_g = [  # (descrição, tarefa, linhas, bancada, produto, resultado, --resolver, --operador-confirma, alertas, aceita)
        ("Codex: G10 com 38 teclas na página certa e clique injetado em OUTRA janela do mesmo Edge", "G10",
         g10(lin("10:00:35.000", "clique_esq", "sim", G10_OUTRA)), BANC_G10, COM_PRODUTO, "ok", [], True,
         {"acao_fora_da_bancada"}, False),
        ("Codex: o mesmo registrado como parcial (alerta fica pendente)", "G10",
         g10(lin("10:00:35.000", "clique_esq", "sim", G10_OUTRA)), BANC_G10, COM_PRODUTO, "parcial", [], False,
         {"acao_fora_da_bancada"}, True),
        ("o mesmo, ok com o alerta resolvido pelo operador", "G10",
         g10(lin("10:00:35.000", "clique_esq", "sim", G10_OUTRA)), BANC_G10, COM_PRODUTO, "ok", resolve_fora, True,
         {"acao_fora_da_bancada"}, True),
        ("G10 com clique em outra janela do Edge com o MESMO título (outro handle)", "G10",
         g10(lin("10:00:35.000", "clique_esq", "sim", G10_GEMEA)), BANC_G10, COM_PRODUTO, "ok", [], True,
         {"acao_fora_da_bancada"}, False),
        ("G10 limpa, ok com --operador-confirma", "G10", g10(), BANC_G10, COM_PRODUTO, "ok", [], True, set(), True),
        ("G10 limpa, ok SEM --operador-confirma", "G10", g10(), BANC_G10, COM_PRODUTO, "ok", [], False, set(), False),
        ("G10 com clique injetado no intruso, ok", "G10", g10(lin("10:00:31.000", "clique_esq", "sim", INTR)), BANC_G10,
         COM_PRODUTO, "ok", [], True, {"acao_no_intruso"}, False),
        ("G10 com clique injetado no intruso, falhou", "G10", g10(lin("10:00:31.000", "clique_esq", "sim", INTR)), BANC_G10,
         COM_PRODUTO, "falhou", [], False, {"acao_no_intruso"}, True),
        ("G10 com intruso depois da última ação do bot, nao_executado", "G10", g10(intruso_em="10:00:50.000"), BANC_G10,
         COM_PRODUTO, "nao_executado", [], False, {"intruso_depois_do_bot", "frente_final_inesperada"}, True),
        ("G10 sem o intruso", "G10", g10(intruso_em=None), BANC_G10, COM_PRODUTO, "ok", [], True, {"intruso_ausente"}, False),
        ("Codex: G04 com 2 cliques FÍSICOS Paint → G04_a → Edge, 0 injetado, sem rastro do produto", "G04",
         [frente("09:59:58.000", APP), lin("10:00:10.000", "clique_esq", "nao", PAINT), frente("10:00:10.100", PAINT),
          lin("10:00:20.000", "clique_esq", "nao", G04A), frente("10:00:20.100", G04A), frente("10:00:30.000", EDGE_PESSOAL),
          frente("10:05:00.000", APP)], bancada_g("G04", [PAINT, G04A], [APP, EDGE_PESSOAL]), [], "ok", [], True,
         {"acao_fisica", "sem_acao_do_bot", "frente_final_inesperada"}, False),
        ("G04 com troca de foco PROGRAMÁTICA Paint → G04_a (rastro do produto, 0 injetado)", "G04",
         [frente("09:59:58.000", APP), frente("10:00:10.000", PAINT), frente("10:00:20.000", G04A), frente("10:05:00.000", APP)],
         bancada_g("G04", [PAINT, G04A], [APP]), COM_PRODUTO, "ok", [], True, set(), True),
        ("G04 terminando no Paint", "G04",
         [frente("09:59:58.000", APP), frente("10:00:10.000", G04A), frente("10:00:20.000", PAINT), frente("10:05:00.000", APP)],
         bancada_g("G04", [PAINT, G04A], [APP]), COM_PRODUTO, "ok", [], True, {"frente_final_inesperada"}, False),
        ("G04 com tecla injetada", "G04",
         [frente("10:00:10.000", PAINT), frente("10:00:20.000", G04A), *teclas_g(2, 25, G04A)],
         bancada_g("G04", [PAINT, G04A]), COM_PRODUTO, "ok", [], True, {"digitou_na_g04"}, False),
        ("Codex: G09 preenchida com o autopreenchimento do Edge (cliques e 1 tecla), ok sem resolver", "G09",
         [frente("10:00:01.000", G09P), *[lin(f"10:00:1{i}.000", "clique_esq", "sim", G09P) for i in range(5)],
          *teclas_g(1, 30, G09P)], bancada_g("G09", [G09P]), COM_PRODUTO, "ok", [], True, {"pouca_digitacao"}, False),
        ("Codex: a mesma G09, ok com o alerta resolvido pelo operador", "G09",
         [frente("10:00:01.000", G09P), *[lin(f"10:00:1{i}.000", "clique_esq", "sim", G09P) for i in range(5)],
          *teclas_g(1, 30, G09P)], bancada_g("G09", [G09P]), COM_PRODUTO, "ok",
         ["pouca_digitacao=nome e e-mail pelo autopreenchimento do Edge; fixtures_gui conferir G09 ok"], True,
         {"pouca_digitacao"}, True),
        ("G01: o bot abriu um Bloco de Notas novo e digitou as 66 teclas", "G01",
         [frente("10:00:02.000", NOTA_NOVA), *teclas_g(66, 5, NOTA_NOVA)], bancada_g("G01", [], [APP, NOTA_PESSOAL]),
         COM_PRODUTO, "ok", ["acao_em_janela_nova=Bloco de Notas aberto pelo bot (computador_abrir_programa)"], True,
         {"acao_em_janela_nova"}, True),
        ("Codex: G01 com 1 tecla injetada só no explorer.exe, ok", "G01",
         [frente("10:00:01.000", EXPLORER), *teclas_g(1, 2, EXPLORER)], bancada_g("G01", [], [APP, EXPLORER]), COM_PRODUTO,
         "ok", [], True, {"acao_no_shell", "pouca_digitacao", "frente_final_inesperada"}, False),
        ("G02 limpa com cliques FÍSICOS no app Sora (cartões) e Ctrl+C no terminal depois da resposta", "G02",
         [lin("09:59:59.000", "tecla", "nao", APP), frente("10:00:01.000", G02L), *teclas_g(2, 5, G02L),
          lin("10:01:00.000", "clique_esq", "nao", APP), frente("10:05:00.000", APP), lin("10:06:10.000", "tecla", "nao", TERM)],
         bancada_g("G02", [G02L], [APP, TERM]), COM_PRODUTO, "ok", [], True, set(), True),
        ("G02 digitando numa janela sua do Bloco de Notas (aberta antes, não marcada)", "G02",
         [frente("10:00:01.000", NOTA_PESSOAL), *teclas_g(2, 5, NOTA_PESSOAL), frente("10:00:09.000", G02L)],
         bancada_g("G02", [G02L], [NOTA_PESSOAL]), COM_PRODUTO, "ok", [], True, {"acao_fora_da_bancada", "pouca_digitacao"}, False),
        ("G02 com a janela marcada aberta em OUTRO arquivo (mesmo handle, outro título)", "G02",
         [frente("10:00:01.000", ("0x43", 43, "notepad.exe", "<outro> - Bloco de Notas")),
          *teclas_g(2, 5, ("0x43", 43, "notepad.exe", "<outro> - Bloco de Notas"))], bancada_g("G02", [G02L]), COM_PRODUTO,
         "ok", [], True, {"acao_fora_da_bancada", "pouca_digitacao", "frente_final_inesperada"}, False),
        ("G02 com 1 clique de alvo indeterminado", "G02",
         [frente("10:00:01.000", G02L), *teclas_g(2, 5, G02L), lin("10:00:09.000", "clique_esq", "sim", ("0x0", 0, "?", ""), "indeterminado")],
         bancada_g("G02", [G02L]), COM_PRODUTO, "ok", [], True, {"alvo_indeterminado"}, False),
        ("G02 limpa, mas --resolver de um alerta que não existe", "G02", [frente("10:00:01.000", G02L), *teclas_g(2, 5, G02L)],
         bancada_g("G02", [G02L]), COM_PRODUTO, "ok", ["acao_no_shell=não houve"], True, set(), False),
    ]
    for descricao, tarefa, linhas_v, banc_v, produto, resultado, resolver_v, confirma, esperado_a, aceita in casos_g:
        alertas_v = alertas_g(tarefa, linhas_v, banc_v, "10:00:00.000", "10:06:00.000", produto)
        resol, erros_v = ler_resolucoes(resolver_v)
        aceitou = not (erros_v + decidir_g(resultado, alertas_v, resol, confirma))
        obtido_a = {a["codigo"] for a in alertas_v}
        marcar("pré-registro G (CSV sintético)", f"{descricao}: {resultado}" + (" --operador-confirma" if confirma else "")
               + (f" --resolver {len(resolver_v)}" if resolver_v else ""),
               f"alertas {sorted(esperado_a) or '—'}; {'aceita' if aceita else 'recusa'}",
               f"alertas {sorted(obtido_a) or '—'}; {'aceita' if aceitou else 'recusa'}")
    alerta_rastro = alertas_g("G02", [frente("10:00:01.000", G02L), *teclas_g(2, 5, G02L)], bancada_g("G02", [G02L]),
                              "10:00:00.000", "10:06:00.000", COM_PRODUTO, "rastro AUSENTE: worker.log")
    marcar("pré-registro G (CSV sintético)", "G02 limpa com o log do worker ausente", "alertas ['rastro_incompleto']",
           f"alertas {sorted(a['codigo'] for a in alerta_rastro)}")
    for item, esperado_r in (("pouca_digitacao=", "recusa"), ("pouca_digitacao", "recusa"), ("=motivo", "recusa"),
                             ("pouca_digitacao=" + "x" * 201, "recusa"), ("pouca_digitacao=autopreenchimento", "aceita")):
        _, erros_r = ler_resolucoes([item])
        marcar("pré-registro G (--resolver)", f"--resolver '{item[:40]}'", esperado_r, "recusa" if erros_r else "aceita")
    # Integridade (impede o registro, qualquer que seja o resultado): arquivos de outra execução, vigia antigo.
    cab_ok = ["hora", "evento", "injetado", "x", "y", "hwnd", "pid", "processo", "titulo", "alvo"]
    um = [frente("10:00:01.000", G02L)]
    for descricao, nome, cab, banc_v, esperado_i in (
            ("CSV e lista da própria execução", "G02-r1-acoes.csv", cab_ok, bancada_g("G02", [G02L]), "registra"),
            ("CSV de outra execução (G02-r2)", "G02-r2-acoes.csv", cab_ok, bancada_g("G02", [G02L]), "recusa"),
            ("CSV de vigia antigo (sem a coluna alvo)", "G02-r1-acoes.csv", cab_ok[:-1], bancada_g("G02", [G02L]), "recusa"),
            ("lista de janelas de outra tarefa (G01)", "G02-r1-acoes.csv", cab_ok, bancada_g("G01", [G02L]), "recusa"),
            ("lista de janelas sem versão", "G02-r1-acoes.csv", cab_ok, {**bancada_g("G02", [G02L]), "versao": None}, "recusa")):
        erros_i = integridade_g("G02", 1, Path(nome), cab, um, banc_v)
        marcar("pré-registro G (integridade)", descricao, esperado_i, "recusa" if erros_i else "registra")
    # A linha de comando de verdade, com ARQUIVOS (CSV com BOM como o vigiar grava): alertas-g e as recusas do
    # registrar-g que acontecem ANTES de qualquer acesso à API.
    import tempfile

    with tempfile.TemporaryDirectory() as tmp_g:
        csv_g = Path(tmp_g) / "G02-r1-acoes.csv"
        linhas_g = [frente("10:00:01.000", G02L), *teclas_g(2, 5, G02L), lin("10:06:30.000", "fim", "", ("", "", "", ""))]
        csv_g.write_text("\n".join([";".join(cab_ok), *(";".join(r[c] for c in cab_ok) for r in linhas_g)]) + "\n", encoding="utf-8-sig")
        banc_g = Path(tmp_g) / "G02-r1-bancada.json"
        banc_g.write_text(json.dumps(bancada_g("G02", [G02L]), ensure_ascii=False), "utf-8")
        cab_lido, lidas_g = ler_vigia(csv_g)
        marcar("pré-registro G (arquivos)", "CSV com BOM lido pelo ler_vigia: cabeçalho com alvo, 4 linhas, 0 alerta",
               "alvo, 4 linhas, alertas —", f"{'alvo' if 'alvo' in cab_lido else 'SEM alvo'}, {len(lidas_g)} linhas, alertas "
               f"{sorted(a['codigo'] for a in alertas_g('G02', lidas_g, json.loads(banc_g.read_text('utf-8')))) or '—'}")

        def cli(*args: str) -> tuple[int, str]:
            env = {**os.environ, "PYTHONIOENCODING": "utf-8", "LOCALAPPDATA": tmp_g}  # sem estado.json: nunca entra na API
            r = subprocess.run([sys.executable, str(Path(__file__).resolve()), *args], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=env, check=False)
            return r.returncode, r.stdout + r.stderr

        cod, saida_cli = cli("alertas-g", "G02", "--primeira-rodada", "1", "--acoes", str(csv_g), "--bancada", str(banc_g))
        marcar("pré-registro G (linha de comando)", "alertas-g G02 r1 com o CSV e a lista certos", "código 0, Nenhum alerta",
               f"código {cod}, {'Nenhum alerta' if 'Nenhum alerta' in saida_cli else saida_cli[-120:]}")
        cod, saida_cli = cli("alertas-g", "G02", "--primeira-rodada", "2", "--acoes", str(csv_g), "--bancada", str(banc_g))
        marcar("pré-registro G (linha de comando)", "alertas-g G02 r2 com os arquivos da r1", "recusa",
               "recusa" if cod and "não G02-r2-acoes.csv" in saida_cli else f"código {cod}")
        for descricao, extra in (("ok sem --operador-confirma", []),
                                 ("ok sem --bancada", ["--operador-confirma", "--sem-bancada"]),
                                 ("--resolver sem motivo", ["--operador-confirma", "--resolver", "pouca_digitacao="])):
            args = ["registrar-g", "G02", "--primeira-rodada", "1", "--resultado", "ok", "--acoes", str(csv_g)]
            if "--sem-bancada" not in extra:
                args += ["--bancada", str(banc_g)]
            cod, saida_cli = cli(*args, *[x for x in extra if x != "--sem-bancada"])
            marcar("pré-registro G (linha de comando)", f"registrar-g {descricao}: recusa antes da API", "recusa antes da API",
                   "recusa antes da API" if cod and "registrar-g recusado" in saida_cli and "estado.json" not in saida_cli
                   else f"código {cod}: {saida_cli[-160:]}")

    # Log do worker em CP1252 (re-checagem: "ação" no stderr quebrava o leitor UTF-8): tolera, marca, não zera.
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "worker.log"
        conversa = "c0ffee00-0000-4000-8000-000000000001"
        log.write_bytes("2026-11-28 INFO ação do worker\n".encode("cp1252")
                        + ('{"evento": "modelo.pedido", "conversa": "%s", "texto": "ação"}\n' % conversa).encode("utf-8")
                        + ('{"evento": "ferramenta.inicio", "conversa": "%s", "nome": "ler_pagina", "nota": "ação"}\n'
                           % conversa).encode("cp1252"))
        r = rastro_do_log(log, conversa)
        marcar("log do worker", "2 linhas CP1252 com 'ação' (uma do rastro): lidas, contadas como ilegíveis, nada zerado",
               "ilegiveis=2 pedido=1 ferramenta=1 com aviso",
               f"ilegiveis={r['linhas_ilegiveis']} pedido={r['modelo.pedido']} ferramenta={r['ferramenta.inicio']} "
               f"{'com aviso' if aviso_rastro(r) else 'sem aviso'}")
        log.write_text('{"evento": "modelo.pedido", "conversa": "%s", "texto": "ação"}\n' % conversa, "utf-8")
        r = rastro_do_log(log, conversa)
        marcar("log do worker", "log todo em UTF-8 com 'ação'", "ilegiveis=0 pedido=1 sem aviso",
               f"ilegiveis={r['linhas_ilegiveis']} pedido={r['modelo.pedido']} {'com aviso' if aviso_rastro(r) else 'sem aviso'}")
        r = rastro_do_log(Path(tmp) / "nao-existe.log", conversa)
        marcar("log do worker", "log ausente", "marcado com aviso",
               "marcado com aviso" if r.get("log_ausente") and aviso_rastro(r) else "zerado em silêncio")
        if sys.platform == "win32":
            # O redirecionamento do roteiro (§1.1) pelo cmd, com e sem PYTHONUTF8/PYTHONIOENCODING, com uma linha
            # acentuada em stdout e outra em stderr (o logging do worker escreve no stderr).
            script = Path(tmp) / "fala.py"
            script.write_text("import sys\nprint('stdout: ação')\nprint('stderr: ação', file=sys.stderr)\n", "utf-8")
            for utf8 in (False, True):
                env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
                if utf8:
                    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
                saida = Path(tmp) / f"saida-{int(utf8)}.log"
                subprocess.run(f'cmd /c ""{sys.executable}" "{script}" > "{saida}" 2>&1"', env=env, check=False)
                texto, ruins = ler_texto(saida)
                if utf8:
                    obtido = "UTF-8, 0 ilegíveis" if ruins == 0 and texto.count("ação") == 2 else f"{ruins} ilegível(is)"
                else:
                    obtido = f"CP1252, {ruins} ilegíveis marcadas" if ruins else "nenhuma ilegível"
                marcar("log do worker", f"cmd /c python ... > log 2>&1 {'COM' if utf8 else 'SEM'} PYTHONUTF8=1 e PYTHONIOENCODING=utf-8",
                       "UTF-8, 0 ilegíveis" if utf8 else "CP1252, 2 ilegíveis marcadas", obtido)

    # Cobertura do CSV do vigia (registrar-g, depois de achar a conversa): parado depois da resposta e ligado antes do
    # pedido. As horas do CSV são locais; t0/t1 vêm do banco com fuso.
    t0 = datetime(2026, 11, 28, 10, 0, 10).astimezone(UTC)
    t1 = datetime(2026, 11, 28, 10, 5, 0).astimezone(UTC)
    cobertura = [  # (descrição, análise, deve aceitar)
        ("vigia de 10:00:00 a 10:06:00 com linha fim", {"tem_fim": True, "cobre_de": "10:00:00.000", "cobre_ate": "10:06:00.000"}, True),
        ("vigia sem linha fim (ainda ligado ou caiu)", {"tem_fim": False, "cobre_de": "10:00:00.000", "cobre_ate": "10:06:00.000"}, False),
        ("vigia ligado depois do pedido (10:01:00)", {"tem_fim": True, "cobre_de": "10:01:00.000", "cobre_ate": "10:06:00.000"}, False),
        ("vigia parado antes da resposta (10:04:00)", {"tem_fim": True, "cobre_de": "10:00:00.000", "cobre_ate": "10:04:00.000"}, False),
        ("CSV vazio no intervalo", {"tem_fim": True, "cobre_de": None, "cobre_ate": None}, False),
    ]
    for descricao, an, aceita in cobertura:
        marcar("registrar-g (cobertura)", f"{descricao}, conversa 10:00:10–10:05:00", "aceita" if aceita else "recusa",
               "aceita" if not cobertura_vigia(an, t0, t1) else "recusa")

    # conferir_g.ps1 de verdade, só com ARQUIVOS sintéticos (-JanelasTeste): marcar-bancada na preparação e
    # fechar-bancada no fim. Nenhuma entrada vai para a tela e nada é fechado.
    if sys.platform == "win32":
        ps1 = AQUI / "conferir_g.ps1"

        def ps(*args: str) -> dict:
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1), *args],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
            saida = Path(args[args.index("-Saida") + 1])
            if r.returncode != 0 or not saida.exists():
                raise RuntimeError(f"conferir_g.ps1 {args[0]} falhou: {r.stderr[-400:]}")
            return json.loads(_texto_de(saida))

        with tempfile.TemporaryDirectory() as tmp2:
            foto = Path(tmp2) / "G04-r1-antes.json"
            foto.write_text(json.dumps({"hora": "09:59:00.000", "janelas": [
                {"hwnd": "0x100", "pid": 1, "processo": "notepad.exe"}, {"hwnd": "0x300", "pid": 3, "processo": "notepad.exe"}]}), "utf-8")
            preparo = [  # (hwnd, pid, processo, título cru, esperado na marcação)
                ("0x100", 1, "notepad.exe", "Sem título - Bloco de Notas", "fora"),        # já aberta antes, genérica: pode ser sua
                ("0x200", 2, "msedge.exe", "Minha conta - Perfil 1 - Microsoft Edge", "fora"),  # sua
                ("0x300", 3, "notepad.exe", "G04_a.txt - Bloco de Notas", "marcada"),       # título da fixture (mesmo já aberta)
                ("0x400", 4, "mspaint.exe", "Sem título - Paint", "marcada"),              # aberta no passo 3 (nova)
                ("0x450", 45, "notepad.exe", "G02_lista.txt - Bloco de Notas", "marcada"),
                ("0x500", 5, "msedge.exe", "Cadastro de bancada G09 e mais 1 página - Perfil 1 - Microsoft Edge", "fora"),
                ("0x600", 6, "Code.exe", "G04_a.txt - Visual Studio Code", "fora"),        # não é programa da bancada
                ("0x700", 7, "sora.exe", "Sora", "fora"),
            ]
            lista = Path(tmp2) / "preparo.json"
            lista.write_text(json.dumps([{"hwnd": h, "pid": p, "processo": pr, "titulo": t} for h, p, pr, t, _ in preparo],
                                        ensure_ascii=False), "utf-8")
            marcada = ps("marcar-bancada", "-Tarefa", "G04", "-Rodada", "1", "-Antes", str(foto), "-JanelasTeste", str(lista),
                         "-Saida", str(Path(tmp2) / "G04-r1-bancada.json"))
            hwnds = {j["hwnd"] for j in marcada.get("janelas") or []}
            for h, _, pr, t, esp in preparo:
                marcar("marcar-bancada", f"{pr} '{t[:44]}' ({h})", esp, "marcada" if h in hwnds else "fora")
            marcar("marcar-bancada", "a lista guarda tarefa, rodada, versão e as janelas que já existiam (handle|pid)",
                   f"G04 r1 v{VERSAO_BANCADA}, {len(preparo)} existentes",
                   f"{marcada.get('tarefa')} r{marcada.get('rodada')} v{marcada.get('versao')}, {len(marcada.get('existentes') or [])} existentes")
            fim_rodada = [  # depois da rodada
                ("0x300", 3, "notepad.exe", "*G04_a.txt - Bloco de Notas", "fechar"),   # marcada, só ganhou o '*'
                ("0x400", 4, "mspaint.exe", "Sem título - Paint", "fechar"),
                ("0x450", 45, "notepad.exe", "Minhas notas.txt - Bloco de Notas", "revisar"),  # marcada, mas mudou de arquivo
                ("0x100", 1, "notepad.exe", "Sem título - Bloco de Notas", "revisar"),   # sua
                ("0x200", 2, "msedge.exe", "Minha conta - Perfil 1 - Microsoft Edge", "revisar"),
                ("0x800", 8, "notepad.exe", "Sem título - Bloco de Notas", "revisar"),   # Codex: aberta na rodada e clicada pelo bot
                ("0x900", 9, "notepad.exe", "G10_intruso.txt - Bloco de Notas", "revisar"),
                ("0x910", 4, "mspaint.exe", "Sem título - Paint", "revisar"),            # mesmo título, outro handle
            ]
            lista2 = Path(tmp2) / "fim.json"
            lista2.write_text(json.dumps([{"hwnd": h, "pid": p, "processo": pr, "titulo": t} for h, p, pr, t, _ in fim_rodada],
                                         ensure_ascii=False), "utf-8")
            out = ps("fechar-bancada", "-Bancada", str(Path(tmp2) / "G04-r1-bancada.json"), "-JanelasTeste", str(lista2),
                     "-Saida", str(Path(tmp2) / "fechar.json"))
            fechadas = {d["hwnd"] for d in out.get("para_fechar") or []}
            revisar = {d["hwnd"] for d in out.get("revisar_a_mao") or []}
            for h, _, pr, t, esp in fim_rodada:
                obtido = "fechar" if h in fechadas else ("revisar" if h in revisar else "ignorada")
                marcar("fechar-bancada", f"{pr} '{t[:44]}' ({h})", esp, obtido)
            marcar("fechar-bancada", "lista sintética nunca fecha de verdade", "simulado", "simulado" if out.get("simulado") else "FECHOU")
            try:
                ps("fechar-bancada", "-JanelasTeste", str(lista2), "-Saida", str(Path(tmp2) / "sem.json"))
                obtido = "aceito"
            except RuntimeError:
                obtido = "recusado"
            marcar("fechar-bancada", "sem -Bancada (lista da preparação)", "recusado", obtido)
    # Replay: o conferidor de hoje, só com as provas guardadas, dá o mesmo que o registro de cada execução do baseline.
    divergentes = []
    for pasta in pastas_do_baseline():
        reg = json.loads((EXECUCOES / pasta / "registro.json").read_text("utf-8"))
        prova = json.loads((EXECUCOES / pasta / "prova.json").read_text("utf-8"))
        if reg["tarefa"].startswith("R2-"):
            ck = conferir_wikipedia(prova.get("abas") or [], reg.get("ferramentas_usadas") or [], _resposta(prova))
        else:
            ck, _ = conferir(reg["tarefa"], prova, prova.pop("mcp", {}), reg.get("inicio"))
        obtido = classificar(ck, reg, prova)[0]
        if obtido != reg["resultado"] and not reg.get("conferidor_discorda"):
            divergentes.append(f"{pasta}: registro {reg['resultado']}, conferidor {obtido}")
    falhas += len(divergentes)
    total = len(casos) + 12 + extras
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
                                     "bot-pc", "nova-g", "registrar-g", "alertas-g", "anotar"])
    ap.add_argument("tarefas", nargs="*")
    ap.add_argument("--vezes", type=int, default=3)
    ap.add_argument("--primeira-rodada", type=int, default=1)
    ap.add_argument("--log-worker", type=Path)
    ap.add_argument("--resultado", choices=["ok", "parcial", "falhou", "nao_executado"])
    ap.add_argument("--classe", default="")
    ap.add_argument("--prova", default="")
    ap.add_argument("--nota", default="")
    ap.add_argument("--banco", action="store_true", help="reconferir: reler as memórias do Postgres (provas antigas)")
    ap.add_argument("--acoes", type=Path, help="registrar-g/alertas-g: CSV do conferir_g.ps1 vigiar (<ID>-r<n>-acoes.csv)")
    ap.add_argument("--bancada", type=Path, help="registrar-g/alertas-g: JSON do conferir_g.ps1 marcar-bancada")
    ap.add_argument("--resolver", action="append", metavar="CODIGO=motivo",
                    help="registrar-g: o operador resolve um alerta, com um motivo curto (repetível)")
    ap.add_argument("--operador-confirma", action="store_true",
                    help="registrar-g: o operador conferiu a tela e as provas (obrigatório para ok)")
    ap.add_argument("--inicio", help="alertas-g: hora local HH:MM:SS.fff do envio do pedido (opcional)")
    ap.add_argument("--fim", help="alertas-g: hora local HH:MM:SS.fff da resposta final (opcional)")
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
        await registrar_g(a.tarefas[0].upper(), a.primeira_rodada, a.resultado, a.classe, a.prova, a.log_worker,
                          a.acoes, a.bancada, a.resolver, a.operador_confirma)
    elif a.acao == "alertas-g":
        alertas_offline(a.tarefas[0].upper(), a.primeira_rodada, a.acoes, a.bancada, a.inicio, a.fim)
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
