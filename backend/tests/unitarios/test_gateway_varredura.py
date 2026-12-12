"""As fronteiras do LangChain e do revisor têm um único dono."""

import ast
from pathlib import Path

from app.ferramentas.registro import ESQUEMAS, MODULO_DA_FERRAMENTA

RAIZ = Path(__file__).resolve().parents[2]

# Estes receptores são modelos de chat ou o grafo compilado, e não ferramentas.
_INVOCACOES_DE_MODELO = {
    "app/agentes/montagem.py": {"agente"},
    "app/bot_por_descricao.py": {"modelo"},
    "app/canais_empresa/extracao.py": {"modelo"},
    "app/canais_empresa/sugestoes.py": {"modelo"},
    "app/contexto/porta.py": {"modelos[0]"},
    "app/llm/sonda.py": {"chat"},
    "app/revisor/execucao.py": {"modelos[0]"},
    "app/sistema1/triagem.py": {"chat"},
    "workers/aprendizado.py": {"modelo"},
    "workers/cadeia.py": {"modelo"},
    "workers/canal.py": {"modelos[0]"},
    "workers/conversa.py": {"criar_modelo_falso('resposta_direta')"},
    "workers/equipe.py": {"modelo"},
}


def _nome(no: ast.expr) -> str:
    if isinstance(no, ast.Name):
        return no.id
    if isinstance(no, ast.Attribute):
        return no.attr
    return ""


def _violacoes(caminho: str, arvore: ast.AST):
    modulos = {nome: MODULO_DA_FERRAMENTA.get(nome, f"app.ferramentas.{nome}") for nome in ESQUEMAS}
    modulo_atual = caminho.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
    alvos = {f"{modulo}.{nome}" for nome, modulo in modulos.items()}
    nativas_locais = {nome for nome, modulo in modulos.items() if modulo == modulo_atual}
    apelidos = {}
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for alias in no.names:
                if alias.asname is not None:
                    apelidos[alias.asname] = alias.name
        if isinstance(no, ast.ImportFrom) and no.module:
            for alias in no.names:
                apelidos[alias.asname or alias.name] = f"{no.module}.{alias.name}"
    for no in ast.walk(arvore):
        if isinstance(no, ast.ImportFrom):
            for alias in no.names:
                if alias.name in {"StructuredTool", "tool"} and "langchain" in (no.module or ""):
                    yield no, f"import de {alias.name}"
                if alias.name in modulos and no.module == modulos[alias.name]:
                    yield no, f"import direto de {alias.name}"
                if alias.name == "conferir_acao" and not caminho.startswith("app/revisor/"):
                    yield no, alias.name
        if isinstance(no, ast.ClassDef) and any(
            _nome(base) in {"BaseTool", "StructuredTool"} for base in no.bases
        ):
            yield no, "subclasse de ferramenta"
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorador in no.decorator_list:
                expr = decorador.func if isinstance(decorador, ast.Call) else decorador
                if _nome(expr) == "tool":
                    yield no, "decorador de ferramenta"
        if not isinstance(no, ast.Call):
            continue
        nome = _nome(no.func)
        chamada = ast.unparse(no.func)
        raiz, separador, atributos = chamada.partition(".")
        qualificada = apelidos.get(raiz, raiz) + separador + atributos
        if (
            (isinstance(no.func, ast.Name) and nome in nativas_locais)
            or qualificada in alvos
            or nome == "import_module"
            or qualificada == "importlib.import_module"
        ):
            yield no, chamada
        if nome == "conferir_acao" and not caminho.startswith("app/revisor/"):
            yield no, nome
        if isinstance(no.func, ast.Attribute) and nome in {"arun", "ainvoke"}:
            receptor = ast.unparse(no.func.value)
            permitido = nome == "ainvoke" and (
                receptor in _INVOCACOES_DE_MODELO.get(caminho, set())
                or (caminho == "app/conectores/servidores.py" and receptor == "ferramenta")
            )
            if not permitido:
                yield no, f"{receptor}.{nome}"


def test_ferramentas_passam_pelo_gateway():
    violacoes = []
    for pasta in ("app", "workers"):
        for arquivo in (RAIZ / pasta).rglob("*.py"):
            caminho = arquivo.relative_to(RAIZ).as_posix()
            if caminho.startswith("app/gateway/"):
                continue
            arvore = ast.parse(arquivo.read_text(encoding="utf-8-sig"))
            violacoes.extend(
                f"{caminho}:{no.lineno} {motivo}" for no, motivo in _violacoes(caminho, arvore)
            )
    assert not violacoes, "\n" + "\n".join(violacoes)
