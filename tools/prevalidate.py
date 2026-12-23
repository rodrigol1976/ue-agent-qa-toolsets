"""Pre-validation of a pull request against the evidence it carries.

Run from the root of a checkout of the top commit of the pull request, with the inputs in the environment:

    BASE_SHA=<sha> HEAD_SHA=<sha> PR_NUMBER=<n> PR_BODY=<text> CI_RESULT=<result> \\
        python tools/prevalidate.py --out prevalidation.json

The file lists 17 checks in a fixed order, each with a level, a status (ok, missing, mismatch, suspect or unknown)
and a count. The exit code is 0 whenever the file is written, whatever the checks say, and 2 when the pull request
could not be judged: invalid input, a checkout that is not HEAD_SHA, a file list git cannot produce, or a failed
write. Nothing from the pull request reaches stderr: only fixed messages, check ids and exception class names.

Level 2 checks that the evidence is coherent: the manifest, the size and hash of each file, the digest of the plugin
sources, the ancestry of the tool commit and the determinism pair. Level 3 replays each compare run from its inputs
and compares the verdict and the diff image. Level 1 judges the form of the pull request: its body, the CI result and
five git calls over the commit range.
"""
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

PLUGIN = "Demo/Plugins/UEAgentQAToolsets/"
PY = PLUGIN + "Content/Python/"
_HERE = str(Path(__file__).resolve().parent)  # python -I leaves the folder of the script out of sys.path
if _HERE not in sys.path:
    sys.path.append(_HERE)
_SOURCES = str(Path(__file__).resolve().parents[1] / PY)
if _SOURCES not in sys.path:
    sys.path.append(_SOURCES)

from ue_agent_qa.core import ids, png, sidecar, verdict  # the pure core only: never unreal nor the toolsets
from ue_agent_qa.core.manifest import MAX_MANIFEST_BYTES, ManifestError, loads_manifest, result_digest, source_digest
import prevalidate_form  # level 1, the pure form checks next to this file

SCHEMA, SCHEMA_VERSION = "ue-agent-qa.prevalidation", 1
IDS = ("template_sections", "linked_issue", "signed_off", "diff_size", "ci_result", "skip_markers", "assert_balance",
       "visual_defaults", "evidence_present", "manifest_valid", "file_integrity", "source_digest", "commit_ancestry",
       "result_consistent", "determinism_pair", "verdict_replay", "diff_replay")
BASELINES = "Demo/UEAgentQA/baselines"
TESTS = PY + "ue_agent_qa/tests/"
VALIDATION = (".github/", "tools/", PY + "ue_agent_qa/core/")
MAX_JSON = 64 * 1024  # a verdict.json
MAX_FILE = 32 * 1024 * 1024  # a file kept in memory for the replay
MAX_PIXELS = 16_777_216  # width x height of an image, read from its header before decoding
_SHA = re.compile(r"[0-9a-f]{40}")
_PR = re.compile(r"[1-9][0-9]{0,9}")
_RANK = ("ok", "suspect", "unknown", "missing", "mismatch")


class CannotJudge(Exception):
    """The pull request cannot be judged at all: the command line exits with 2 and writes nothing."""


class _AboveCeiling(ValueError):
    """An input larger than what the replay accepts."""


def check_e1(manifest):
    """None when each role appears once and the baseline files are named after the command; else ManifestError.

    Runs on a manifest the core already validated and raises the core's ManifestError("inconsistent", field)."""
    name, seen = manifest["command"]["arguments"]["name"], set()
    wanted = {"baseline": name + ".png", "baseline_sidecar": name + ".json"}
    for n, entry in enumerate(manifest["files"]):
        if entry["role"] in seen:
            raise ManifestError("inconsistent", "files.%d.role" % n)
        seen.add(entry["role"])
        if entry["name"] != wanted.get(entry["role"], entry["name"]):
            raise ManifestError("inconsistent", "files.%d.name" % n)
    return None


