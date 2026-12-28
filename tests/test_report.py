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
  - `junit_xml(report)` gives the text of `junit.xml`: the XML 1.0 declaration, `testsuites` (name `ue-agent-qa`, then
    `tests`, `failures`, `errors`, `skipped`, `time`) with one `testsuite` (name `UnrealAutomation`, the same
    attributes), indented by 2. `failures` counts failed, `errors` in_progress plus unknown, `skipped` skipped plus
    not_run, `time` is `%.3f`. One `testcase` per test in report order: `classname` up to the last dot and `name`
    after it (`UnrealAutomation` and the whole name without a dot), `time`. Failed has a `failure` whose message is
    the first error and whose text is every error, one per line (message `native state: <state>` without errors);
    skipped and not_run have `skipped`, in_progress and unknown have `error`, both with `native state: <state>`;
    every warning, one per line, is the `system-out`. Nothing is cut. A character outside XML 1.0 becomes U+FFFD in
    the XML only. The same report gives the same bytes.
  - `compare(base, head)` takes two reports and gives lists of names in code order. Green is passed, red is failed,
    unknown or in_progress, neutral is skipped or not_run. A name in both is in exactly one of `still_failing` (red
    in both), `fixed` (red, then green), `regressed` (not red, then red), `unchanged` (same outcome, not red) and
    `other_changes` (the rest, as `{name, base, head}`). A name only in head is in `added`, and in `new_failures` too
    when red; a name only in base is in `removed`.
  - A refusal of `build_report` cites a value with at most 200 characters (the first 197 and `...`) and a value that
    Python will not turn into text as `<T too large to show>`, with `T` the type name; no message passes 500
    characters. An entry that is not an object is refused by position and type before its name is read, and a
    repeated name is invalid at its second occurrence, so the first invalid entry in native order is the one named.
Each test imports the module itself, so each fails on its own while the module does not exist.

