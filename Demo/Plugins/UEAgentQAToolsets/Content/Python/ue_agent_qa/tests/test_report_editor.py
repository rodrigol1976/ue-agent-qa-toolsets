"""L2 acceptance: the test report tools with the real editor.

Runs ONLY in the editor (group `UEAgentQA.Editor`): it imports `unreal`. The local `compileall` check compiles
this file without importing it. The tool module is imported inside each test, so a missing module fails that
test and not the whole file. Every path lives in a temporary folder (`_paths.saved_dir` and `_paths.project_dir`
point at it) and, but for the first test, `call_native` is a spy that answers a run written here.

Contract (`toolsets/test_report.py`, class `TestReportTools`):
  - `report_last_run(label="")` reads the last native run through `GetTestResults` only, writes `report.json` and
    `junit.xml` in `reports/<report_id>/` (the label is in neither), and answers JSON whose first key is `summary`
    and whose `label` is the label received (`""` without one); a run that the native `RunTests` did not start
    (the console, this group) comes back `no_results`;
  - the same run gives the same bytes in both files, whatever the label; a bad label is refused before anything
    is called or written;
  - `compare_reports(base, head)` refuses an invalid id, an absent report and a report of another schema or
    version, writing nothing; for two good reports it writes `reports/<head>/compare-<base>.json` with `counts`
    and the eight lists;
  - both tools are READ in `TOOL_ACCESS`, and the class is registered under its module path.
Deliberately not fixed: the keys of the answer beyond `summary`, `status` and `label`, `evidence_dir`, the return of
`compare_reports`, the words of the errors beyond the id.
"""
import importlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import toolset_registry
import unreal

from ue_agent_qa.core import access, report
from ue_agent_qa.toolsets import _native, _paths

MODULE = "ue_agent_qa.toolsets.test_report"
CLASS = "TestReportTools"
REGISTERED = MODULE + "." + CLASS
NATIVE = ("AutomationTestToolset.AutomationTestToolset", "GetTestResults")
LISTS = ["regressed", "fixed", "still_failing", "new_failures", "added", "removed", "unchanged", "other_changes"]


def item(name, state):
    return {"name": name, "state": state, "duration": 0.5, "errors": [], "warnings": []}


def run_of(*tests):
    count = lambda state: sum(test["state"] == state for test in tests)
    return {"tests": list(tests), "passed": count("Success"), "failed": count("Fail"), "skipped": count("Skipped"),
            "total": len(tests), "duration": 0.5 * len(tests)}


RUN = run_of(item("T.Ok", "Success"), item("T.Bad", "Fail"))
BASE = run_of(item("T.Keep", "Success"), item("T.Broke", "Success"), item("T.Mend", "Fail"), item("T.Stuck", "Fail"),
              item("T.Gone", "Success"), item("T.Idle", "Skipped"))
HEAD = run_of(item("T.Keep", "Success"), item("T.Broke", "Fail"), item("T.Mend", "Success"), item("T.Stuck", "Fail"),
              item("T.Idle", "NotRun"), item("T.New", "Fail"), item("T.Fresh", "Success"))