def run(root, env, git=None):
    """The prevalidation document of the checkout at `root`; `git(args) -> (rc, stdout)` defaults to the real one.

    Raises CannotJudge for invalid input, a checkout that is not HEAD_SHA or a file list git cannot produce."""
    root = Path(root)
    base, head, number = (env.get(key, "") for key in ("BASE_SHA", "HEAD_SHA", "PR_NUMBER"))
    if not (_SHA.fullmatch(base) and _SHA.fullmatch(head) and _PR.fullmatch(number)):
        raise CannotJudge("invalid BASE_SHA, HEAD_SHA or PR_NUMBER")
    git = git or _git_at(root)
    rc, out = git(["rev-parse", "HEAD"])
    if rc != 0 or out.strip() != head.encode():
        raise CannotJudge("the checkout is not HEAD_SHA")
    rc, out = git(["diff", "--name-status", "-z", "--no-renames", "--no-ext-diff", base + "..." + head, "--"])
    if rc != 0:
        raise CannotJudge("git cannot list the changed files")
    changed = _changed(out)
    behaviour = any(path.startswith(PLUGIN) and not path.startswith(TESTS) for _, path in changed)
    touches = any(_touches_validation(path) for _, path in changed)
    scope = sorted({path.split("/")[1] for status, path in changed if status[:1] in ("A", "M", "T")
                    and path.startswith("evidence/") and (path.count("/") >= 2 or _is_run_id(path.split("/")[1]))})
    states = dict(zip(IDS[:8], prevalidate_form.form_checks(_form_outputs(git, base, head), env.get("PR_BODY", ""),
                                                            env.get("CI_RESULT", ""), behaviour, report=_report)))
    states["evidence_present"] = ("missing", 1) if behaviour and not scope else ("ok", 0)
    states.update((name, _worst(found)) for name, found in _Evidence(root, git, head).judge(scope).items())
    return {"schema": SCHEMA, "schema_version": SCHEMA_VERSION, "pr_number": int(number), "head_sha": head,
            "behaviour_change": behaviour, "touches_validation": touches,
            "checks": [{"id": name, "level": 1 if n < 8 else 2 if n < 15 else 3, "status": states[name][0],
                        "count": states[name][1]} for n, name in enumerate(IDS)]}


