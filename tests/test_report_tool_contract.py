"""L1 acceptance, by AST: the shape of the test report toolset, without importing `unreal`.

Fixed contract of `ue_agent_qa/toolsets/test_report.py` (the engine runs the behaviour, see
`ue_agent_qa/tests/test_report_editor.py`; here only what a reader of the source can prove):
  - class `TestReportTools(unreal.ToolsetDefinition)` under `@unreal.uclass()`, with exactly two
    `@toolset_registry.tool_call` static methods: `report_last_run(label: str = "") -> str` and
    `compare_reports(base_report_id: str, head_report_id: str)`, annotated;
  - the first docstring line of both ends with `[access: READ]`, equal to `TOOL_ACCESS`, which holds both;
  - `toolsets/__init__.py` registers the class next to the visual one;
  - the run is read only through `call_native`, with `AutomationTestToolset.AutomationTestToolset` and
    `GetTestResults`; no tool that runs tests is named, no process starts, no connection opens;
  - the label goes through `ids.validate_label` before anything is called, read or written.
Deliberately not fixed: the return type of `compare_reports`, the keys of the answers, the payload sent to
`GetTestResults`, how the module splits its work into functions.
A missing module fails with "module not written yet".
"""
import ast
import importlib.util
import os
import unittest

from ue_agent_qa.core import access

try:  # `discover -s tests` puts the folder on the path; `-m unittest tests.<module>` does not
    from test_evidence_contract import process_offences
except ImportError:
    from tests.test_evidence_contract import process_offences

PACKAGE = os.path.dirname(importlib.util.find_spec("ue_agent_qa").origin)
CLASS = "TestReportTools"
NATIVE = ("AutomationTestToolset.AutomationTestToolset", "GetTestResults")
SHAPES = {  # tool: (args, annotations, default reprs)
    "report_last_run": (["label"], ["str"], ["''"]),
    "compare_reports": (["base_report_id", "head_report_id"], ["str", "str"], []),
}
RUNNERS = ("runtests", "discovertests")  # native tools the agent calls, never this package
EFFECTS = ("call_native", "_reserve_run", "makedirs", "open", "record_run")


def last_name(node):
    return ast.unparse(node).split(".")[-1]


