"""Where evidence goes: ``<Project>/Saved/UEAgentQA/{visual,reports,audits}/<run_id>/``.

Directories come from ``unreal.SystemLibrary`` (``GetProjectDirectory`` and
``GetProjectSavedDirectory``, ``Runtime/Engine/Classes/Kismet/KismetSystemLibrary.h:229-239``).
``run_id`` is checked by ``core.ids`` before it becomes part of a path.
"""
import os
from datetime import datetime, timezone

import unreal

from ..core import ids

EVIDENCE_KINDS = ("visual", "reports", "audits")


def project_dir():
    """Directory of the current project."""
    return unreal.SystemLibrary.get_project_directory()


def saved_dir():
    """Saved directory of the current project."""
    return unreal.SystemLibrary.get_project_saved_directory()


def evidence_dir(kind, run_id):
    """``<Saved>/UEAgentQA/<kind>/<run_id>``, without creating it."""
    if kind not in EVIDENCE_KINDS:
        raise ValueError("evidence kind must be one of %s, got %r" % (EVIDENCE_KINDS, kind))
    return os.path.join(saved_dir(), "UEAgentQA", kind, ids.validate_run_id(run_id))


def _reserve_run(kind_dir):
    """Create the run folder ``<kind_dir>/<run_id>``; an existing one gets the suffix -2, -3..."""
    stamp, index = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), 1
    while True:
        run_id = stamp if index == 1 else "%s-%d" % (stamp, index)
        run_dir = os.path.join(kind_dir, ids.validate_run_id(run_id))
        try:
            os.makedirs(run_dir)
        except FileExistsError:
            index += 1
            continue
        return run_id, run_dir
