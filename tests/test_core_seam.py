"""Aceite L1 do ticket 01 (parte 01a): o nucleo puro nao toca o editor.

Criterio: `ue_agent_qa/core/*` e `ue_agent_qa/__init__.py` nao importam `unreal`
nem `toolset_registry` (design-v0.1.md:62, :68-70). A varredura e por AST, no
codigo-fonte do pacote que o `PYTHONPATH` da rodada de fato importaria.

Duas travas contra teste que passa no vazio:
  1. os modulos exigidos tem de existir (pasta ausente reprova);
  2. a propria varredura e provada em texto (controle positivo e quase-acertos
     negativos em numero igual, A-260).
"""
import ast
import importlib.util
import pathlib
import unittest

FORBIDDEN_ROOTS = frozenset({"unreal", "toolset_registry"})
REQUIRED_LABELS = ("__init__.py", "core/access.py", "core/ids.py", "core/native.py")

# Formas que a varredura TEM de acusar.
CONTROL_ACCUSED = [
    "import unreal",
    "import unreal as ue",
    "from unreal import Foo",
    "from unreal.sub import Foo",
    "import toolset_registry",
    "from toolset_registry import x",
    "from toolset_registry.sub import y",
    "import toolset_registry.sub",
    "import os, unreal",
    "def f():\n    import unreal",
    'importlib.import_module("unreal")',
    '__import__("unreal")',
    'importlib.import_module("toolset_registry")',
    '__import__("toolset_registry")',
]

# Quase-acertos que a varredura NAO pode acusar (mesmo numero dos positivos).
CONTROL_CLEAN = [
    "import unrealish",
    "from unrealish import x",
    "import my_unreal",
    "import my_toolset_registry",
    "from toolset_registry_utils import x",
    "# import unreal",
    's = "import unreal"',
    "import os\nimport json",
    "unreal = None",
    "from ue_agent_qa.core import access",
    'importlib.import_module("unrealish")',
    '__import__("toolset_registry_utils")',
    'name = "unreal"\nimportlib.import_module(name)',
    'print("unreal")',
]


DYNAMIC_IMPORTS = frozenset({"import_module", "__import__"})


def dynamic_import_names(call):
    """Nome literal importado por `importlib.import_module("x")` ou `__import__("x")`."""
    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    if name not in DYNAMIC_IMPORTS or not call.args:
        return []
    first = call.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return [first.value]
    return []  # nome em variavel: a varredura estatica nao resolve


def forbidden_imports(source):
    """Nomes proibidos importados em `source` (lista vazia = limpo)."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module] if node.level == 0 and node.module else []
        elif isinstance(node, ast.Call):
            names = dynamic_import_names(node)
        else:
            continue
        found.extend(n for n in names if n.split(".")[0] in FORBIDDEN_ROOTS)
    return found


def collect_targets():
    """rotulo -> Path dos .py cobertos pela regra; vazio se o pacote nao existir."""
    spec = importlib.util.find_spec("ue_agent_qa")
    if spec is None or not spec.submodule_search_locations:
        return {}
    package_dir = pathlib.Path(list(spec.submodule_search_locations)[0])
    targets = {}
    init = package_dir / "__init__.py"
    if init.is_file():
        targets["__init__.py"] = init
    core = package_dir / "core"
    if core.is_dir():
        for path in sorted(core.rglob("*.py")):
            targets[path.relative_to(package_dir).as_posix()] = path
    return targets


def missing_required(targets):
    return [label for label in REQUIRED_LABELS if label not in targets]


class CoreSeamTest(unittest.TestCase):
    def test_nucleo_exige_init_access_ids_e_native(self):
        missing = missing_required(collect_targets())
        self.assertEqual(
            missing,
            [],
            "modulo exigido ausente em ue_agent_qa (pacote vem do PYTHONPATH da rodada): %s" % missing,
        )

    def test_nenhum_modulo_do_nucleo_importa_unreal_nem_toolset_registry(self):
        targets = collect_targets()
        # Nunca passa no vazio: sem os modulos exigidos nao ha o que varrer.
        self.assertEqual(
            missing_required(targets),
            [],
            "varredura sem alvo: modulo exigido ausente %s" % missing_required(targets),
        )
        for label, path in targets.items():
            with self.subTest(modulo=label):
                found = forbidden_imports(path.read_text(encoding="utf-8"))
                self.assertEqual(found, [], "%s importa o editor: %s" % (label, found))


class ScannerControlTest(unittest.TestCase):
    """Prova que a varredura enxerga (e que nao acusa por engano)."""

    def test_varredura_acusa_cada_forma_proibida(self):
        for source in CONTROL_ACCUSED:
            with self.subTest(source=source):
                self.assertTrue(forbidden_imports(source), "varredura nao viu: %r" % source)

    def test_varredura_nao_acusa_quase_acertos(self):
        for source in CONTROL_CLEAN:
            with self.subTest(source=source):
                self.assertEqual(forbidden_imports(source), [], "falso positivo: %r" % source)

    def test_controles_positivos_e_negativos_em_numero_igual(self):
        self.assertEqual(len(CONTROL_ACCUSED), len(CONTROL_CLEAN))


if __name__ == "__main__":
    unittest.main()