def text_of(node, known):
    """The text a literal, a name bound to text or a sum of those stands for, else `None`."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name):
        return known.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        parts = [text_of(side, known) for side in (node.left, node.right)]
        return None if None in parts else parts[0] + parts[1]
    return None


def runner_words(source):
    """Names, attributes and text (docstrings aside) that name a native tool which runs tests."""
    tree = ast.parse(source)
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef))
            and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    words = [n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)]
    words += [n.id for n in ast.walk(tree) if isinstance(n, ast.Name)]
    words += [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
              and id(n) not in docs]
    return [w for w in words if any(r in w.replace("_", "").lower() for r in RUNNERS)]


def label_checks(source):
    """`(function, ok)` for each function that calls `validate_label`; ok when no effect call comes before it."""
    found = []
    for func in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)):
        calls = [c for c in ast.walk(func) if isinstance(c, ast.Call)]
        checks = [c.lineno for c in calls if last_name(c.func) == "validate_label"]
        if checks:
            found.append((func.name, all(min(checks) < c.lineno for c in calls if last_name(c.func) in EFFECTS)))
    return found


class Case(unittest.TestCase):
    def source(self):
        path = os.path.join(PACKAGE, "toolsets", "test_report.py")
        self.assertTrue(os.path.isfile(path), "module not written yet: toolsets/test_report.py")
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def toolset_class(self):
        found = [n for n in ast.parse(self.source()).body if isinstance(n, ast.ClassDef) and n.name == CLASS]
        self.assertEqual(len(found), 1, "class %s absent from toolsets/test_report.py" % CLASS)
        return found[0]

    def tools(self):
        return {n.name: n for n in self.toolset_class().body if isinstance(n, ast.FunctionDef)
                and any(ast.unparse(d) == "toolset_registry.tool_call" for d in n.decorator_list)}


class ToolsetShapeTest(Case):
    def test_class_is_a_registered_toolset_with_exactly_two_static_tool_calls(self):
        cls = self.toolset_class()
        self.assertEqual([ast.unparse(b) for b in cls.bases], ["unreal.ToolsetDefinition"])
        self.assertEqual([ast.unparse(d) for d in cls.decorator_list], ["unreal.uclass()"])
        tools = self.tools()
        self.assertEqual(sorted(tools), sorted(SHAPES))
        for name, func in tools.items():
            with self.subTest(tool=name):
                self.assertEqual([ast.unparse(d) for d in func.decorator_list],
                                 ["toolset_registry.tool_call", "staticmethod"])

    def test_signatures_annotations_and_defaults(self):
        tools = self.tools()
        for name, (args, annotations, defaults) in SHAPES.items():
            with self.subTest(tool=name):
                spec = tools[name].args
                self.assertEqual([a.arg for a in spec.args], args)
                self.assertEqual([ast.unparse(a.annotation) for a in spec.args], annotations)
                self.assertEqual([repr(ast.literal_eval(d)) for d in spec.defaults], defaults)
        self.assertEqual(ast.unparse(tools["report_last_run"].returns), "str")
        self.assertIsNotNone(tools["compare_reports"].returns)


class AccessTest(Case):
    def test_first_line_declares_read_and_the_table_agrees(self):
        for name in SHAPES:
            with self.subTest(tool=name):
                doc = ast.get_docstring(self.tools()[name])
                self.assertIsNotNone(doc)
                self.assertTrue(doc.splitlines()[0].rstrip().endswith("[access: READ]"))
                self.assertNotIn("[access: WRITE]", doc)
                self.assertEqual(access.check_docstring(CLASS + "." + name, doc), "READ")
                with self.assertRaises(ValueError):  # near miss: the other mode is refused
                    access.check_docstring(CLASS + "." + name, doc.replace("[access: READ]", "[access: WRITE]"))

    def test_tool_access_holds_the_two_entries_and_only_them(self):
        mine = {k: v for k, v in access.TOOL_ACCESS.items() if k.startswith(CLASS + ".")}
        self.assertEqual(mine, {CLASS + "." + name: "READ" for name in SHAPES})


class RegistrationTest(Case):
    def test_init_registers_the_three_classes_and_imports_this_one_from_its_module(self):
        with open(os.path.join(PACKAGE, "toolsets", "__init__.py"), encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) == "Registration"]
        self.assertEqual([sorted(ast.unparse(e) for e in c.args[0].elts) for c in calls],
                         [sorted([CLASS, "SceneAuditTools", "VisualRegressionTools"])])
        imports = [(n.module or "", [a.name for a in n.names]) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertTrue(any(m.endswith("test_report") and CLASS in names for m, names in imports), imports)


class BoundaryTest(Case):
    def test_every_native_call_is_get_test_results_of_the_automation_toolset(self):
        tree, known = ast.parse(self.source()), {}
        for node in tree.body:  # names bound to text, so `call_native(_AUTOMATION, ...)` reads as the literal
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                known[node.targets[0].id] = text_of(node.value, known)
        calls = [c for c in ast.walk(tree) if isinstance(c, ast.Call) and last_name(c.func) == "call_native"]
        self.assertTrue(calls, "the module never calls call_native")
        for call in calls:
            with self.subTest(call=ast.unparse(call)):
                self.assertEqual(tuple(text_of(a, known) for a in call.args[:2]), NATIVE)

    def test_no_tool_that_runs_tests_is_named_and_no_process_or_connection_is_opened(self):
        source = self.source()
        self.assertEqual(runner_words(source), [])
        self.assertEqual(process_offences(source), [])

    def test_the_runner_scan_accuses_each_tool_name_and_clears_the_near_misses(self):
        accused = ("x = 'RunTests'", "call_native(a, 'RunTestsByFilter', {})", "native.run_tests()", "DiscoverTests")
        for source in accused:
            with self.subTest(accused=source):
                self.assertNotEqual(runner_words(source), [])
        for source in ('"""Run RunTests first."""', "x = 'GetTestResults'", "# RunTests", "def run():\n    pass"):
            with self.subTest(clean=source):
                self.assertEqual(runner_words(source), [])


class LabelTest(Case):
    def test_the_label_is_validated_before_anything_is_called_read_or_written(self):
        found = label_checks(self.source())
        self.assertTrue(found, "no function calls validate_label")
        self.assertEqual(found, [(name, True) for name, _ in found])

    def test_the_label_scan_accuses_a_late_check_and_clears_an_early_one(self):
        late = ["def f(l):\n    call_native(a, b, {})\n    ids.validate_label(l)",
                "def f(l):\n    os.makedirs(d)\n    validate_label(l)"]
        early = ["def f(l):\n    ids.validate_label(l)\n    call_native(a, b, {})",
                 "def f(l):\n    if l:\n        ids.validate_label(l)\n    _reserve_run(d)"]
        for source, ok in [(s, False) for s in late] + [(s, True) for s in early]:
            with self.subTest(source=source):
                self.assertEqual(label_checks(source), [("f", ok)])


if __name__ == "__main__":
    unittest.main()