BASE_ID, HEAD_ID, MISSING_ID = "20261228T100000Z", "20261228T100500Z", "20261228T101000Z"


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="test-report-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.reports = os.path.join(self.root, "UEAgentQA", "reports")
        self.native, self.calls = run_of(), []
        for name in ("saved_dir", "project_dir"):
            self.enterContext(mock.patch.object(_paths, name, lambda: self.root))

    def spy(self, toolset, tool, payload):
        self.calls.append((toolset, tool, payload))
        return self.native

    def tools(self, spying=True):
        try:
            module = importlib.import_module(MODULE)
        except ImportError as exc:
            self.fail("toolsets/test_report.py not written yet: %s" % exc)
        self.assertTrue(hasattr(module, CLASS), "class %s absent from %s" % (CLASS, MODULE))
        if spying:  # the module may reach `call_native` as `_native.call_native` or as its own name
            self.enterContext(mock.patch.object(_native, "call_native", self.spy))
            if hasattr(module, "call_native"):
                self.enterContext(mock.patch.object(module, "call_native", self.spy))
        return getattr(module, CLASS)

    def run_tool(self, name, *args, spying=True):
        tool = getattr(self.tools(spying), name)
        with toolset_registry.tool_raising_exceptions():
            return tool(*args)

    def refused(self, name, *args):
        tool = getattr(self.tools(), name)  # resolved outside `assertRaises`, so a missing module is not "a refusal"
        with toolset_registry.tool_raising_exceptions(), self.assertRaises(Exception) as caught:
            tool(*args)
        return str(caught.exception)

    def tree(self):
        return sorted(os.path.relpath(os.path.join(top, name), self.root)
                      for top, dirs, files in os.walk(self.root) for name in dirs + files)

    def read(self, *parts):
        with open(os.path.join(self.reports, *parts), encoding="utf-8", newline="") as handle:
            return handle.read()

    def seed(self, run_id, run, **change):
        os.makedirs(os.path.join(self.reports, run_id))
        with open(os.path.join(self.reports, run_id, "report.json"), "w", encoding="utf-8") as handle:
            handle.write(report.dumps_report({**report.build_report(run), **change}))
        return run_id


class ReportLastRunTests(Case):
    def test_a_run_not_started_by_the_native_tool_is_no_results_and_raises_no_native_error(self):
        answer = json.loads(self.run_tool("report_last_run", "", spying=False))  # the real port, this very group
        self.assertEqual(answer["status"], "no_results")
        self.assertEqual(answer.get("label"), "")

    def test_only_get_test_results_is_called_and_compare_reports_calls_nothing(self):
        self.native = RUN
        self.run_tool("report_last_run", "")
        self.assertEqual(self.calls, [NATIVE + (mock.ANY,)])
        self.calls.clear()
        self.run_tool("compare_reports", self.seed(BASE_ID, BASE), self.seed(HEAD_ID, HEAD))
        self.assertEqual(self.calls, [])

    def test_the_two_files_hold_the_run_and_not_the_label_and_the_answer_starts_with_summary(self):
        self.native = RUN
        answer = json.loads(self.run_tool("report_last_run", "smoke"))
        built = report.build_report(RUN)
        folder = answer["report_id"]
        self.assertLessEqual({"report.json", "junit.xml"}, set(os.listdir(os.path.join(self.reports, folder))))
        for name, text in (("report.json", report.dumps_report(built)), ("junit.xml", report.junit_xml(built))):
            with self.subTest(name):
                self.assertEqual(self.read(folder, name), text)
                self.assertNotIn("smoke", text)
        self.assertEqual((list(answer)[0], answer["status"]), ("summary", built["status"]))
        self.assertEqual(answer.get("label"), "smoke")
        self.assertEqual({tuple(path.split(os.sep)[:2]) for path in self.tree()},
                         {("UEAgentQA",), ("UEAgentQA", "reports")})  # nothing outside the evidence folder

    def test_both_tools_are_read_and_their_docstrings_agree_with_the_table(self):
        tools = self.tools()
        for name in ("report_last_run", "compare_reports"):
            with self.subTest(name):
                self.assertEqual(access.TOOL_ACCESS.get(CLASS + "." + name), access.READ)
                self.assertEqual(access.check_docstring(CLASS + "." + name, getattr(tools, name).__doc__), access.READ)

    def test_the_same_run_gives_the_same_bytes_whatever_the_label_and_another_run_differs(self):
        self.native = RUN
        folders = [json.loads(self.run_tool("report_last_run", label))["report_id"] for label in ("a", "a", "b", "")]
        self.assertEqual(len(set(folders)), 4)
        for name in ("report.json", "junit.xml"):
            with self.subTest(name):
                self.assertEqual(len({self.read(folder, name) for folder in folders}), 1)
        self.native = run_of(item("T.Other", "Fail"))
        other = json.loads(self.run_tool("report_last_run", "a"))["report_id"]
        self.assertNotEqual(self.read(other, "report.json"), self.read(folders[0], "report.json"))

    def test_a_bad_label_is_refused_before_anything_is_called_or_written_and_a_good_one_is_not(self):
        self.native = RUN
        for label in ("UPPER", "x" * 33, "a b", "../up", "a/b", "\u00fcn\u00ef", "a\n"):
            with self.subTest(label=repr(label)):
                self.refused("report_last_run", label)
        self.assertEqual((self.calls, self.tree()), ([], []))
        for label in ("smoke", "x" * 32, "a_b-1"):
            with self.subTest(label=label):
                self.assertEqual(json.loads(self.run_tool("report_last_run", label))["status"], "failed")


