"""Test report tools: report the last native test run and compare two reports.

The run is read only through the native ``GetTestResults`` (``AutomationTestToolset.h:75-79``); running tests
is left to the agent. The report itself is ``core.report`` (pure).
"""
import json
import os

import unreal

import toolset_registry

from ..core import ids, report
from . import _paths
from ._native import call_native

_AUTOMATION = "AutomationTestToolset.AutomationTestToolset"


def _reports_dir():
    return os.path.join(_paths.saved_dir(), "UEAgentQA", "reports")


def _load(report_id):
    path = os.path.join(_reports_dir(), report_id, "report.json")
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ValueError("report %s cannot be read: %s" % (report_id, exc)) from None
    found = (data.get("schema"), data.get("schema_version")) if isinstance(data, dict) else None
    if found != (report.SCHEMA, report.SCHEMA_VERSION):
        raise ValueError("report %s is not %s version %d" % (report_id, report.SCHEMA, report.SCHEMA_VERSION))
    return data


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as handle:  # line ends as they are, on any system
        handle.write(text)
    return os.path.relpath(path, _paths.project_dir()).replace(os.sep, "/")


@unreal.uclass()
class TestReportTools(unreal.ToolsetDefinition):
    """Report of the last native test run, and comparison of two reports."""

    @toolset_registry.tool_call
    @staticmethod
    def report_last_run(label: str = "") -> str:
        """Write the report of the last test run started by the native RunTests tool. [access: READ]

        Reads the run through ``GetTestResults`` only and writes ``report.json`` and ``junit.xml``, the same bytes
        for the same run, to ``<Project>/Saved/UEAgentQA/reports/<report_id>/``. A run started another way, such
        as from the console, comes back as ``no_results``.

        Args:
            label: optional, lowercase letters, digits, ``_`` and ``-``, 1 to 32 characters; checked before
                anything is read or written, returned as ``label`` and never stored, in the files or elsewhere.

        Returns:
            JSON with ``summary``, ``status``, ``report_id``, ``evidence_dir``, ``counts`` and ``label``, the
                label as given (``""`` without one) and stored nowhere.
        """
        if label != "":
            ids.validate_label(label)
        built = report.build_report(call_native(_AUTOMATION, "GetTestResults", {}))
        texts = {"report.json": report.dumps_report(built), "junit.xml": report.junit_xml(built)}
        report_id, run_dir = _paths._reserve_run(_reports_dir())
        files = [_write(os.path.join(run_dir, name), text) for name, text in texts.items()]
        counts, status = built["summary"], built["status"]
        summary = "%s: %d passed, %d failed of %d tests" % (status, counts["passed"], counts["failed"], counts["total"])
        return json.dumps({"summary": summary, "status": status, "report_id": report_id,
                           "evidence_dir": os.path.dirname(files[0]), "counts": counts, "label": label})

    @toolset_registry.tool_call
    @staticmethod
    def compare_reports(base_report_id: str, head_report_id: str) -> str:
        """Compare two reports written by ``report_last_run``. [access: READ]

        Writes ``<Project>/Saved/UEAgentQA/reports/<head>/compare-<base>.json`` with ``counts`` and the lists
        ``regressed``, ``fixed``, ``still_failing``, ``new_failures``, ``added``, ``removed``, ``unchanged`` and
        ``other_changes``. An invalid id, an absent report or a report of another schema or version is refused,
        naming the id, before anything is written.

        Args:
            base_report_id: ``report_id`` of the earlier run.
            head_report_id: ``report_id`` of the later run.

        Returns:
            JSON with ``summary``, ``counts`` and ``file``.
        """
        base_id, head_id = ids.validate_run_id(base_report_id), ids.validate_run_id(head_report_id)
        lists = report.compare(_load(base_id), _load(head_id))
        counts = {key: len(lists[key]) for key in report.COMPARE_LISTS}
        data = {"schema": "ue-agent-qa.test-report-compare", "schema_version": 1, "base": base_id, "head": head_id,
                "counts": counts, **{key: lists[key] for key in report.COMPARE_LISTS}}
        path = _write(os.path.join(_reports_dir(), head_id, "compare-%s.json" % base_id),
                      json.dumps(data, indent=2) + "\n")
        summary = "%s to %s: %d regressed, %d fixed, %d new failures" % (
            base_id, head_id, counts["regressed"], counts["fixed"], counts["new_failures"])
        return json.dumps({"summary": summary, "counts": counts, "file": path})
