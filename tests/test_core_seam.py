"""L1 acceptance: the pure core does not touch the editor.

Rule: `ue_agent_qa/core/*` and `ue_agent_qa/__init__.py` do not import `unreal`
nor `toolset_registry`, so the core runs without the editor. The scan is by AST,
over the source of the package that the run's `PYTHONPATH` would actually import.

Two locks against a test that passes on nothing:
  1. the required modules must exist (a missing folder fails);
  2. the scan itself is proven on text (positive controls and near-miss
     negatives in equal number).
"""
import ast
import importlib.util
import pathlib
import unittest

FORBIDDEN_ROOTS = frozenset({"unreal", "toolset_registry"})
REQUIRED_LABELS = ("__init__.py", "core/access.py", "core/ids.py", "core/native.py")

# Forms the scan MUST flag.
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

# Near misses the scan must NOT flag (same number as the positives).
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
    """Literal name imported by `importlib.import_module("x")` or `__import__("x")`."""
    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    if name not in DYNAMIC_IMPORTS or not call.args:
        return []
    first = call.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return [first.value]
    return []  # name held in a variable: the static scan does not resolve it


def forbidden_imports(source):
    """Forbidden names imported in `source` (empty list = clean)."""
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
    """label -> Path of the .py files the rule covers; empty if the package does not exist."""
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
    def test_core_requires_init_access_ids_and_native(self):
        missing = missing_required(collect_targets())
        self.assertEqual(
            missing,
            [],
            "required module missing in ue_agent_qa (the package comes from the run's PYTHONPATH): %s" % missing,
        )

    def test_no_core_module_imports_unreal_or_toolset_registry(self):
        targets = collect_targets()
        # Never passes on nothing: without the required modules there is nothing to scan.
        self.assertEqual(
            missing_required(targets),
            [],
            "scan without a target: required module missing %s" % missing_required(targets),
        )
        for label, path in targets.items():
            with self.subTest(module=label):
                found = forbidden_imports(path.read_text(encoding="utf-8"))
                self.assertEqual(found, [], "%s imports the editor: %s" % (label, found))


class ScannerControlTest(unittest.TestCase):
    """Proves that the scan sees (and that it does not flag by mistake)."""

    def test_scan_flags_every_forbidden_form(self):
        for source in CONTROL_ACCUSED:
            with self.subTest(source=source):
                self.assertTrue(forbidden_imports(source), "the scan missed: %r" % source)

    def test_scan_spares_near_misses(self):
        for source in CONTROL_CLEAN:
            with self.subTest(source=source):
                self.assertEqual(forbidden_imports(source), [], "false positive: %r" % source)

    def test_positive_and_negative_controls_in_equal_number(self):
        self.assertEqual(len(CONTROL_ACCUSED), len(CONTROL_CLEAN))


if __name__ == "__main__":
    unittest.main()
