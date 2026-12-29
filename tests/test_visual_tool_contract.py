"""L1 acceptance, by AST: the shape of the visual toolset, without importing `unreal`.

Fixed contract of `ue_agent_qa/toolsets/visual.py` (the engine runs the behaviour, see
`ue_agent_qa/tests/test_visual_editor.py`; here only what a reader of the source can prove):
  - class `VisualRegressionTools(unreal.ToolsetDefinition)` under `@unreal.uclass()`, with exactly two
    `@toolset_registry.tool_call` static methods: `save_baseline(name: str, overwrite: bool = False) -> str`
    and `compare_to_baseline(name: str, max_changed_ratio: float = 0.001, pixel_tolerance: int = 8) -> str`,
    thin shells over `save_baseline_at` and `compare_at` (both take keyword-only `baselines_dir`,
    `visual_dir` and `capture`, all `None` by default) and one helper
    `capture_in_game_view(payload, call=call_native)`.
  - first docstring line ends with `[access: WRITE]` or `[access: READ]`, equal to `TOOL_ACCESS`; both
    docstrings declare the game mode used during capture; the WRITE one names the files it writes.
  - the game mode is read before it is set and restored in a `finally`; the camera is never moved.
  - the class is the one `toolsets/__init__.py` registers; no module starts a process or opens a connection.
  - `core/verdict.py` is pure: no editor import at load time.
A missing module fails with "module not written yet".
"""
import ast
import importlib.util
import os
import unittest

from test_evidence_contract import offences, process_offences
from ue_agent_qa.core import access, manifest

PACKAGE = os.path.dirname(importlib.util.find_spec("ue_agent_qa").origin)
CLASS = "VisualRegressionTools"
SHAPES = {  # tool: (access, args, annotations, default reprs)
    "save_baseline": ("WRITE", ["name", "overwrite"], ["str", "bool"], ["False"]),
    "compare_to_baseline": ("READ", ["name", "max_changed_ratio", "pixel_tolerance"],
                            ["str", "float", "int"], ["0.001", "8"]),
}
FORBIDDEN_MOVES = ("setcameratransform", "setlevelviewportcamerainfo")


def calls_of(node, attr):
    return [c for c in ast.walk(node) if isinstance(c, ast.Call)
            and isinstance(c.func, ast.Attribute) and c.func.attr == attr]


class Case(unittest.TestCase):
    def source(self, *parts):
        path = os.path.join(PACKAGE, *parts)
        self.assertTrue(os.path.isfile(path), "module not written yet: " + "/".join(parts))
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def tree(self, *parts):
        return ast.parse(self.source(*parts))

    def visual(self):
        return self.tree("toolsets", "visual.py")

    def toolset_class(self):
        found = [n for n in self.visual().body if isinstance(n, ast.ClassDef) and n.name == CLASS]
        self.assertEqual(len(found), 1, "class %s absent from toolsets/visual.py" % CLASS)
        return found[0]

    def tools(self):
        return {n.name: n for n in self.toolset_class().body if isinstance(n, ast.FunctionDef)
                and any(ast.unparse(d) == "toolset_registry.tool_call" for d in n.decorator_list)}

    def function(self, name):
        found = [n for n in self.visual().body if isinstance(n, ast.FunctionDef) and n.name == name]
        self.assertEqual(len(found), 1, "function %s absent from toolsets/visual.py" % name)
        return found[0]


class ToolsetShapeTest(Case):
    def test_class_is_a_registered_toolset_with_exactly_two_static_tool_calls(self):
        cls = self.toolset_class()
        self.assertEqual([ast.unparse(b) for b in cls.bases], ["unreal.ToolsetDefinition"])
        self.assertEqual([ast.unparse(d) for d in cls.decorator_list], ["unreal.uclass()"])
        tools = self.tools()
        self.assertEqual(sorted(tools), ["compare_to_baseline", "save_baseline"])
        for name, func in tools.items():
            with self.subTest(tool=name):
                self.assertEqual([ast.unparse(d) for d in func.decorator_list],
                                 ["toolset_registry.tool_call", "staticmethod"])
        self.assertEqual("ue_agent_qa.toolsets.visual." + CLASS, manifest.TOOLSET)

    def test_signatures_annotations_and_defaults(self):
        tools = self.tools()
        for name, (_, args, annotations, defaults) in SHAPES.items():
            with self.subTest(tool=name):
                spec = tools[name].args
                self.assertEqual([a.arg for a in spec.args], args)
                self.assertEqual([ast.unparse(a.annotation) for a in spec.args], annotations)
                self.assertEqual([repr(ast.literal_eval(d)) for d in spec.defaults], defaults)
                self.assertEqual(ast.unparse(tools[name].returns), "str")

    def test_each_tool_is_a_thin_shell_over_its_module_function(self):
        tools = self.tools()
        for tool, target in (("save_baseline", "save_baseline_at"), ("compare_to_baseline", "compare_at")):
            with self.subTest(tool=tool):
                called = [ast.unparse(c.func) for c in ast.walk(tools[tool]) if isinstance(c, ast.Call)]
                self.assertIn(target, called)

    def test_module_functions_expose_the_injection_points(self):
        save, compare, helper = (self.function(n) for n in ("save_baseline_at", "compare_at", "capture_in_game_view"))
        for func, args, defaults, keyword_only in [
                (save, ["name", "overwrite"], ["False"], ["baselines_dir", "visual_dir", "capture"]),
                (compare, ["name", "max_changed_ratio", "pixel_tolerance"], ["0.001", "8"],
                 ["baselines_dir", "visual_dir", "capture"])]:
            with self.subTest(function=func.name):
                self.assertEqual([a.arg for a in func.args.args], args)
                self.assertEqual([repr(ast.literal_eval(d)) for d in func.args.defaults], defaults)
                self.assertEqual([a.arg for a in func.args.kwonlyargs], keyword_only)
                self.assertEqual([ast.unparse(d) for d in func.args.kw_defaults], ["None"] * len(keyword_only))
        self.assertEqual([a.arg for a in helper.args.args], ["payload", "call"])
        self.assertEqual([ast.unparse(d) for d in helper.args.defaults], ["call_native"])


