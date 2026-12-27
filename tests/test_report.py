"""L1 acceptance: pure core of the test report.

Fixed contract, `ue_agent_qa.core.report`, over the object `parse_result` decodes from
`AutomationTestToolset.GetTestResults` (engine `AutomationTestToolsetSubsystem.cpp:309-339`; passed, failed and
skipped count Success, Fail and Skipped only; total is the number of entries):
  - `build_report(native)` gives the report v1 as a dict, keys in table order, tests ordered by name (code order).
    The outcome comes from the state map: lower case without spaces or underscores, only `success` is `passed`;
    a state that is absent or not text is `unknown` with an empty `native_state`. The summary is recounted from
    the entries; `source.native_totals` are the native counters as they came (an absent one is `None`) and
    `native_totals_mismatch` is true when any of the four differs from the recount.
  - The status comes only from the recount, first match wins: `no_results` without entries, `failed` with a failed
    entry, `incomplete` with a not_run, in_progress or unknown entry or without a passed one, else `passed`. The
    native counters never decide it.
  - `ValueError`, exactly that type and never a partial report, for input that is not a dict with a `tests` list,
    an entry that is not an object, a name that is missing, empty, not text or repeated, a duration that is
    missing, boolean, text, list, object, NaN, infinite, negative or an integer too large for a float, and
    `errors` or `warnings` that are present but not a list of text. The message names the first invalid entry
    in native order.
  - `errors` and `warnings` keep every item: same count, same order, repeats and full text.
  - `dumps_report(report)` is indent 2, ASCII, with one final newline.
Each test imports the module itself, so each fails on its own while the module does not exist.

Deliberately not fixed (the contract is silent, or no source was read for it): a name that is only blank; `tests`,
`errors` or `warnings` given as a tuple or another sequence; a negative zero duration; white space other than the
space inside a state; the words of an error message beyond the test name; the spelling of the states the engine
really writes (the fixtures use both spellings where the state map covers both); whether the input is left as it was.
Positives and near-miss negatives in similar number.
"""
import importlib
import json
import os
import types
import unittest

from ue_agent_qa.core.native import parse_result

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "native_results")
TOOL = "AutomationTestToolset.AutomationTestToolset.GetTestResults"
ZEROS = {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "not_run": 0, "in_progress": 0, "unknown": 0}
MISSING = object()  # a key left out of an entry or of a run


def api():
    """The module under test, imported inside each test so that each test fails on its own."""
    return importlib.import_module("ue_agent_qa.core.report")