class CompareReportsTests(Case):
    def test_a_bad_id_an_absent_report_and_another_schema_or_version_are_refused_and_nothing_is_written(self):
        good = self.seed(BASE_ID, BASE)
        schema = self.seed("20261228T102000Z", HEAD, schema="ue-agent-qa.other")
        version = self.seed("20261228T103000Z", HEAD, schema_version=2)
        bad = self.seed("NOPE", BASE)  # a good report on disk under an id outside the form: only the id check refuses
        before = self.tree()
        cases = [("invalid base", bad, good, bad), ("invalid head", good, bad, bad),
                 ("path as head", good, "../x", "../x"), ("absent base", MISSING_ID, good, MISSING_ID),
                 ("absent head", good, MISSING_ID, MISSING_ID), ("other schema", schema, good, schema),
                 ("other version", good, version, version)]
        for label, base, head, named in cases:
            with self.subTest(label):
                self.assertIn(named, self.refused("compare_reports", base, head))
        self.assertEqual(self.tree(), before)

    def test_two_reports_give_the_counts_and_the_eight_lists_in_the_compare_file(self):
        base, head = self.seed(BASE_ID, BASE), self.seed(HEAD_ID, HEAD)
        self.run_tool("compare_reports", base, head)
        with open(os.path.join(self.reports, head, "compare-%s.json" % base), encoding="utf-8") as handle:
            text = handle.read()
        lists = {"regressed": ["T.Broke"], "fixed": ["T.Mend"], "still_failing": ["T.Stuck"], "new_failures": ["T.New"],
                 "added": ["T.Fresh", "T.New"], "removed": ["T.Gone"], "unchanged": ["T.Keep"],
                 "other_changes": [{"name": "T.Idle", "base": "skipped", "head": "not_run"}]}
        data = json.loads(text)
        self.assertEqual(list(data), ["schema", "schema_version", "base", "head", "counts"] + LISTS)
        self.assertEqual((data["schema"], data["schema_version"], data["base"], data["head"]),
                         ("ue-agent-qa.test-report-compare", 1, base, head))
        self.assertEqual(list(data["counts"]), LISTS)
        self.assertEqual(data["counts"], dict(zip(LISTS, (1, 1, 1, 1, 2, 1, 1, 1))))
        self.assertEqual({key: data[key] for key in LISTS}, lists)
        swapped = self.seed("20261228T104000Z", HEAD), self.seed("20261228T104500Z", BASE)  # near miss: call decides
        self.run_tool("compare_reports", *swapped)
        with open(os.path.join(self.reports, swapped[1], "compare-%s.json" % swapped[0]), encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual((data["regressed"], data["fixed"], data["added"], data["removed"], data["new_failures"]),
                         (["T.Mend"], ["T.Broke"], ["T.Gone"], ["T.Fresh", "T.New"], []))


class RegistrationTests(unittest.TestCase):
    def test_the_test_report_toolset_is_registered_under_the_checked_name(self):
        self.assertTrue(unreal.ToolsetRegistry.is_toolset_registered(REGISTERED))
        self.assertFalse(unreal.ToolsetRegistry.is_toolset_registered(REGISTERED + "X"))


if __name__ == "__main__":
    unittest.main()
