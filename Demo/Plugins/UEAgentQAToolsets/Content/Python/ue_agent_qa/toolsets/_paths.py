"""Where evidence goes: ``<Project>/Saved/UEAgentQA/{visual,reports,audits}/<run_id>/``.

Directories come from ``unreal.SystemLibrary`` (``GetProjectDirectory`` and
``GetProjectSavedDirectory``, ``Runtime/Engine/Classes/Kismet/KismetSystemLibrary.h:229-239``).
``run_id`` is checked by ``core.ids`` before it becomes part of a path.
"""
import os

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