def main(argv=None):
    """Command line: `--out <file>`; 0 when the file is written, 2 when the pull request cannot be judged."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if len(argv) != 2 or argv[0] != "--out" or not argv[1]:
        return _fail("usage: prevalidate.py --out <file>")
    try:
        document = run(Path.cwd(), os.environ)
    except CannotJudge as err:
        return _fail(err.args[0])
    except Exception as err:  # an internal error outside a check: report the class only
        return _fail("internal error: " + type(err).__name__)
    try:
        fd = os.open(argv[1], os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(document, sort_keys=True, separators=(",", ":")))
    except OSError as err:
        return _fail("cannot write the output: " + type(err).__name__)
    return 0


class _Evidence:
    """Levels 2 and 3 over the evidence folders in scope: each check reads only what passed the one before it."""

    def __init__(self, root, git, head):
        self.root, self.git, self.head = root, git, head
        self.manifests, self.ancestry, self.shallow, self.digest = {}, {}, None, False
        self.items = {name: [] for name in IDS[9:]}

    def judge(self, scope):
        """{check id: [item status]} for checks 10 to 17."""
        pairs = 0
        for run_id in scope:
            status, manifest = self.manifest(run_id)
            self.items["manifest_valid"].append("missing" if status == "absent" else status)
            if status != "ok":
                for name in IDS[10:]:
                    self.items[name].append("unknown")
                continue
            kept = {entry["role"]: self.integrity(run_id, entry) for entry in manifest["files"]}
            self.item("source_digest", self.source, manifest)
            self.item("commit_ancestry", self.commit, manifest["tool"]["commit"])
            if manifest["command"]["tool"] != "compare_to_baseline":
                for name in ("result_consistent", "verdict_replay", "diff_replay"):
                    self.items[name].append("ok")
                continue
            found = _verdict_json(kept.get("verdict"))
            self.item("result_consistent", _consistent, manifest["result"], found)
            determinism = manifest["determinism"]
            if determinism is not None:
                pairs += determinism["equal"] is True
                self.item("determinism_pair", self.pair, manifest, found, determinism)
            replay, diff = self.replay(manifest, kept, found)
            self.items["verdict_replay"].append(replay)
            self.items["diff_replay"].append(diff)
        if scope and not pairs:
            self.items["determinism_pair"].append("missing")  # no folder declares a pair with equal results
        return self.items

    def item(self, name, compute, *args):
        try:
            status = compute(*args)
        except Exception as err:  # an exception about data of the pull request is "unknown", never "ok"
            _report(name, err)
            status = "unknown"
        self.items[name].append(status)

    def manifest(self, run_id):
        """(status, manifest) of an evidence folder, read once; status "absent" when the folder does not exist."""
        if run_id not in self.manifests:
            self.manifests[run_id] = self._load(run_id)
        return self.manifests[run_id]

    def _load(self, run_id):
        try:
            ids.validate_run_id(run_id)
        except (TypeError, ValueError):
            return "mismatch", None
        folder = self.root / "evidence" / run_id
        try:
            if not stat.S_ISDIR(os.lstat(folder).st_mode):  # a symlink is not a folder under lstat
                return "mismatch", None
        except FileNotFoundError:
            return "absent", None
        except OSError:
            return "unknown", None
        try:
            if not stat.S_ISREG(os.lstat(folder / "manifest.json").st_mode):
                return "mismatch", None
            with open(folder / "manifest.json", "rb") as stream:
                data = stream.read(MAX_MANIFEST_BYTES + 1)
        except FileNotFoundError:
            return "missing", None
        except OSError:
            return "unknown", None
        try:
            manifest = loads_manifest(data)
            check_e1(manifest)
        except ManifestError:
            return "mismatch", None
        except Exception as err:
            _report("manifest_valid", err)
            return "unknown", None
        return ("ok", manifest) if manifest["run_id"] == run_id else ("mismatch", None)

    def integrity(self, run_id, entry, record=True):
        """The bytes of a manifest file that matches its recorded size and hash; None if it does not, or is large."""
        status, data = self._file(run_id, entry)
        if record:
            self.items["file_integrity"].append(status)
        return data if status == "ok" else None

    def _file(self, run_id, entry):
        name = entry["name"]
        if name in ("", "..") or "/" in name or "\\" in name:
            return "mismatch", None
        path = self.root / ("evidence/" + run_id if entry["location"] == "run" else BASELINES) / name
        try:
            info = os.lstat(path)
            if not stat.S_ISREG(info.st_mode) or info.st_size != entry["bytes"]:
                return "mismatch", None
            with open(path, "rb") as stream:
                if info.st_size <= MAX_FILE:
                    data = stream.read(MAX_FILE + 1)
                    digest = hashlib.sha256(data)
                else:
                    data, digest = None, hashlib.file_digest(stream, "sha256")
        except FileNotFoundError:
            return "missing", None
        except OSError:
            return "unknown", None
        return ("ok", data) if digest.hexdigest() == entry["sha256"] else ("mismatch", None)

    def source(self, manifest):
        if self.digest is False:
            self.digest = self._tree_digest()
        if self.digest is None:
            return "unknown"
        return "ok" if self.digest == manifest["tool"]["source_sha256"] else "mismatch"

    def _tree_digest(self):
        """The digest of the plugin sources in the working tree, or None when a source is not a regular file or a
        folder is a symlink (the walk would not go into it)."""
        top, entries = self.root / PY, []
        for folder, dirs, files in os.walk(top):
            if any(os.path.islink(os.path.join(folder, d)) for d in dirs):
                return None
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                path = Path(folder) / name
                relative = path.relative_to(top).as_posix()
                if not name.endswith(".py") or relative.startswith("ue_agent_qa/tests/"):
                    continue
                if not stat.S_ISREG(os.lstat(path).st_mode):
                    return None
                entries.append((relative, hashlib.sha256(path.read_bytes()).hexdigest()))
        return source_digest(entries)

    def commit(self, commit):
        if commit is None or not _SHA.fullmatch(commit):
            return "unknown"
        if commit not in self.ancestry:
            rc, _ = self.git(["merge-base", "--is-ancestor", commit, self.head])
            if rc in (0, 1):
                self.ancestry[commit] = "ok" if rc == 0 else "mismatch"
            else:  # a commit git does not know is a mismatch, unless the clone is shallow or git failed
                self.ancestry[commit] = "mismatch" if rc != -1 and self._full_clone() else "unknown"
        return self.ancestry[commit]

    def _full_clone(self):
        if self.shallow is None:
            rc, out = self.git(["rev-parse", "--is-shallow-repository"])
            self.shallow = out.strip() if rc == 0 else b""
        return self.shallow == b"false"

    def pair(self, manifest, found, determinism):
        """A determinism pair: the previous run exists, runs the same command on the same baseline, and both
        result digests recomputed from the verdicts match the recorded ones."""
        previous_id = determinism["previous_run_id"]
        status, previous = self.manifest(previous_id)
        if status != "ok":
            return "missing" if status == "absent" else "unknown"
        mine, theirs = _by_role(manifest), _by_role(previous)
        if previous["command"] != manifest["command"] or any(
                role not in theirs or theirs[role]["sha256"] != mine[role]["sha256"]
                for role in ("baseline", "baseline_sidecar")):
            return "mismatch"
        before = _verdict_json(self.integrity(previous_id, theirs["verdict"], record=False)
                               if "verdict" in theirs else None)
        if found is None or before is None:
            return "unknown"
        digests = (result_digest(found), result_digest(before))
        return "ok" if digests == (determinism["result_sha256"], determinism["previous_result_sha256"]) else "mismatch"

    def replay(self, manifest, kept, found):
        """(verdict_replay, diff_replay) of a compare run, assembled again from its inputs as the tool does."""
        inputs = [role for role in ("baseline", "baseline_sidecar", "capture", "capture_sidecar") if role in kept]
        if found is None or any(kept[role] is None for role in inputs):
            return "unknown", "unknown"
        arguments = manifest["command"]["arguments"]
        try:
            capture_sidecar = sidecar.loads_sidecar(kept["capture_sidecar"]) if "capture_sidecar" in kept else None
            result, diff = verdict.assemble(
                name=arguments["name"], baseline=_image(kept["baseline"]),
                baseline_sidecar=sidecar.loads_sidecar(kept["baseline_sidecar"]),
                capture=_image(kept["capture"]) if "capture" in kept else None,
                capture_fov=capture_sidecar["provenance"][0]["camera_fov"] if capture_sidecar else None,
                current_map=capture_sidecar["map"] if capture_sidecar else None,
                max_changed_ratio=arguments["max_changed_ratio"], pixel_tolerance=arguments["pixel_tolerance"])
        except Exception as err:
            _report("verdict_replay", err)
            _report("diff_replay", err)
            return "unknown", "unknown"
        replayed = "ok" if result == found else "mismatch"
        if "diff" not in kept or diff is None:
            return replayed, "ok" if "diff" not in kept and diff is None else "mismatch"
        if kept["diff"] is None:
            return replayed, "unknown"
        try:
            recorded = _image(kept["diff"])
        except Exception as err:
            _report("diff_replay", err)
            return replayed, "unknown"
        same = (recorded.width, recorded.height, png.pixels_sha256(recorded)) == (
            diff.width, diff.height, png.pixels_sha256(diff))
        return replayed, "ok" if same else "mismatch"


def _git_at(root):
    def git(args):
        try:
            done = subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=60, check=False)
        except (subprocess.TimeoutExpired, OSError):
            return -1, b""
        return done.returncode, done.stdout
    return git


def _form_outputs(git, base, head):
    """{key: text} of the five git calls of the form checks, None for a call that failed; the argument lists are
    copied with the range in place of "{range}", never changed in place."""
    form, found = prevalidate_form, {}
    for key, argv, dots in (("numstat", form.NUMSTAT_ARGV, "..."), ("diff_python", form.DIFF_PYTHON_ARGV, "..."),
                            ("diff_tests", form.DIFF_TESTS_ARGV, "..."), ("diff_visual", form.DIFF_VISUAL_ARGV, "..."),
                            ("log", form.LOG_ARGV, "..")):
        rc, out = git([base + dots + head if arg == "{range}" else arg for arg in argv])
        found[key] = out.decode("utf-8", "surrogateescape") if rc == 0 else None
    return found


def _is_run_id(name):
    try:
        ids.validate_run_id(name)
    except ValueError:
        return False
    return True


def _changed(out):
    """(status, path) pairs of `git diff --name-status -z --no-renames`."""
    parts = out.split(b"\0")
    if parts[-1] == b"":
        parts.pop()
    if len(parts) % 2:
        raise CannotJudge("git cannot list the changed files")
    return [(parts[n].decode("ascii", "replace"), parts[n + 1].decode("utf-8", "surrogateescape"))
            for n in range(0, len(parts), 2)]


def _touches_validation(path):
    """True when a changed path can alter what the validator runs or trusts: its own code and the workflows, a module
    the plugin folder or the package start would load, a baseline, a .gitattributes or a compiled file."""
    parts = path.split("/")
    return (path.startswith(VALIDATION) or (path.startswith(PY) and "/" not in path[len(PY):])
            or path.startswith(PY + "ue_agent_qa/__init__.") or path == BASELINES or path.startswith(BASELINES + "/")
            or parts[-1] == ".gitattributes" or "__pycache__" in parts or path.endswith(".pyc"))


def _worst(found):
    bad = [status for status in found if status != "ok"]
    return (max(bad, key=_RANK.index), len(bad)) if bad else ("ok", 0)


def _by_role(manifest):
    return {entry["role"]: entry for entry in manifest["files"]}


def _verdict_json(data):
    """The verdict.json of a run as a dict, or None when it did not pass integrity, is too large or unreadable."""
    if data is None or len(data) > MAX_JSON:
        return None
    try:
        found = json.loads(data)
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


def _consistent(result, found):
    if found is None:
        return "unknown"
    return "ok" if (result["status"], result["reason"]) == (found.get("verdict"), found.get("reason")) else "mismatch"


def _image(data):
    """A decoded PNG, refused before decoding when its header declares more than MAX_PIXELS pixels."""
    if data[12:16] == b"IHDR" and int.from_bytes(data[16:20], "big") * int.from_bytes(data[20:24], "big") > MAX_PIXELS:
        raise _AboveCeiling("image")
    return png.decode_png(data)


def _report(check, err):
    print("prevalidate: %s: %s" % (check, type(err).__name__), file=sys.stderr)


def _fail(message):
    print("prevalidate: " + message, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