def read(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return handle.read()


def fixture(name):
    return json.loads(read(name))


def entry(name="A.B", **fields):
    """A valid native entry with the given fields replaced; a field set to MISSING is left out."""
    item = dict({"name": name, "state": "Success", "duration": 0.0, "errors": [], "warnings": []}, **fields)
    return {key: value for key, value in item.items() if value is not MISSING}


def native(*entries, **fields):
    """A native run totalled like the engine (Success, Fail and Skipped counted, total = entries), with overrides."""
    def count(state):
        return sum(item.get("state") == state for item in entries)
    run = {"tests": list(entries), "passed": count("Success"), "failed": count("Fail"), "skipped": count("Skipped"),
           "total": len(entries), "duration": 0.0}
    run.update(fields)
    return {key: value for key, value in run.items() if value is not MISSING}


def report_of(*entries, **fields):
    return api().build_report(native(*entries, **fields))


def many(prefix, size):
    """`size` items out of alphabetical order, the last repeating the first, one of them 20,000 characters long."""
    items = ["%s %d" % (prefix, (n * 37) % 1100) for n in range(size)]
    items[size // 2] = prefix + " long " + "x" * 20000
    items[-1] = items[0]
    return items


STATES = [("Success", "passed"), ("success", "passed"), ("SUCCESS", "passed"), ("Fail", "failed"), ("fail", "failed"),
          ("Skipped", "skipped"), ("skipped", "skipped"), ("NotRun", "not_run"), ("Not Run", "not_run"),
          ("not_run", "not_run"), ("NOT_RUN", "not_run"), ("InProcess", "in_progress"),
          ("In Process", "in_progress"), ("in_process", "in_progress")]
NOT_STATES = ["", " ", "Succes", "Successful", "Passed", "Pass", "Failed", "Failure", "Skip", "Skipped!",
              "NotRunning", "Not Ran", "InProgress", "In Progress", "Unknown"]
NOT_TEXT = [MISSING, None, 1, True, [], {}, ["Success"], {"state": "Success"}]
STATUS = [([], "no_results"), (["Success"], "passed"), (["Success", "Success", "Skipped"], "passed"),
          (["Success", "Fail"], "failed"), (["Fail", "NotRun", "Mystery"], "failed"),
          (["Success", "NotRun"], "incomplete"), (["Success", "InProcess"], "incomplete"),
          (["Success", "Mystery"], "incomplete"), (["Success", ""], "incomplete"), (["Skipped"], "incomplete"),
          (["Skipped", "Skipped"], "incomplete"), (["NotRun"], "incomplete"), (["Mystery"], "incomplete")]
PASS, FAIL = entry("A.B"), entry("A.B", state="Fail")
TOTALS = [  # entries, native counters replaced, status, mismatch flag
    ([FAIL], {"total": 0}, "failed", True), ([FAIL], {"total": MISSING}, "failed", True),
    ([], {"total": 3}, "no_results", True), ([], {"total": MISSING}, "no_results", True),
    ([PASS], {"failed": 5, "total": 9}, "passed", True), ([FAIL], {"passed": 4}, "failed", True),
    ([FAIL], {}, "failed", False), ([], {}, "no_results", False), ([PASS], {}, "passed", False),
    ([PASS], {"total": 1.0, "duration": 99.0}, "passed", False)]


class StateMapTest(unittest.TestCase):
    """Lower case without spaces or underscores; only `success` is `passed`."""

    def test_each_native_spelling_maps_to_its_outcome(self):
        api()
        for text, outcome in STATES:
            with self.subTest(state=text):
                item = report_of(entry(state=text))["tests"][0]
                self.assertEqual((item["outcome"], item["native_state"]), (outcome, text))

    def test_any_other_text_is_unknown_and_never_passed(self):
        api()
        for text in NOT_STATES:
            with self.subTest(state=text):
                item = report_of(entry(state=text))["tests"][0]
                self.assertEqual((item["outcome"], item["native_state"]), ("unknown", text))

    def test_state_that_is_missing_or_not_text_is_unknown_with_an_empty_native_state(self):
        rep = api()
        for value in NOT_TEXT:
            with self.subTest(state=value):
                item = rep.build_report(native(entry(state=value)))["tests"][0]
                self.assertEqual((item["outcome"], item["native_state"]), ("unknown", ""))
                self.assertIs(type(item["native_state"]), str)
        for text, outcome in (("Success", "passed"), ("Fail", "failed"), ("Skipped", "skipped"), ("NotRun", "not_run")):
            with self.subTest(state=text):  # near miss: text stays as written and keeps its outcome
                item = rep.build_report(native(entry(state=text)))["tests"][0]
                self.assertEqual((item["outcome"], item["native_state"]), (outcome, text))

    def test_run_of_entries_without_a_text_state_is_never_passed(self):
        api()
        bad = [entry("T.%d" % n, state=value) for n, value in enumerate(NOT_TEXT)]
        only_bad = report_of(*bad)
        self.assertEqual((only_bad["status"], only_bad["summary"]["passed"], only_bad["summary"]["unknown"]),
                         ("incomplete", 0, len(NOT_TEXT)))
        mixed = report_of(*bad, entry("T.ok"))  # one entry that did pass does not make the run pass
        self.assertEqual((mixed["status"], mixed["summary"]["passed"]), ("incomplete", 1))
        self.assertEqual(report_of(entry("T.ok"))["status"], "passed")


class ReportContractTest(unittest.TestCase):
    """The report.json v1 table, the status rule, the summary, the native totals and the input checks."""

    def refuses(self, run):
        """The message of the `ValueError` (exactly that type) that `build_report` raises for `run`."""
        with self.assertRaises(ValueError) as caught:
            api().build_report(run)
        self.assertIs(type(caught.exception), ValueError)
        return str(caught.exception)

    def test_keys_constants_and_counts_follow_the_table(self):
        report = api().build_report(fixture("all_passed.json"))
        self.assertIs(type(report), dict)
        self.assertEqual(list(report), ["schema", "schema_version", "status", "source", "summary", "tests"])
        self.assertEqual((report["schema"], report["schema_version"], report["status"]),
                         ("ue-agent-qa.test-report", 1, "passed"))
        self.assertIs(type(report["schema_version"]), int)
        self.assertEqual(list(report["source"]), ["native_tool", "native_totals", "native_totals_mismatch"])
        self.assertEqual(report["source"]["native_tool"], TOOL)
        self.assertEqual(list(report["source"]["native_totals"]), ["passed", "failed", "skipped", "total"])
        self.assertIs(report["source"]["native_totals_mismatch"], False)
        self.assertEqual(list(report["summary"]), list(ZEROS) + ["duration_s"])
        self.assertEqual(report["summary"], dict(ZEROS, total=3, passed=3, duration_s=0.875))
        self.assertEqual(list(report["tests"][0]),
                         ["name", "outcome", "native_state", "duration_s", "errors", "warnings"])
        self.assertEqual([t["name"] for t in report["tests"]],
                         ["Project.Gameplay.Alpha", "Project.Gameplay.Mid", "Project.Gameplay.Zeta"])

    def test_tests_are_ordered_by_name_in_code_order(self):
        report = report_of(entry("b.x"), entry("B.x"), entry("a.x"), entry("A.x"))
        self.assertEqual([t["name"] for t in report["tests"]], ["A.x", "B.x", "a.x", "b.x"])

    def test_status_follows_the_rule_of_the_table(self):
        api()
        for states, status in STATUS:
            with self.subTest(states=states):
                run = report_of(*[entry("T.%d" % n, state=state) for n, state in enumerate(states)])
                self.assertEqual(run["status"], status)

    def test_empty_run_is_no_results(self):
        report = api().build_report(fixture("empty.json"))
        self.assertEqual((report["status"], report["tests"]), ("no_results", []))
        self.assertEqual(report["summary"], dict(ZEROS, duration_s=0.0))

    def test_unknown_state_is_red_and_the_run_is_not_passed(self):
        report = api().build_report(fixture("unknown_state.json"))
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual([(t["name"], t["outcome"], t["native_state"]) for t in report["tests"]],
                         [("Project.Net.Connect", "passed", "Success"), ("Project.Net.Handshake", "unknown", ""),
                          ("Project.Net.Retry", "unknown", "Succes")])
        self.assertEqual(report["summary"], dict(ZEROS, total=3, passed=1, unknown=2, duration_s=0.35))

    def test_diverging_native_totals_are_copied_and_flagged(self):
        report = api().build_report(fixture("totals_mismatch.json"))
        self.assertEqual(report["source"]["native_totals"], {"passed": 3, "failed": 0, "skipped": 0, "total": 3})
        self.assertIs(report["source"]["native_totals_mismatch"], True)
        self.assertEqual(report["status"], "failed")  # the entries decide, not the native counters
        self.assertEqual(report["summary"], dict(ZEROS, total=2, passed=1, failed=1, duration_s=0.3))

    def test_mismatch_is_true_when_any_one_total_differs_and_false_otherwise(self):
        rep = api()
        for key in ("passed", "failed", "skipped", "total"):
            with self.subTest(total=key):
                data = dict(fixture("mixed.json"))
                data[key] += 1
                self.assertIs(rep.build_report(data)["source"]["native_totals_mismatch"], True)
        for name in ("all_passed.json", "mixed.json", "unknown_state.json", "empty.json"):
            with self.subTest(fixture=name):  # not_run, in_progress and unknown count in no native total
                self.assertIs(rep.build_report(fixture(name))["source"]["native_totals_mismatch"], False)
        other_duration = rep.build_report(dict(fixture("mixed.json"), duration=99.0))
        self.assertIs(other_duration["source"]["native_totals_mismatch"], False)

    def test_status_comes_from_the_entries_and_never_from_the_native_counters(self):
        rep = api()
        for tests, fields, status, mismatch in TOTALS:
            run = native(*tests, **fields)
            with self.subTest(states=[t["state"] for t in tests], native=fields):
                report = rep.build_report(run)
                self.assertEqual((report["status"], report["source"]["native_totals_mismatch"]), (status, mismatch))
                self.assertEqual(report["summary"]["total"], len(tests))
                self.assertEqual(report["source"]["native_totals"],
                                 {key: run.get(key) for key in ("passed", "failed", "skipped", "total")})

    def test_durations_are_recomputed_rounded_floats(self):
        data = dict(native(entry("A.B", duration=1.23456), entry("A.C", duration=0.0004), entry("A.D", duration=2)),
                    duration=99.0)  # the native sum is ignored
        report = api().build_report(data)
        self.assertEqual([t["duration_s"] for t in report["tests"]], [1.235, 0.0, 2.0])
        self.assertTrue(all(type(t["duration_s"]) is float for t in report["tests"]))
        self.assertEqual(report["summary"]["duration_s"], 3.235)
        noisy = report_of(entry("A.B", duration=0.1), entry("A.C", duration=0.2))  # 0.1 + 0.2 is 0.30000000000000004
        self.assertEqual(noisy["summary"]["duration_s"], 0.3)
        tiny = report_of(*[entry("A.%d" % n, duration=0.0004) for n in range(3)])  # the sum is of rounded durations
        self.assertEqual(tiny["summary"]["duration_s"], 0.0)
        up = report_of(entry("A.B", duration=0.0006), entry("A.C", duration=0.0006))
        self.assertEqual(up["summary"]["duration_s"], 0.002)

    def test_input_that_is_not_a_run_raises_value_error_and_odd_but_valid_runs_are_accepted(self):
        rep = api()
        bad = [[], None, "text", 42, {}, {"tests": None}, {"tests": {}}, {"tests": "abc"}, {"tests": ["A.B"]},
               {"tests": [None]}, {"tests": [[]]}]
        for run in bad:
            with self.subTest(bad=run):
                self.refuses(run)
        extra = rep.build_report(dict(native(entry("A.B", extra=1)), unrelated=[1]))  # other keys are ignored
        self.assertEqual(list(extra["tests"][0]),
                         ["name", "outcome", "native_state", "duration_s", "errors", "warnings"])
        self.assertEqual(rep.build_report(native())["status"], "no_results")  # an empty list is valid
        bare = rep.build_report({"tests": [entry()]})  # native counters left out are `None`, which differs from a count
        self.assertEqual((bare["status"], bare["source"]["native_totals_mismatch"]), ("passed", True))

    def test_name_that_is_missing_empty_not_text_or_repeated_raises_value_error(self):
        rep = api()
        bad = [[entry(name=MISSING)], [entry(name="")], [entry(name=None)], [entry(name=7)], [entry(name=["A.B"])],
               [entry("A.B"), entry("A.B", state="Fail")]]
        for tests in bad:
            with self.subTest(tests=tests):
                self.refuses(native(*tests))
        # Names that differ only in case or length are distinct.
        ok = rep.build_report(native(entry("A.B"), entry("A.b"), entry("a.B"), entry("A.B.C")))
        self.assertEqual([t["name"] for t in ok["tests"]], ["A.B", "A.B.C", "A.b", "a.B"])

    def test_invalid_duration_raises_value_error_and_valid_ones_are_accepted(self):
        rep = api()
        bad = [MISSING, None, True, False, "0.5", [], {}, float("nan"), float("inf"), float("-inf"), -0.001, -1,
               10**400, -10**400]
        for value in bad:
            with self.subTest(duration=value):
                self.assertIn("Bad.Time", self.refuses(native(entry("Bad.Time", duration=value))))
        for value in (0, 0.0, 3, 1.5, 10**300):  # an integer that fits in a float is a number like any other
            with self.subTest(duration=value):
                item = rep.build_report(native(entry("A.B", duration=value)))["tests"][0]
                self.assertEqual((item["duration_s"], type(item["duration_s"])), (float(value), float))

    def test_errors_and_warnings_that_are_not_lists_of_text_raise_value_error(self):
        rep = api()
        for field in ("errors", "warnings"):
            for value in (None, "text", {}, 3, ["ok", 1], [None], [["ok"]]):
                with self.subTest(field=field, value=value):
                    self.assertIn("Bad.List", self.refuses(native(entry("Bad.List", **{field: value}))))
            for value, want in (([], []), (MISSING, []), (["ok", ""], ["ok", ""]), (["ok"], ["ok"])):
                with self.subTest(field=field, value=value):
                    item = rep.build_report(native(entry("A.B", **{field: value})))["tests"][0]
                    self.assertEqual(item[field], want)

    def test_the_error_names_the_first_invalid_entry_in_native_order(self):
        api()
        message = self.refuses(native(entry("Mid.Ok"), entry("Zeta.First", duration=-1),
                                      entry("Alpha.Second", errors="text")))
        self.assertIn("Zeta.First", message)
        self.assertNotIn("Alpha.Second", message)

    def test_errors_and_warnings_keep_native_order_repeats_and_every_item(self):
        rep = api()
        small = report_of(entry("A.B", state="Fail", errors=["z", "a", "same", "same"], warnings=["w2", "w1", "w2"]))
        self.assertEqual((small["tests"][0]["errors"], small["tests"][0]["warnings"]),
                         (["z", "a", "same", "same"], ["w2", "w1", "w2"]))
        for size in (10, 11, 20, 21, 50, 51, 100, 101, 500, 501, 1000, 1001, 1200):  # around the usual cut-offs
            errors, warnings = many("error", size), many("warning", size + 1)
            with self.subTest(size=size):
                run = native(entry("A.B", state="Fail", errors=errors, warnings=warnings))
                item = rep.build_report(run)["tests"][0]
                self.assertEqual(item["errors"], errors)
                self.assertEqual(item["warnings"], warnings)

    def test_dumps_report_is_indented_ascii_json_with_one_final_newline(self):
        report = report_of(entry("A.B", state="Fail", duration=0.5, errors=["café failed"], warnings=["w"]))
        text = api().dumps_report(report)
        self.assertTrue(text.startswith('{\n  "schema": "ue-agent-qa.test-report",\n  "schema_version": 1,\n'))
        self.assertTrue(text.endswith("}\n") and not text.endswith("\n\n") and text.isascii())
        self.assertIn("caf\\u00e9 failed", text)
        self.assertEqual(json.loads(text), report)

    def test_golden_report_for_the_mixed_run(self):
        report = api().build_report(fixture("mixed.json"))
        self.assertEqual(api().dumps_report(report), read("mixed.report.json"))

    def test_json_inside_text_goes_through_parse_result_into_the_report(self):
        result = types.SimpleNamespace(is_complete=True, error="", value=read("json_in_text.json"))
        decoded = parse_result(result, "AutomationTestToolset.AutomationTestToolset", "GetTestResults")
        report = api().build_report(decoded)
        self.assertEqual((report["status"], [(t["name"], t["outcome"], t["errors"]) for t in report["tests"]]),
                         ("failed", [("QADemoFixtures.Fail", "failed", ["Intentional failure"]),
                                     ("QADemoFixtures.Pass", "passed", [])]))


class DeterminismTest(unittest.TestCase):
    """The same run gives the same bytes, whatever the native order."""

    def test_same_input_and_any_native_order_give_the_same_bytes(self):
        rep = api()
        data = fixture("mixed.json")

        def bytes_of(native_run):
            return rep.dumps_report(rep.build_report(native_run))

        want = bytes_of(data)
        self.assertEqual(bytes_of(data), want)
        for label, order in (("reversed", data["tests"][::-1]), ("rotated", data["tests"][3:] + data["tests"][:3])):
            with self.subTest(order=label):
                self.assertEqual(bytes_of(dict(data, tests=order)), want)
        self.assertNotEqual(bytes_of(fixture("all_passed.json")), want)  # a different run does change the bytes


if __name__ == "__main__":
    unittest.main()
