"""Evidence manifest v1: digests, git HEAD, validation and serialisation, with the standard library only.

The manifest is the envelope of a run: who produced it, the exact command and the integrity of
each file. Everything here is pure: no editor import and no process; the git commit is read
through a caller-supplied reader. ``validate_manifest`` returns the canonical form; a manifest
read back is untrusted: ``loads_manifest`` checks the size before decoding. A refusal is a
``ManifestError`` with a ``code`` from ``ERROR_CODES`` and a ``field``, the dotted path
(``files.2.sha256``), or ``None`` when no path applies; the message is ``"<code>"`` or
``"<code>: <field>"`` and never echoes a value.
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
_CREATED_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_FILE_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,122}\.(?:png|json)")
_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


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
    """sha256 hex of the sorted, compact JSON of the ``verdict``, ``reason`` and pixel counts of a verdict.

    The body is ``{"verdict": v, "reason": r, "metrics": {"changed_pixels": c, "total_pixels": t}}``,
    with ``"metrics": null`` when the verdict has none (``incomparable``). The fine metrics
    (``changed_ratio``, ``mean_abs_error``, ``max_channel_delta``), the thresholds and any other key
    stay out, so capture noise below the pixel tolerance leaves the digest unchanged. ``metrics``
    is an object or ``None``; each count is required and is an ``int``, never a ``bool``.
    """
    if not isinstance(verdict, dict):
        raise ManifestError("bad_type", "verdict")
    for key in ("verdict", "reason", "metrics"):
        if key not in verdict:
            raise ManifestError("missing", "verdict." + key)
    metrics, counts = verdict["metrics"], ("changed_pixels", "total_pixels")
    if metrics is not None:
        if not isinstance(metrics, dict):
            raise ManifestError("bad_type", "verdict.metrics")
        for key in counts:
            if key not in metrics:
                raise ManifestError("missing", "verdict.metrics." + key)
        for key in counts:
            if type(metrics[key]) is bool or not isinstance(metrics[key], int):
                raise ManifestError("bad_type", "verdict.metrics." + key)
        metrics = {key: metrics[key] for key in counts}
    body = {"verdict": verdict["verdict"], "reason": verdict["reason"], "metrics": metrics}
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


def validate_manifest(obj):
    """Return the canonical form of ``obj`` (``files`` as a ``list``) or raise ``ManifestError``.

    Every key is required (``determinism`` may be ``None``) and an unknown key at any level is
    refused. Once every field is valid, the cross rules tie the result, the file roles and the
    ``determinism`` block to the tool.
    """
    manifest = _MANIFEST(obj, None)
    _check_cross_rules(manifest)
    return manifest


def build_manifest(*, run_id, created_at, tool_version, tool_commit, source_sha256, engine_version, host_os,
                   tool, arguments, files, status, reason="", determinism=None):
    """The validated manifest of a run, with the constants filled in."""
    return validate_manifest({
        "schema": SCHEMA, "schema_version": SCHEMA_VERSION, "run_id": run_id, "created_at": created_at,
        "tool": {"name": TOOL_NAME, "version": tool_version, "commit": tool_commit,
                 "source_sha256": source_sha256},
        "engine": {"version": engine_version}, "host": {"os": host_os},
        "command": {"toolset": TOOLSET, "tool": tool, "arguments": arguments},
        "files": files, "result": {"status": status, "reason": reason}, "determinism": determinism,
    })


def dumps_manifest(manifest):
    """Canonical UTF-8 bytes of a valid manifest: sorted keys, indent 2, final newline."""
    return (json.dumps(validate_manifest(manifest), indent=2, sort_keys=True) + "\n").encode("utf-8")


def loads_manifest(data):
    """Validated manifest from ``bytes``; the size is checked before decoding."""
    if not isinstance(data, bytes):
        raise ManifestError("bad_type", None)
    if len(data) > MAX_MANIFEST_BYTES:
        raise ManifestError("out_of_range", None)
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ManifestError("bad_format", None) from None
    return validate_manifest(parsed)


def _check_cross_rules(manifest):
    tool, files, determinism = manifest["command"]["tool"], manifest["files"], manifest["determinism"]
    status, reason = manifest["result"]["status"], manifest["result"]["reason"]
    if status not in _TOOL_STATUSES[tool]:
        raise ManifestError("inconsistent", "result.status")
    if (reason != "") != (status == "incomparable"):
        raise ManifestError("inconsistent", "result.reason")
    if tool == "save_baseline":
        required = allowed = {"baseline", "baseline_sidecar"}
    else:
        diff = set() if status == "incomparable" else {"diff"}
        capture = set() if reason == "capture_failed" else {"capture", "capture_sidecar"}
        required = {"baseline", "baseline_sidecar", "verdict"} | capture | diff
        allowed = set(ROLES) - {"diff"} | diff
    seen = set()
    for index, item in enumerate(files):
        pair = (item["location"], item["name"])
        for key, wrong in (("role", item["role"] not in allowed),
                           ("location", item["location"] != _HOME[item["role"]]), ("name", pair in seen)):
            if wrong:
                raise ManifestError("inconsistent", "files.%d.%s" % (index, key))
        seen.add(pair)
    if not required <= {item["role"] for item in files}:
        raise ManifestError("inconsistent", "files")
    if determinism is not None and tool == "save_baseline":
        raise ManifestError("inconsistent", "determinism")
    if determinism is not None and determinism["equal"] != (
            determinism["previous_result_sha256"] == determinism["result_sha256"]):
        raise ManifestError("inconsistent", "determinism.equal")


def _sha256(value, field):
    if not isinstance(value, str):
        raise ManifestError("bad_type", field)
    if _HEX64.fullmatch(value) is None:
        raise ManifestError("bad_format", field)
    return value


def _identifier(validate):
    """Rule from an ``ids`` validator: ``TypeError`` is ``bad_type``, ``ValueError`` ``bad_format``."""
    def check(value, field):
        try:
            return validate(value)
        except TypeError:
            raise ManifestError("bad_type", field) from None
        except ValueError:
            raise ManifestError("bad_format", field) from None
    return check


_run_id = _identifier(ids.validate_run_id)
_name = _identifier(ids.validate_name)


# A rule takes ``(value, field)`` and returns the canonical value or raises ``ManifestError``.

def _str(value, field):
    if not isinstance(value, str):
        raise ManifestError("bad_type", field)
    return value


def _bool(value, field):
    if type(value) is not bool:
        raise ManifestError("bad_type", field)
    return value


def _match(pattern):
    def check(value, field):
        if pattern.fullmatch(_str(value, field)) is None:
            raise ManifestError("bad_format", field)
        return value
    return check


def _choice(*options):
    def check(value, field):
        if _str(value, field) not in options:
            raise ManifestError("bad_format", field)
        return value
    return check


def _text(limit, prefix=None):
    """Printable text of 1 to ``limit`` characters that starts with ``prefix`` when given."""
    def check(value, field):
        if not 1 <= len(_str(value, field)) <= limit:
            raise ManifestError("out_of_range", field)
        if not value.isprintable() or (prefix is not None and prefix.match(value) is None):
            raise ManifestError("bad_format", field)
        return value
    return check


def _number(low, high, kinds=(int,)):
    """A number of ``kinds``, never a ``bool``, from ``low`` to ``high``; NaN and infinity are outside."""
    def check(value, field):
        if type(value) is bool or not isinstance(value, kinds):
            raise ManifestError("bad_type", field)
        if not low <= value <= high:
            raise ManifestError("out_of_range", field)
        return value
    return check


def _nullable(rule):
    return lambda value, field: None if value is None else rule(value, field)


def _object(**rules):
    """An object with exactly the keys of ``rules``, each one required and checked in order."""
    def check(value, field):
        if not isinstance(value, dict):
            raise ManifestError("bad_type", field)
        if not set(value) <= set(rules):
            raise ManifestError("unknown_key", None)
        out = {}
        for key, rule in rules.items():
            path = key if field is None else "%s.%s" % (field, key)
            if key not in value:
                raise ManifestError("missing", path)
            out[key] = rule(value[key], path)
        return out
    return check


def _files(value, field):
    if not isinstance(value, (list, tuple)):
        raise ManifestError("bad_type", field)
    if not 1 <= len(value) <= MAX_FILES:
        raise ManifestError("out_of_range", field)
    return [_FILE(item, "%s.%d" % (field, index)) for index, item in enumerate(value)]


def _command(value, field):
    command = _COMMAND(value, field)
    command["arguments"] = _ARGUMENTS[command["tool"]](command["arguments"], field + ".arguments")
    return command


_HOME = {"baseline": "baselines", "baseline_sidecar": "baselines", "capture": "run", "capture_sidecar": "run",
         "diff": "run", "verdict": "run"}
_TOOL_STATUSES = {"save_baseline": ("saved",), "compare_to_baseline": ("pass", "fail", "incomparable")}
_ARGUMENTS = {
    "save_baseline": _object(name=_name, overwrite=_bool),
    "compare_to_baseline": _object(name=_name, max_changed_ratio=_number(0, 1, (int, float)),
                                   pixel_tolerance=_number(0, 255)),
}
_COMMAND = _object(toolset=_choice(TOOLSET), tool=_choice(*_ARGUMENTS), arguments=lambda value, field: value)
_FILE = _object(role=_choice(*ROLES), location=_choice(*LOCATIONS), name=_match(_FILE_NAME), sha256=_sha256,
                bytes=_number(1, MAX_FILE_BYTES))
_MANIFEST = _object(
    schema=_choice(SCHEMA), schema_version=_number(SCHEMA_VERSION, SCHEMA_VERSION), run_id=_run_id,
    created_at=_match(_CREATED_AT),
    tool=_object(name=_choice(TOOL_NAME), version=_text(32, _VERSION), commit=_nullable(_match(_HEX40)),
                 source_sha256=_sha256),
    engine=_object(version=_text(128)), host=_object(os=_text(64)), command=_command, files=_files,
    result=_object(status=_choice(*STATUSES), reason=_choice("", *REASONS)),
    determinism=_nullable(_object(previous_run_id=_run_id, previous_result_sha256=_sha256,
                                  result_sha256=_sha256, equal=_bool)),
)