class DocstringAndAccessTest(Case):
    def test_first_line_declares_the_access_and_not_the_other_one(self):
        for name, (mode, *_) in SHAPES.items():
            with self.subTest(tool=name):
                doc = ast.get_docstring(self.tools()[name])
                self.assertIsNotNone(doc)
                self.assertTrue(doc.splitlines()[0].rstrip().endswith("[access: %s]" % mode))
                self.assertNotIn("[access: %s]" % ("READ" if mode == "WRITE" else "WRITE"), doc)

    def test_docstrings_declare_the_game_mode_and_the_write_tool_names_its_files(self):
        for name in SHAPES:
            with self.subTest(tool=name):
                self.assertIn("game mode", ast.get_docstring(self.tools()[name]).lower())
        doc = ast.get_docstring(self.tools()["save_baseline"])
        for text in ("UEAgentQA/baselines", ".png", ".json"):
            with self.subTest(text=text):
                self.assertIn(text, doc)

    def test_tool_access_holds_the_two_entries_and_only_them(self):
        mine = {k: v for k, v in access.TOOL_ACCESS.items() if k.startswith(CLASS + ".")}
        self.assertEqual(mine, {CLASS + ".save_baseline": "WRITE", CLASS + ".compare_to_baseline": "READ"})

    def test_check_docstring_accepts_each_docstring_against_the_table(self):
        for name, (mode, *_) in SHAPES.items():
            with self.subTest(tool=name):
                self.assertEqual(access.check_docstring(CLASS + "." + name, ast.get_docstring(self.tools()[name])), mode)


class RegistrationTest(Case):
    def test_init_registers_the_visual_then_the_test_report_then_the_audit_class_and_nothing_else(self):
        tree = self.tree("toolsets", "__init__.py")
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) == "Registration"]
        self.assertEqual([[ast.unparse(e) for e in c.args[0].elts] for c in calls],
                         [[CLASS, "TestReportTools", "SceneAuditTools"]])
        imports = [(n.module or "", [a.name for a in n.names]) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertTrue(any(m.endswith("visual") and CLASS in names for m, names in imports), imports)


class GameModeAndCameraTest(Case):
    def test_game_view_is_read_before_it_is_set_and_restored_in_a_finally(self):
        helper = self.function("capture_in_game_view")
        tries = [n for n in ast.walk(helper) if isinstance(n, ast.Try) and n.finalbody]
        self.assertEqual(len(tries), 1)
        restore = [c for stmt in tries[0].finalbody for c in calls_of(stmt, "editor_set_game_view")]
        self.assertEqual(len(restore), 1)
        read = [c.lineno for c in calls_of(helper, "editor_get_game_view")]
        sets = sorted(c.lineno for c in calls_of(helper, "editor_set_game_view"))
        self.assertEqual(len(read), 1)
        self.assertLess(read[0], sets[0])
        self.assertEqual(len(sets), 2)

    def test_only_the_helper_changes_the_game_view(self):
        helper = self.function("capture_in_game_view")
        outside = [c.lineno for c in calls_of(self.visual(), "editor_set_game_view")
                   if not helper.lineno <= c.lineno <= helper.end_lineno]
        self.assertEqual(outside, [])

    def test_the_camera_is_never_moved(self):
        tree = self.visual()
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        words = [n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)]
        words += [n.id for n in ast.walk(tree) if isinstance(n, ast.Name)]
        words += [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                  and isinstance(n.value, str) and id(n) not in docs]
        for word in words:
            normal = word.replace("_", "").lower()
            self.assertFalse(any(bad in normal for bad in FORBIDDEN_MOVES), word)


class PurityTest(Case):
    def test_verdict_imports_no_editor_module_at_load_time(self):
        self.assertEqual(offences(self.source("core", "verdict.py")), [])

    def test_no_process_network_or_processor_access_in_the_new_modules(self):
        for parts in (("toolsets", "visual.py"), ("core", "verdict.py")):
            with self.subTest(module="/".join(parts)):
                self.assertEqual(process_offences(self.source(*parts)), [])


if __name__ == "__main__":
    unittest.main()
