"""Test report v1 of the native ``GetTestResults`` run, with the standard library only.

``build_report`` normalises the run (entries ordered by name, states mapped to outcomes, totals
recounted) and ``dumps_report`` gives the text of ``report.json``. Only ``Success`` is ``passed``,
and the same run gives the same bytes.
"""
import json
import math

SCHEMA = "ue-agent-qa.test-report"
SCHEMA_VERSION = 1
NATIVE_TOOL = "AutomationTestToolset.AutomationTestToolset.GetTestResults"
OUTCOMES = ("passed", "failed", "skipped", "not_run", "in_progress", "unknown")
NATIVE_TOTALS = ("passed", "failed", "skipped", "total")
_STATES = {"success": "passed", "fail": "failed", "skipped": "skipped", "notrun": "not_run",
           "inprocess": "in_progress"}


def build_report(native):
    """Report v1 of a decoded ``GetTestResults`` run; the entries decide, not the native counters.

    A state that is missing or not text is ``unknown`` with an empty ``native_state``; errors and
    warnings keep every native item, in native order.

    Raises:
        ValueError: the run is not an object with a ``tests`` list, an entry is not an object, a
            test name is missing, empty, not text or repeated, a duration is missing, boolean, not
            a finite number (an integer too large for a float included) or negative, or errors or
            warnings are present but not a list of text. Entries are checked in native order and
            the message names the first invalid one; no partial report is returned.
    """
    if not isinstance(native, dict) or not isinstance(native.get("tests"), list):
        raise ValueError("the native run must be an object with a 'tests' list")
    tests, names = [], set()
    for test in map(_entry, native["tests"]):  # native order, so the first invalid entry is the one named
        if test["name"] in names:
            raise ValueError("test names must be unique, %r is repeated" % test["name"])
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


def _entry(item):
    name = item.get("name") if isinstance(item, dict) else None
    if not isinstance(name, str) or not name:
        raise ValueError("a test name must be non-empty text, got %r" % (name,))
    duration = item.get("duration")
    try:  # an integer too large for a float overflows here and is refused below like NaN
        seconds = float(duration) if type(duration) in (int, float) else math.nan
    except OverflowError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("%s: duration must be a finite number from 0, got %r" % (name, duration))
    texts = {}
    for key in ("errors", "warnings"):
        value = item.get(key, [])
        if not isinstance(value, list) or not all(isinstance(text, str) for text in value):
            raise ValueError("%s: %s must be a list of text, got %r" % (name, key, value))
        texts[key] = list(value)
    state = item.get("state")
    native_state = state if isinstance(state, str) else ""
    key = native_state.lower().replace(" ", "").replace("_", "")
    return {"name": name, "outcome": _STATES.get(key, "unknown"), "native_state": native_state,
            "duration_s": round(seconds, 3), "errors": texts["errors"], "warnings": texts["warnings"]}


def _status(summary):
    if not summary["total"]:
        return "no_results"
    if summary["failed"]:
        return "failed"
    if summary["not_run"] + summary["in_progress"] + summary["unknown"] or not summary["passed"]:
        return "incomplete"
    return "passed"