Deliberately not fixed (the contract is silent, or no source was read for it): a name that is only blank; `tests`,
`errors` or `warnings` given as a tuple or another sequence; a negative zero duration; white space other than the
space inside a state; the words of an error message beyond the test name, the position, the type, the forms above
and two anchors (`: duration` after a cited name, `is repeated` after a repeated one); the spelling of the states
the engine really writes (the fixtures use both spellings where the state map covers both); whether the input is
left as it was; a final newline of the XML; the keys of the `compare` result beyond the eight lists (`counts`
included); what `junit_xml` writes for a passed test that carries errors.
Positives and near-miss negatives in similar number.
"""
import importlib
import json
import os
import types
import unittest
import xml.etree.ElementTree as ET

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


RESULT = {"Success": None, "Fail": "failure", "Skipped": "skipped", "Not Run": "skipped", "NotRun": "skipped",
          "InProcess": "error", "In Process": "error", "Mystery": "error", "": "error", "Succes": "error",
          "Failed": "error"}
TRICKY = ["a<b & \"c\">d 'e'", "R&amp;D"]
INVALID = ["\x00", "\x01", "\x08", "\x0b", "\x0c", "\x0e", "\x1f", "\ud800", "\udfff", "\ufffe", "\uffff"]
VALID = "\t\x20\x7f\x85\ud7ff\ue000\ufffd\U00010000\U0001f600\U0010ffff"
HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n<testsuites name="ue-agent-qa" %s>\n'
        '  <testsuite name="UnrealAutomation" %s>\n')


def junit(*entries):
    return api().junit_xml(report_of(*entries))


def cases_of(xml):
    return ET.fromstring(xml).findall("testsuite/testcase")


def triple(case):  # failure message, failure text and system-out text of a case
    return case[0].get("message"), case[0].text, case[1].text


class JUnitTest(unittest.TestCase):
    """Standard library ElementTree, two-space indentation, the XML 1.0 declaration first."""

    def test_header_root_suite_and_cases_come_first_with_attributes_in_order(self):
        xml = api().junit_xml(api().build_report(fixture("all_passed.json")))
        attrs = 'tests="3" failures="0" errors="0" skipped="0" time="0.875"'
        self.assertTrue(xml.startswith(HEAD % (attrs, attrs)), xml[:300])
        self.assertEqual([(c.get("classname"), c.get("name"), c.get("time")) for c in cases_of(xml)],
                         [("Project.Gameplay", "Alpha", "0.500"), ("Project.Gameplay", "Mid", "0.125"),
                          ("Project.Gameplay", "Zeta", "0.250")])

    def test_suite_counts_combine_the_states_as_the_mapping_says(self):
        states = ["Success", "Fail", "Skipped", "Not Run", "InProcess", "Mystery", ""]
        root = ET.fromstring(junit(*[entry("A.T%d" % n, state=s, duration=0.25) for n, s in enumerate(states)]))
        want = {"name": "ue-agent-qa", "tests": "7", "failures": "1", "errors": "3", "skipped": "2", "time": "1.750"}
        self.assertEqual(list(root.attrib.items()), list(want.items()))
        self.assertEqual(root.find("testsuite").attrib, dict(want, name="UnrealAutomation"))
        empty = ET.fromstring(api().junit_xml(api().build_report(fixture("empty.json"))))
        self.assertEqual((empty.get("tests"), empty.get("time"), len(empty.findall("testsuite")),
                          len(empty.findall("testsuite/testcase"))), ("0", "0.000", 1, 0))

    def test_classname_is_up_to_the_last_dot_and_name_is_what_follows(self):
        cases = cases_of(junit(entry("Project.Editor.Smoke.Case"), entry("QADemoFixtures.Pass"), entry("Standalone")))
        self.assertEqual([(c.get("classname"), c.get("name")) for c in cases],
                         [("Project.Editor.Smoke", "Case"), ("QADemoFixtures", "Pass"),
                          ("UnrealAutomation", "Standalone")])

    def test_each_state_maps_to_its_result_element(self):
        api()
        for text, tag in RESULT.items():
            with self.subTest(state=text):
                case = cases_of(junit(entry("A.B", state=text)))[0]
                self.assertEqual([(c.tag, c.get("message"), (c.text or "").strip()) for c in case],
                                 [] if tag is None else [(tag, "native state: " + text, "")])

    def test_failure_has_first_error_as_message_every_error_as_text_and_warnings_follow(self):
        cases = cases_of(junit(entry("A.B", state="Fail", duration=0.1, errors=["first", "second", "third"],
                                     warnings=["w1", "w2"]),
                               entry("A.C", state="Fail", errors=["only"]), entry("A.D", warnings=["w3"]),
                               entry("A.E")))
        self.assertEqual([[(c.tag, c.get("message"), c.text) for c in case] for case in cases],
                         [[("failure", "first", "first\nsecond\nthird"), ("system-out", None, "w1\nw2")],
                          [("failure", "only", "only")], [("system-out", None, "w3")], []])

    def test_every_error_and_warning_is_kept_whole_without_a_cut(self):
        api()
        for size in (1001, 1200):  # above the usual cut-offs: 10, 20, 50, 100, 500 and 1,000
            errors, warnings = many("error", size), many("warning", size)
            with self.subTest(size=size):
                case = cases_of(junit(entry("A.B", state="Fail", errors=errors, warnings=warnings)))[0]
                self.assertEqual((case[0].get("message"), case[0].text, case[1].text),
                                 (errors[0], "\n".join(errors), "\n".join(warnings)))

    def test_markup_characters_are_escaped_and_survive_a_round_trip(self):
        api()
        for text in TRICKY:
            with self.subTest(text=text):
                xml = junit(entry("A.B", state="Fail", errors=[text], warnings=[text]), entry("A.C", state=text),
                            entry("X." + text))
                cases = cases_of(xml)
                self.assertEqual(triple(cases[0]), (text,) * 3)
                self.assertEqual(cases[1][0].get("message"), "native state: " + text)
                self.assertEqual((cases[2].get("classname"), cases[2].get("name")), ("X", text))
                self.assertNotIn(text, xml)

    def test_characters_outside_xml_1_0_become_replacement_in_the_xml_only(self):
        rep = api()
        for char in INVALID:
            with self.subTest(char=repr(char)):
                text = "bad%sdata" % char
                report = report_of(entry("A.B", state="Fail", errors=[text], warnings=[text]),
                                   entry("A.C", state="Odd" + char), entry("A.D" + char))
                xml = rep.junit_xml(report)
                cases = cases_of(xml)
                self.assertEqual(triple(cases[0]), ("bad\ufffddata",) * 3)
                self.assertEqual(cases[1][0].get("message"), "native state: Odd\ufffd")
                self.assertEqual((cases[2].get("classname"), cases[2].get("name")), ("A", "D\ufffd"))
                self.assertNotIn(char, xml)
                self.assertEqual(json.loads(rep.dumps_report(report))["tests"][0]["errors"], [text])  # JSON keeps it

    def test_characters_valid_in_xml_1_0_are_kept(self):
        text = "ok" + VALID + "end"
        case = cases_of(junit(entry("A.B", state="Fail", errors=[text], warnings=[text])))[0]
        self.assertEqual(triple(case), (text,) * 3)
        self.assertEqual(cases_of(junit(entry("A.B", state="Fail", errors=["a\rb"])))[0][0].get("message"), "a\rb")

    def test_a_carriage_return_in_the_text_of_an_element_is_kept_as_it_is(self):
        # ElementTree writes a carriage return in an attribute as `&#13;`, so only the element text shows it
        xml = junit(entry("A.B", state="Fail", errors=["a\rb"]))
        self.assertIn("a\rb", xml)
        self.assertNotIn("a\ufffdb", xml)

    def test_golden_junit_for_the_mixed_run(self):
        xml = api().junit_xml(api().build_report(fixture("mixed.json")))
        self.assertEqual(xml.removesuffix("\n"), read("mixed.junit.xml").removesuffix("\n"))


class JUnitDeterminismTest(unittest.TestCase):
    """The same report gives the same `junit.xml` bytes, whatever the native order."""

    def test_same_report_and_any_native_order_give_the_same_xml(self):
        rep = api()
        data = fixture("mixed.json")

        def xml_of(native_run):
            return rep.junit_xml(rep.build_report(native_run))

        want, report = xml_of(data), rep.build_report(data)
        self.assertEqual((rep.junit_xml(report), rep.junit_xml(report)), (want, want))
        for label, order in (("reversed", data["tests"][::-1]), ("rotated", data["tests"][3:] + data["tests"][:3])):
            with self.subTest(order=label):
                self.assertEqual(xml_of(dict(data, tests=order)), want)
        self.assertNotEqual(xml_of(fixture("all_passed.json")), want)  # a different run does change the bytes


LISTS = ["regressed", "fixed", "still_failing", "new_failures", "added", "removed", "unchanged", "other_changes"]
BOTH = ["still_failing", "fixed", "regressed", "unchanged", "other_changes"]
OUTCOMES = ["passed", "failed", "unknown", "in_progress", "skipped", "not_run"]
NATIVE_OF = {"passed": "Success", "failed": "Fail", "unknown": "Mystery", "in_progress": "InProcess",
             "skipped": "Skipped", "not_run": "NotRun"}
U, R, F, S, O = "unchanged", "regressed", "fixed", "still_failing", "other_changes"
GRID = {  # base outcome -> list where each head outcome (OUTCOMES order) lands
    "passed": [U, R, R, R, O, O], "failed": [F, S, S, S, O, O], "unknown": [F, S, S, S, O, O],
    "in_progress": [F, S, S, S, O, O], "skipped": [O, R, R, R, U, O], "not_run": [O, R, R, R, O, U],
}


def run_of(outcome_by_name):
    return report_of(*[entry(name, state=NATIVE_OF[outcome]) for name, outcome in outcome_by_name.items()])


def names(result, key):
    return [item["name"] if isinstance(item, dict) else item for item in result[key]]


class CompareTest(unittest.TestCase):
    """Green is passed, red is failed, unknown or in_progress, neutral is skipped or not_run."""

    def test_new_failure_in_head_is_listed_as_added_and_new_failure(self):
        rep = api()
        base = run_of({"QADemoFixtures.Pass": "passed"})
        head = run_of({"QADemoFixtures.Pass": "passed", "QADemoFixtures.Fail": "failed"})
        result = rep.compare(base, head)
        self.assertEqual({key: result[key] for key in LISTS},
                         {"regressed": [], "fixed": [], "still_failing": [], "new_failures": ["QADemoFixtures.Fail"],
                          "added": ["QADemoFixtures.Fail"], "removed": [], "unchanged": ["QADemoFixtures.Pass"],
                          "other_changes": []})
        back = rep.compare(head, base)
        self.assertEqual((back["removed"], back["added"], back["new_failures"], back["unchanged"]),
                         (["QADemoFixtures.Fail"], [], [], ["QADemoFixtures.Pass"]))

    def test_every_pair_of_outcomes_lands_in_exactly_one_list(self):
        rep = api()
        for base_outcome in OUTCOMES:
            for head_outcome, expected in zip(OUTCOMES, GRID[base_outcome]):
                with self.subTest(base=base_outcome, head=head_outcome):
                    result = rep.compare(run_of({"T.A": base_outcome}), run_of({"T.A": head_outcome}))
                    self.assertEqual([key for key in BOTH if names(result, key) == ["T.A"]], [expected])
                    self.assertEqual(sum(len(result[key]) for key in BOTH), 1)
                    self.assertEqual((result["added"], result["removed"], result["new_failures"]), ([], [], []))
                    if expected == O:
                        self.assertEqual(result[O], [{"name": "T.A", "base": base_outcome, "head": head_outcome}])

    def test_only_head_is_added_and_only_the_red_ones_are_new_failures(self):
        rep = api()
        for outcome in OUTCOMES:
            with self.subTest(outcome=outcome):
                grown = rep.compare(run_of({"K": "passed"}), run_of({"K": "passed", "N": outcome}))
                red = outcome in ("failed", "unknown", "in_progress")
                self.assertEqual((grown["added"], grown["new_failures"]), (["N"], ["N"] if red else []))
                self.assertEqual((grown[U], grown["removed"], grown[R]), (["K"], [], []))
                shrunk = rep.compare(run_of({"K": "passed", "G": outcome}), run_of({"K": "passed"}))
                self.assertEqual((shrunk["removed"], shrunk["added"], shrunk["new_failures"]), (["G"], [], []))

    def test_the_seven_lists_partition_the_names_of_both_runs_and_are_in_code_order(self):
        was = {"a": "failed", "b": "failed", "c": "passed", "d": "passed", "e": "skipped", "f": "unknown",
               "gone": "failed", "Gone": "passed", "n": "passed", "N": "passed"}
        now = {"a": "failed", "b": "passed", "c": "failed", "d": "passed", "e": "not_run", "f": "skipped",
               "new": "failed", "New": "failed", "n": "failed", "N": "failed"}
        result = api().compare(run_of(was), run_of(now))
        covered = sum((names(result, key) for key in BOTH + ["added", "removed"]), [])
        self.assertEqual(sorted(covered), sorted(was.keys() | now.keys()))  # each name of the union, in one list only
        self.assertEqual({key: names(result, key) for key in LISTS},
                         {R: ["N", "c", "n"], F: ["b"], S: ["a"], "new_failures": ["New", "new"],
                          "added": ["New", "new"], "removed": ["Gone", "gone"], U: ["d"], O: ["e", "f"]})

    def test_lists_are_in_code_order_for_reports_whose_tests_are_not(self):
        ids = ["%02d" % n for n in range(10)]  # ten names a list, so the order of a set cannot be right by luck
        base = run_of({p + i: "passed" for p in "BC" for i in ids})
        head = run_of({p + i: "failed" for p in "CH" for i in ids})
        result = api().compare(*[dict(run, tests=run["tests"][::-1]) for run in (base, head)])  # reverse code order
        want = {"regressed": "C", "added": "H", "new_failures": "H", "removed": "B"}
        self.assertEqual({k: names(result, k) for k in want}, {k: [p + i for i in ids] for k, p in want.items()})


BIG = "x" * 20000
HUGE = 10**4301  # 4,302 digits: two above the 4,300 that Python still turns into text
LONG = "Long." + BIG


class RefusalMessageTest(unittest.TestCase):
    """The refusal names the first invalid entry in native order, cites values up to a limit and stays short."""

    refuses = ReportContractTest.refuses  # the message of the `ValueError` (exactly that type) for a run

    def test_duration_that_is_a_huge_integer_names_the_test_and_is_never_turned_into_text(self):
        api()
        for value in (HUGE, -HUGE):
            with self.subTest(bits=value.bit_length(), negative=value < 0):
                message = self.refuses(native(entry("Huge.Time", duration=value)))
                self.assertIn("Huge.Time", message)
                self.assertIn("<int too large to show>", message)
                self.assertLessEqual(len(message), 500)
        for value in (10**4299, -10**4299):  # near miss: 4,300 digits still turn into text, and are cut in the message
            with self.subTest(near_miss_negative=value < 0):
                message = self.refuses(native(entry("Huge.Time", duration=value)))
                self.assertIn("Huge.Time", message)
                self.assertLessEqual(len(message), 500)

    def test_entry_that_is_not_an_object_is_refused_by_position_and_type_not_by_name(self):
        api()
        for item in ("A.B", None, [], 7, 1.5):
            for position in (0, 1, 2):
                tests = [entry("A.%d" % n) for n in range(3)]
                tests[position] = item
                with self.subTest(item=item, position=position):
                    message = self.refuses({"tests": tests})
                    self.assertIn("tests[%d]" % position, message)
                    self.assertIn(type(item).__name__, message)
                    self.assertNotIn("name", message.lower())
        message = self.refuses({"tests": [entry("A.B"), [], 7]})  # only the first invalid entry is named
        self.assertEqual(("tests[1]" in message, "tests[2]" in message), (True, False))
        for bad in ({}, entry(name=""), entry(name=7), entry(name=None)):  # near miss: an object keeps the name message
            with self.subTest(entry=bad):
                self.assertIn("name", self.refuses({"tests": [entry("A.B"), bad]}).lower())

    def test_long_names_and_values_are_cited_up_to_a_limit_and_the_message_stays_within_500(self):
        api()
        runs = {"repeated name": native(entry(LONG), entry(LONG)), "bad duration": native(entry(LONG, duration=-1)),
                "bad duration text": native(entry(LONG, duration=BIG)), "bad errors": native(entry(LONG, errors=BIG)),
                "bad warnings": native(entry(LONG, warnings=[BIG, 1])),
                "name that is a list": native(entry(name=[BIG])),
                "entry of a type with a long name": {"tests": [type("W" * 20000, (), {})()]}}
        for label, run in runs.items():
            with self.subTest(label):
                message = self.refuses(run)
                self.assertLessEqual(len(message), 500)
                self.assertNotIn("x" * 250, message)
        cut = LONG[:197] + "..."  # the name as text; the repeated name is cited by `repr`, with its quote in the 197
        self.assertIn(cut + ": duration", self.refuses(runs["bad duration"]))
        self.assertIn(repr(LONG)[:197] + "... is repeated", self.refuses(runs["repeated name"]))
        for size, cited in ((200, "N" * 200), (201, "N" * 197 + "...")):  # near miss: whole at the limit, cut one above
            self.assertIn(cited + ": duration", self.refuses(native(entry("N" * size, duration=-1))))
        short = "Short." + "y" * 140  # near miss: under the limit the name is cited whole, and the report is not cut
        for run in (native(entry(short), entry(short)), native(entry(short, duration=-1))):
            self.assertIn(short, self.refuses(run))
        item = report_of(entry(LONG, state="Fail", errors=[BIG], warnings=[BIG]))["tests"][0]
        self.assertEqual((item["name"], item["errors"], item["warnings"]), (LONG, [BIG], [BIG]))

    def test_a_cited_integer_too_large_for_text_is_shown_by_the_type_of_the_value(self):
        api()
        cases = [("duration", native(entry("T.A", duration=HUGE)), "T.A", "<int too large to show>"),
                 ("errors int", native(entry("T.A", errors=HUGE)), "T.A", "<int too large to show>"),
                 ("errors list", native(entry("T.A", errors=["ok", HUGE])), "T.A", "<list too large to show>"),
                 ("warnings nested", native(entry("T.A", warnings=[[HUGE]])), "T.A", "<list too large to show>"),
                 ("name int", {"tests": [entry(name=HUGE)]}, "", "<int too large to show>"),
                 ("name list", {"tests": [entry(name=[HUGE])]}, "", "<list too large to show>")]
        for label, run, test_name, shown in cases:
            with self.subTest(label):
                message = self.refuses(run)
                self.assertIn(test_name, message)
                self.assertIn(shown, message)
                self.assertLessEqual(len(message), 500)

    def test_a_value_nested_too_deep_to_show_is_cited_by_its_type_and_never_raises_recursion_error(self):
        api()
        deep = []
        for _ in range(100000):  # far past the recursion limit that `repr` obeys
            deep = [deep]
        cases = [("errors", native(entry("T.A", errors=deep)), "T.A"),
                 ("warnings", native(entry("T.A", warnings=deep)), "T.A"), ("name", {"tests": [entry(name=deep)]}, "")]
        for label, run, test_name in cases:
            with self.subTest(label):
                message = self.refuses(run)
                self.assertIn(test_name, message)
                self.assertIn("<list too large to show>", message)
                self.assertLessEqual(len(message), 500)
        shallow = [[[1]]]  # near miss: nested, but `repr` shows it, so it is cited as text
        message = self.refuses(native(entry("T.A", errors=shallow)))
        self.assertIn(repr(shallow), message)
        self.assertNotIn("too large to show", message)

    def test_a_repeated_name_and_another_invalid_entry_are_named_by_native_order(self):
        api()
        bad = entry("Z.Bad", duration=-1)
        for label, tests, named, other in (
                ("repeat first", [entry("A.B"), entry("A.B"), bad], "A.B", "Z.Bad"),
                ("invalid first", [bad, entry("A.B"), entry("A.B")], "Z.Bad", "A.B"),
                ("invalid between", [entry("A.B"), bad, entry("A.B")], "Z.Bad", "A.B"),
                ("repeat sorts last", [entry("Z.Dup"), entry("Z.Dup"), entry("A.B", duration=-1)], "Z.Dup", "A.B")):
            with self.subTest(label):
                message = self.refuses(native(*tests))
                self.assertIn(named, message)
                self.assertNotIn(other, message)


if __name__ == "__main__":
    unittest.main()
