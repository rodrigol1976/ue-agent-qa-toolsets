"""Evidence manifest v1: constants, digests and git HEAD resolution, with the standard library only.

The manifest is the envelope of a run: who produced it, the exact command and the integrity of
each file. Everything here is pure: no editor import and no process; the git commit is read
through a caller-supplied reader. A refusal is a ``ManifestError`` with a ``code`` from
``ERROR_CODES`` and a ``field``, the dotted path (``files.2.sha256``), or ``None`` when no path
applies; the message is ``"<code>"`` or ``"<code>: <field>"`` and never echoes a value.
"""
import hashlib
import json
import re

from ue_agent_qa.core import ids

SCHEMA = "ue-agent-qa.evidence-manifest"
SCHEMA_VERSION = 1
TOOL_NAME = "ue_agent_qa"
TOOLSET = "ue_agent_qa.toolsets.visual.VisualRegressionTools"
MAX_MANIFEST_BYTES = 65536
MAX_FILES = 16
MAX_FILE_BYTES = 268435456
ROLES = ("baseline", "baseline_sidecar", "capture", "capture_sidecar", "diff", "verdict")
LOCATIONS = ("run", "baselines")
STATUSES = ("saved", "pass", "fail", "incomparable")
REASONS = ("map_mismatch", "capture_failed", "size_mismatch", "fov_mismatch")
ERROR_CODES = ("unknown_key", "bad_type", "out_of_range", "bad_format", "missing", "inconsistent")

_HEX40 = re.compile(r"[0-9a-f]{40}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_DRIVE = re.compile(r"[A-Za-z]:")


class ManifestError(ValueError):
    """A manifest that is refused: ``code`` from ``ERROR_CODES``, ``field`` the dotted path or ``None``."""

    def __init__(self, code, field):
        super().__init__(code if field is None else "%s: %s" % (code, field))
        self.code = code
        self.field = field


def source_digest(entries):
    """sha256 hex of the ``"<path>\\0<sha256>\\n"`` lines of the plugin's Python sources.

    ``entries`` holds ``(path relative to Content/Python, sha256 hex)`` pairs. ``\\`` becomes
    ``/``; only ``.py`` files count, outside ``ue_agent_qa/tests/`` and ``__pycache__``; the
    lines are sorted by path.
    """
    kept, seen = {}, set()
    for path, digest in entries:
        _sha256(digest, "source")
        if not isinstance(path, str):
            raise ManifestError("bad_type", "source")
        path = path.replace("\\", "/")
        parts = path.split("/")
        if path.startswith("/") or _DRIVE.match(path) or ".." in parts:
            raise ManifestError("bad_format", "source")
        if path in seen:
            raise ManifestError("inconsistent", "source")
        seen.add(path)
        if path.endswith(".py") and not path.startswith("ue_agent_qa/tests/") and "__pycache__" not in parts:
            kept[path] = digest
    text = "".join("%s\0%s\n" % (path, kept[path]) for path in sorted(kept))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def result_digest(verdict):
    """sha256 hex of the sorted, compact JSON of the ``verdict``, ``reason`` and ``metrics`` of a verdict."""
    if not isinstance(verdict, dict):
        raise ManifestError("bad_type", "verdict")
    body = {}
    for key in ("verdict", "reason", "metrics"):
        if key not in verdict:
            raise ManifestError("missing", "verdict." + key)
        body[key] = verdict[key]
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def determinism_entry(previous_run_id, previous_result_sha256, result_sha256):
    """The ``determinism`` block that compares this result with the one of a previous run."""
    return {
        "previous_run_id": _run_id(previous_run_id, "determinism.previous_run_id"),
        "previous_result_sha256": _sha256(previous_result_sha256, "determinism.previous_result_sha256"),
        "result_sha256": _sha256(result_sha256, "determinism.result_sha256"),
        "equal": previous_result_sha256 == result_sha256,
    }


def resolve_git_head(head_text, read_ref):
    """Commit hash from the text of ``.git/HEAD``, or ``None``.

    A detached HEAD holds the hash itself. ``ref: <name>`` is looked up with ``read_ref(<name>)``
    (the loose ref) and then in ``read_ref("packed-refs")``; ``read_ref`` returns the text or
    ``None``. A name outside ``refs/``, with a ``..`` segment or a ``\\`` is never read.
    """
    if not isinstance(head_text, str):
        return None
    head = head_text.rstrip()
    if _HEX40.fullmatch(head):
        return head
    if not head.startswith("ref: "):
        return None
    name = head[len("ref: "):]
    if not name.startswith("refs/") or "\\" in name or ".." in name.split("/"):
        return None
    loose = read_ref(name)
    if isinstance(loose, str) and _HEX40.fullmatch(loose.rstrip()):
        return loose.rstrip()
    packed = read_ref("packed-refs")
    for line in packed.splitlines() if isinstance(packed, str) else ():
        if line and not line.startswith(("#", "^")):
            commit, _, ref = line.partition(" ")
            if ref == name:
                return commit if _HEX40.fullmatch(commit) else None
    return None


def _sha256(value, field):
    if not isinstance(value, str):
        raise ManifestError("bad_type", field)
    if _HEX64.fullmatch(value) is None:
        raise ManifestError("bad_format", field)
    return value


def _run_id(value, field):
    try:
        return ids.validate_run_id(value)
    except TypeError:
        raise ManifestError("bad_type", field) from None
    except ValueError:
        raise ManifestError("bad_format", field) from None
