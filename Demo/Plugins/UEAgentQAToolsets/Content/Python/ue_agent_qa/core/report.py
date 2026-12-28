"""Test report v1 of the native ``GetTestResults`` run, with the standard library only.

``build_report`` normalises the run (entries ordered by name, states mapped to outcomes, totals
recounted), ``dumps_report`` and ``junit_xml`` give the text of ``report.json`` and ``junit.xml``,
and ``compare`` splits two reports by class: green {passed}, red {failed, unknown, in_progress},
neutral {skipped, not_run}. Only ``Success`` is ``passed``, and the same run gives the same bytes.
"""
import json
import math
import re
import xml.etree.ElementTree as ET

SCHEMA = "ue-agent-qa.test-report"
SCHEMA_VERSION = 1
NATIVE_TOOL = "AutomationTestToolset.AutomationTestToolset.GetTestResults"
OUTCOMES = ("passed", "failed", "skipped", "not_run", "in_progress", "unknown")
NATIVE_TOTALS = ("passed", "failed", "skipped", "total")
RED = ("failed", "unknown", "in_progress")
COMPARE_LISTS = ("regressed", "fixed", "still_failing", "new_failures", "added", "removed", "unchanged",
                 "other_changes")
_STATES = {"success": "passed", "fail": "failed", "skipped": "skipped", "notrun": "not_run",
           "inprocess": "in_progress"}
_NOT_XML_1_0 = re.compile("[^\t\n\r\x20-\U0000d7ff\U0000e000-\U0000fffd\U00010000-\U0010ffff]")
_CITED = 200  # characters of a value cited in a refusal message; the report itself is never cut


def build_report(native):
    """Report v1 of a decoded ``GetTestResults`` run; the entries decide, not the native counters.

    A state that is missing or not text is ``unknown`` with an empty ``native_state``; errors and
    warnings keep every native item, in native order.

    Raises:
        ValueError: the run is not an object with a ``tests`` list, an entry is not an object, a
            test name is missing, empty, not text or repeated, a duration is missing, boolean, not
            a finite number (an integer too large for a float included) or negative, or errors or
            warnings are present but not a list of text. Entries are checked in native order and
            the message names the first invalid one (an entry that is not an object by position and
            type), with each cited value cut to 200 characters; no partial report is returned.
    """
    if not isinstance(native, dict) or not isinstance(native.get("tests"), list):
        raise ValueError("the native run must be an object with a 'tests' list")
    tests, names = [], set()
    for position, item in enumerate(native["tests"]):  # native order, so the first invalid entry is the one named
        if not isinstance(item, dict):
            raise ValueError("tests[%d] must be an object, got %s" % (position, _cited(type(item).__name__, str)))
        test = _entry(item)
        if test["name"] in names:
            raise ValueError("test names must be unique, %s is repeated" % _cited(test["name"]))
        names.add(test["name"])
        tests.append(test)
    tests.sort(key=lambda test: test["name"])
    summary = {"total": len(tests)}
    summary.update((outcome, sum(test["outcome"] == outcome for test in tests)) for outcome in OUTCOMES)
    summary["duration_s"] = round(math.fsum(test["duration_s"] for test in tests), 3)
    totals = {key: native.get(key) for key in NATIVE_TOTALS}
    source = {"native_tool": NATIVE_TOOL, "native_totals": totals,
              "native_totals_mismatch": any(totals[key] != summary[key] for key in NATIVE_TOTALS)}
    return {"schema": SCHEMA, "schema_version": SCHEMA_VERSION, "status": _status(summary),
            "source": source, "summary": summary, "tests": tests}


def dumps_report(report):
    """Text of ``report.json``: indented by 2, ASCII only, one final newline."""
    return json.dumps(report, indent=2, ensure_ascii=True) + "\n"


