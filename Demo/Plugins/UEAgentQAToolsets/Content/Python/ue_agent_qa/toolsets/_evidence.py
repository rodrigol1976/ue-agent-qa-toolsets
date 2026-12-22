"""Evidence of a run: the ``manifest.json`` of ``<run_dir>``, collected from disk and written atomically.

Every reader of disk, clock, git or engine takes its root or function as a parameter; the editor
default is resolved only when it is ``None`` (``unreal`` and ``._paths`` are imported late, so the
module loads without the editor). The git commit is read from the ``.git`` files, without a process.
"""
import hashlib
import json
import os
import platform
import tempfile
from datetime import datetime, timezone

from ue_agent_qa import __version__
from ue_agent_qa.core import ids, manifest

MANIFEST_NAME = "manifest.json"


def plugin_python_root():
    """The plugin's ``Content/Python`` folder, two levels above ``toolsets/``."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def collect_source_sha256(python_root):
    """``manifest.source_digest`` of the ``.py`` files below ``python_root``, read from disk."""
    pairs = []
    for folder, dirs, names in os.walk(python_root):
        dirs[:] = [name for name in dirs if name != "__pycache__"]
        for name in names:
            if name.endswith(".py"):
                path = os.path.join(folder, name)
                pairs.append((os.path.relpath(path, python_root).replace(os.sep, "/"), _hash_file(path)[0]))
    return manifest.source_digest(pairs)


def read_git_commit(start_dir):
    """HEAD commit of the nearest ``.git`` at or above ``start_dir`` (folder or worktree file), or ``None``."""
    try:
        gitdir = _find_gitdir(os.path.abspath(start_dir))
        if gitdir is None:
            return None
        common = gitdir
        if os.path.isfile(os.path.join(gitdir, "commondir")):
            common = os.path.join(gitdir, _read_text(os.path.join(gitdir, "commondir")).strip())

        def read_ref(name):
            for folder in (gitdir, common):
                path = os.path.join(folder, *name.split("/"))
                if os.path.isfile(path):
                    return _read_text(path)
            return None

        return manifest.resolve_git_head(_read_text(os.path.join(gitdir, "HEAD")), read_ref)
    except (OSError, UnicodeDecodeError):
        return None


def read_host_os(system=platform.system, mac_ver=platform.mac_ver):
    """``system()`` and the macOS version joined by a space, printable, cut at 64; ``"unknown"`` when empty."""
    parts = (_printable(system()), _printable(mac_ver()[0]))
    return " ".join(part for part in parts if part)[:64] or "unknown"


def read_engine_version(read=None):
    """Printable engine version cut at 128 (default: the running editor's); ``"unknown"`` when empty."""
    if read is None:
        import unreal
        read = unreal.SystemLibrary.get_engine_version
    return _printable(read())[:128] or "unknown"


def file_entry(role, location, path):
    """The manifest entry of a file: role, location, base name, sha256 and size read from the disk."""
    digest, size = _hash_file(path)
    return {"role": role, "location": location, "name": os.path.basename(path), "sha256": digest, "bytes": size}


def find_previous_run(visual_dir, run_id, command, baseline_sha256, baseline_sidecar_sha256):
    """``(previous_run_id, previous_result_sha256)`` of the newest qualifying sibling run below ``run_id``.

    A sibling qualifies when its folder name is a run id, its manifest is valid with that run id, the
    same command and the same baseline hashes, and its verdict bytes match the manifest. Any other
    sibling is skipped; ``None`` when none qualifies.
    """
    try:
        names = os.listdir(visual_dir)
    except OSError:
        return None
    for name in sorted((name for name in names if _is_run_id(name) and name < run_id), reverse=True):
        digest = _previous_result(os.path.join(visual_dir, name), name, command,
                                  {"baseline": baseline_sha256, "baseline_sidecar": baseline_sidecar_sha256})
        if digest is not None:
            return name, digest
    return None


def write_manifest(run_dir, manifest_obj):
    """Write ``run_dir/manifest.json`` through a temporary file in the same folder; return its path.

    The manifest is serialised first, so a refused one raises ``ManifestError`` and writes nothing.
    """
    data = manifest.dumps_manifest(manifest_obj)
    os.makedirs(run_dir, exist_ok=True)
    path = os.path.join(run_dir, MANIFEST_NAME)
    handle, temporary = tempfile.mkstemp(prefix=".manifest-", suffix=".tmp", dir=run_dir)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return path


def record_run(*, run_dir, run_id, tool, arguments, files, status, reason="", visual_dir=None, python_root=None,
               project_dir=None, engine_version=None, host_os=None, now=None):
    """Build, write and return the canonical manifest of a run; ``files`` holds ``(role, location, path)``."""
    if project_dir is None:
        from ._paths import project_dir as editor_project_dir
        project_dir = editor_project_dir()
    entries = [file_entry(role, location, path) for role, location, path in files]
    determinism, paths = None, {role: path for role, _, path in files}
    if tool == "compare_to_baseline" and "verdict" in paths:
        with open(paths["verdict"], "rb") as handle:
            result_sha256 = manifest.result_digest(json.loads(handle.read().decode("utf-8")))
        digests = {item["role"]: item["sha256"] for item in entries}
        command = {"toolset": manifest.TOOLSET, "tool": tool, "arguments": arguments}
        previous = find_previous_run(os.path.dirname(run_dir) if visual_dir is None else visual_dir, run_id,
                                     command, digests.get("baseline"), digests.get("baseline_sidecar"))
        if previous is not None:
            determinism = manifest.determinism_entry(previous[0], previous[1], result_sha256)
    built = manifest.build_manifest(
        run_id=run_id, created_at=(now or _utc_now)().strftime("%Y-%m-%dT%H:%M:%SZ"), tool_version=__version__,
        tool_commit=read_git_commit(project_dir),
        source_sha256=collect_source_sha256(plugin_python_root() if python_root is None else python_root),
        engine_version=read_engine_version() if engine_version is None else engine_version,
        host_os=read_host_os() if host_os is None else host_os, tool=tool, arguments=arguments, files=entries,
        status=status, reason=reason, determinism=determinism)
    write_manifest(run_dir, built)
    return built


def _previous_result(folder, name, command, baselines):
    """``result_digest`` of the verdict of a qualifying run folder, else ``None`` (nothing raises)."""
    try:
        with open(os.path.join(folder, MANIFEST_NAME), "rb") as handle:
            old = manifest.loads_manifest(handle.read(manifest.MAX_MANIFEST_BYTES + 1))
        listed = {item["role"]: item for item in old["files"]}
        verdict = listed.get("verdict")
        if old["run_id"] != name or old["command"] != command or verdict is None or any(
                listed[role]["sha256"] != digest for role, digest in baselines.items()):
            return None
        with open(os.path.join(folder, verdict["name"]), "rb") as handle:
            data = handle.read(manifest.MAX_FILE_BYTES + 1)
        if hashlib.sha256(data).hexdigest() != verdict["sha256"]:
            return None
        return manifest.result_digest(json.loads(data.decode("utf-8")))
    except (OSError, ValueError, RecursionError):
        return None


def _find_gitdir(folder):
    """The git folder of the nearest ``.git`` at or above ``folder``, or ``None``."""
    while True:
        dot_git = os.path.join(folder, ".git")
        if os.path.isdir(dot_git):
            return dot_git
        if os.path.isfile(dot_git):
            for line in _read_text(dot_git).splitlines():
                if line.startswith("gitdir: "):
                    return os.path.join(folder, line[len("gitdir: "):].strip())
            return None
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def _is_run_id(name):
    try:
        ids.validate_run_id(name)
    except (TypeError, ValueError):
        return False
    return True


def _hash_file(path):
    """``(sha256 hex, size)`` of the bytes of ``path``."""
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def _read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _printable(text):
    return "".join(char for char in text if char.isprintable())


def _utc_now():
    return datetime.now(timezone.utc)