def junit_xml(report):
    """Text of ``junit.xml``; a character outside XML 1.0 becomes U+FFFD here, never in the report."""
    summary = report["summary"]
    counts = {"tests": summary["total"], "failures": summary["failed"],
              "errors": summary["in_progress"] + summary["unknown"], "skipped": summary["skipped"] + summary["not_run"]}
    attrs = dict({key: str(value) for key, value in counts.items()}, time="%.3f" % summary["duration_s"])
    root = ET.Element("testsuites", {"name": "ue-agent-qa", **attrs})
    suite = ET.SubElement(root, "testsuite", {"name": "UnrealAutomation", **attrs})
    for test in report["tests"]:
        _testcase(suite, test)
    ET.indent(root, space="  ")
    text = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
    return _NOT_XML_1_0.sub("\U0000fffd", text)  # ElementTree escapes markup, not characters outside XML 1.0


def compare(base, head):
    """The eight lists of two reports, in code order; ``new_failures`` aside, each name is in exactly one."""
    was = {test["name"]: test["outcome"] for test in base["tests"]}
    now = {test["name"]: test["outcome"] for test in head["tests"]}
    lists = {key: [] for key in COMPARE_LISTS}
    for name in sorted(was.keys() & now.keys()):
        key = _change(was[name], now[name])
        lists[key].append({"name": name, "base": was[name], "head": now[name]} if key == "other_changes" else name)
    lists["added"] = sorted(now.keys() - was.keys())
    lists["new_failures"] = [name for name in lists["added"] if now[name] in RED]
    lists["removed"] = sorted(was.keys() - now.keys())
    return lists


def _entry(item):
    name = item.get("name")
    if not isinstance(name, str) or not name:
        raise ValueError("a test name must be non-empty text, got %s" % _cited(name))
    duration = item.get("duration")
    try:  # an integer too large for a float overflows here and is refused below like NaN
        seconds = float(duration) if type(duration) in (int, float) else math.nan
    except OverflowError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("%s: duration must be a finite number from 0, got %s" % (_cited(name, str), _cited(duration)))
    texts = {}
    for key in ("errors", "warnings"):
        value = item.get(key, [])
        if not isinstance(value, list) or not all(isinstance(text, str) for text in value):
            raise ValueError("%s: %s must be a list of text, got %s" % (_cited(name, str), key, _cited(value)))
        texts[key] = list(value)
    state = item.get("state")
    native_state = state if isinstance(state, str) else ""
    key = native_state.lower().replace(" ", "").replace("_", "")
    return {"name": name, "outcome": _STATES.get(key, "unknown"), "native_state": native_state,
            "duration_s": round(seconds, 3), "errors": texts["errors"], "warnings": texts["warnings"]}


def _cited(value, text=repr):
    """``text(value)`` for a refusal message, cut to the first 197 characters and ``...`` above 200."""
    try:
        shown = text(value)
    except (ValueError, RecursionError):  # an integer too large to turn into text, or a value nested too deep
        return "<%s too large to show>" % type(value).__name__
    return shown if len(shown) <= _CITED else shown[:_CITED - 3] + "..."


def _testcase(suite, test):
    group, dot, short = test["name"].rpartition(".")
    classname, name = (group, short) if dot else ("UnrealAutomation", test["name"])
    case = ET.SubElement(suite, "testcase", classname=classname, name=name, time="%.3f" % test["duration_s"])
    native_state = "native state: %s" % test["native_state"]
    if test["outcome"] == "failed":
        errors = test["errors"]  # without errors, the "" text below still writes an empty element
        ET.SubElement(case, "failure", message=errors[0] if errors else native_state).text = "\n".join(errors)
    elif test["outcome"] in ("skipped", "not_run"):
        ET.SubElement(case, "skipped", message=native_state)
    elif test["outcome"] != "passed":
        ET.SubElement(case, "error", message=native_state)
    if test["warnings"]:
        ET.SubElement(case, "system-out").text = "\n".join(test["warnings"])


def _change(was, now):
    if was in RED:
        return "still_failing" if now in RED else "fixed" if now == "passed" else "other_changes"
    if now in RED:
        return "regressed"
    return "unchanged" if now == was else "other_changes"


def _status(summary):
    if not summary["total"]:
        return "no_results"
    if summary["failed"]:
        return "failed"
    if summary["not_run"] + summary["in_progress"] + summary["unknown"] or not summary["passed"]:
        return "incomplete"
    return "passed"
