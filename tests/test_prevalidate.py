"""Acceptance tests for tools/prevalidate.py, the pre-validation of a pull request against its evidence.

Git is the real one inside throw-away repositories, or a strict stand-in over the real evidence; nothing reads the
history of this checkout. The first eight checks are not built yet and answer "unknown": LEVEL_1 says so in one place."""

import atexit
import contextlib
import hashlib
import importlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import pngfactory
from ue_agent_qa.core.manifest import ManifestError
from ue_agent_qa.core.png import PngError

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = ROOT / "Demo/Plugins/UEAgentQAToolsets/Content/Python"
PYP = "Demo/Plugins/UEAgentQAToolsets/Content/Python/"  # the same folder as a path in a change list
PLANTED = "PLANTED-TYPING-RAN"
FIXTURES = ROOT / "tests/fixtures/prevalidate"
STUB = json.loads((FIXTURES / "stub_responses.json").read_text(encoding="utf-8"))
VERDICT = (FIXTURES / "size_mismatch_verdict.json").read_bytes()  # literal: the code under test never writes it
PY_DIGEST = "2e6697d8b5db59431e4a03d4194029964a9e76882a09c790f38143343b47646d"
SAVE, PASS, REPEAT, NEW = "20261223T044547Z", "20261223T044823Z", "20261223T045119Z", "20261223T050000Z"
STUB_BASE, STUB_HEAD = "b" * 40, "c" * 40
BROKEN_PNG = b"\x89PNG\r\n\x1a\n\0\0\0\0ZQXW\0\0\0\0"  # ZQXW stands for text of the pull request
INPUTS = ("BASE_SHA", "HEAD_SHA", "PR_NUMBER", "PR_BODY", "CI_RESULT")
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Test",
           "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_NAME": "Test",
           "GIT_COMMITTER_EMAIL": "test@example.invalid", "GIT_AUTHOR_DATE": "2026-12-23T00:00:00Z",
           "GIT_COMMITTER_DATE": "2026-12-23T00:00:00Z"}
IDS = ["template_sections", "linked_issue", "signed_off", "diff_size", "ci_result", "skip_markers", "assert_balance",
       "visual_defaults", "evidence_present", "manifest_valid", "file_integrity", "source_digest", "commit_ancestry",
       "result_consistent", "determinism_pair", "verdict_replay", "diff_replay"]
LEVEL_1 = {name: ("unknown", 1) for name in IDS[:8]} | {"diff_size": ("unknown", 0)}  # all ("ok", 0) once built


def unknown(*names):
    return {name: ("unknown", 1) for name in names}


AFTER_MANIFEST = unknown(*IDS[10:])  # a folder whose manifest is refused leaves checks 11 to 17 unable to judge


def expected(delta=None):
    """The 17 checks of a pull request that adds the real evidence, with `delta` ({id: (status, count)}) applied."""
    state = {name: ("ok", 0) for name in IDS} | LEVEL_1 | (delta or {})
    return [{"id": name, "level": 1 if n < 8 else 2 if n < 15 else 3, "status": state[name][0], "count": state[name][1]}
            for n, name in enumerate(IDS)]


def prevalidate():
    """The module under test, or a failure that says what is missing."""
    if str(ROOT / "tools") not in sys.path:
        sys.path.insert(0, str(ROOT / "tools"))
    try:
        return importlib.import_module("prevalidate")
    except ModuleNotFoundError as err:
        if err.name != "prevalidate":
            raise
        raise AssertionError("tools/prevalidate.py does not exist yet") from None


def git(repo, *args):
    done = subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args], cwd=repo,
                          env=os.environ | GIT_ENV, capture_output=True, timeout=120, check=True)
    return done.stdout.decode().strip()


def python_files():
    names = (p.relative_to(PY).as_posix() for p in PY.rglob("*.py") if "__pycache__" not in p.parts)
    return sorted(n for n in names if not n.startswith("ue_agent_qa/tests/"))


def tree_digest():
    lines = "".join(f"{n}\0{hashlib.sha256((PY / n).read_bytes()).hexdigest()}\n" for n in python_files())
    return hashlib.sha256(lines.encode()).hexdigest()


_BASE, _EVIDENCE = [], {}


def base_repo():
    """(path, sha) of the commit every scenario starts from: the plugin sources and the baselines, built once."""
    if not _BASE:
        if tree_digest() != PY_DIGEST:
            raise AssertionError("PY changed: new evidence required")
        repo = pathlib.Path(tempfile.mkdtemp())
        atexit.register(shutil.rmtree, repo, True)
        for name in python_files():
            (repo / PY.relative_to(ROOT) / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(PY / name, repo / PY.relative_to(ROOT) / name)
        shutil.copytree(ROOT / "Demo/UEAgentQA/baselines", repo / "Demo/UEAgentQA/baselines")
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-s", "-m", "base")
        _BASE.append((repo, git(repo, "rev-parse", "HEAD")))
    return _BASE[0]


def dump(data):
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


def edit_manifest(files, change):
    manifest = json.loads(files["manifest.json"])
    change(manifest)
    files["manifest.json"] = dump(manifest)


def replace(files, name, data, record=True):
    """Swap one file of a run folder; `record` also updates its bytes and hash in the manifest."""
    files[name] = data
    if record:
        edit_manifest(files, lambda m: [e.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                                        for e in m["files"] if e["name"] == name])


def tamper_verdict(runs, record):
    verdict = json.loads(runs[REPEAT]["verdict.json"])
    verdict["metrics"]["mean_abs_error"] = 0.5
    replace(runs[REPEAT], "verdict.json", json.dumps(verdict, indent=2).encode(), record)


def side_commit(repo):
    """A commit on a branch that is not an ancestor of the top commit."""
    git(repo, "switch", "-q", "-c", "side")
    (repo / "side.txt").write_text("side\n")
    git(repo, "add", "side.txt")
    git(repo, "commit", "-q", "-s", "-m", "side")
    sha = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-q", "main")
    return sha


def incomparable_run(runs, same_size):
    """Add a new compare run, next to the existing ones, whose verdict (a literal fixture) says size_mismatch."""
    source = runs[PASS]
    capture, sidecar = source["capture.png"], json.loads(source["capture.json"])
    if not same_size:
        capture, sidecar["resolution"] = pngfactory.make_png(64, 48), [64, 48]
    files = {"capture.png": capture, "capture.json": dump(sidecar), "verdict.json": VERDICT}
    roles = {"capture.png": "capture", "capture.json": "capture_sidecar", "verdict.json": "verdict"}
    manifest = json.loads(source["manifest.json"])
    manifest["files"] = manifest["files"][:2] + [
        {"bytes": len(data), "location": "run", "name": name, "role": roles[name], "sha256": hashlib.sha256(data).hexdigest()}
        for name, data in files.items()]
    manifest.update(run_id=NEW, determinism=None, result={"status": "incomparable", "reason": "size_mismatch"})
    runs[NEW] = files | {"manifest.json": dump(manifest)}


class GitStub:
    """Strict stand-in for git: answers the calls this part makes and records any other one."""

    def __init__(self, names, ancestors):
        self.names, self.ancestors, self.asked, self.unexpected = names, set(ancestors), [], []

    def __call__(self, args):
        args = list(args)
        if args == ["rev-parse", "HEAD"]:
            return 0, STUB_HEAD.encode() + b"\n"
        if args[:1] == ["diff"] and "--name-status" in args and {"-z", "--no-ext-diff", "--no-renames"} <= set(args) \
                and f"{STUB_BASE}...{STUB_HEAD}" in args:
            return 0, b"".join(f"{status}\0{path}\0".encode() for status, path in self.names)
        if args[:2] == ["merge-base", "--is-ancestor"] and len(args) == 4:
            self.asked.append(args[2])
            return (0 if args[2] in self.ancestors else 1), b""
        if args == ["rev-parse", "--is-shallow-repository"]:
            return 0, b"false\n"
        self.unexpected.append(args)
        return 128, b""


class RepoCase(unittest.TestCase):
    maxDiff = None

    def build(self, edit=None, relink=None):
        """(repo, env): the base commit plus a top commit adding the real evidence folders, changed by `edit`
        (on the contents) and then by `relink` (on the files written, to commit a symlink in place of one)."""
        base_dir, base = base_repo()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        repo = pathlib.Path(tmp) / "repo"
        shutil.copytree(base_dir, repo)
        if not _EVIDENCE:
            _EVIDENCE.update({run: {p.name: p.read_bytes() for p in (ROOT / "evidence" / run).iterdir()}
                              for run in (SAVE, PASS, REPEAT)})
        runs = {run: dict(files) for run, files in _EVIDENCE.items()}
        for files in runs.values():
            edit_manifest(files, lambda m: m["tool"].update(commit=base))
        if edit:
            edit(runs, repo, base)
        for run, files in runs.items():
            (repo / "evidence" / run).mkdir(parents=True)
            for name, data in files.items():
                (repo / "evidence" / run / name).write_bytes(data)
        if relink:
            relink(repo)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-s", "-m", "evidence")
        return repo, {"BASE_SHA": base, "HEAD_SHA": git(repo, "rev-parse", "HEAD"), "PR_NUMBER": "7",
                      "PR_BODY": "Closes #1", "CI_RESULT": "success"}

    def tiny_repo(self):
        """(repo, [first sha, second sha]): two commits that touch only a note."""
        repo = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, repo, True)
        git(repo, "init", "-q")
        shas = []
        for note in ("one", "two"):
            (repo / "notes.txt").write_text(note)
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-s", "-m", note)
            shas.append(git(repo, "rev-parse", "HEAD"))
        return repo, shas

    def link_to_copy(self, path, same_length=False):
        """A `relink` that turns `path` into a symlink to an identical copy outside the checkout; `same_length` makes
        the link text as long as the file, so that its size cannot give the link away and only its type can."""
        def relink(repo):
            original = repo / path
            data, folder = original.read_bytes(), tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, folder, True)
            (pathlib.Path(folder) / original.name).write_bytes(data)
            original.unlink()
            slashes = len(data) - len(folder) - len(original.name) if same_length else 1
            self.assertGreaterEqual(slashes, 1, "the temporary folder is too long to pad the link text")
            os.symlink(folder + "/" * slashes + original.name, original)
        return relink

    def case(self, edit=None, delta=None, relink=None):
        mod = prevalidate()
        repo, env = self.build(edit, relink)
        with mock.patch.dict(os.environ, GIT_ENV):
            self.assertEqual(mod.run(repo, env)["checks"], expected(delta))


class StartTests(RepoCase):
    def test_real_evidence_with_a_stubbed_git_passes_every_check_that_exists(self):
        mod = prevalidate()
        git_stub = GitStub(STUB["name_status"], [STUB["tool_commit"]])
        env = {"BASE_SHA": STUB_BASE, "HEAD_SHA": STUB_HEAD, "PR_NUMBER": "7", "PR_BODY": "Closes #1",
               "CI_RESULT": "success"}
        out = mod.run(ROOT, env, git=git_stub)
        self.assertEqual(git_stub.unexpected, [])
        self.assertEqual(out["checks"], expected())
        self.assertEqual((out["behaviour_change"], out["touches_validation"], out["pr_number"], out["head_sha"]),
                         (True, False, 7, STUB_HEAD))
        self.assertIn(STUB["tool_commit"], git_stub.asked)  # the ancestry of the real run was really asked

    def test_real_evidence_in_a_git_repository_passes_every_check_that_exists(self):
        mod = prevalidate()
        repo, env = self.build()
        with mock.patch.dict(os.environ, GIT_ENV):
            out = mod.run(repo, env)
        self.assertEqual(out["checks"], expected())
        self.assertEqual((out["behaviour_change"], out["touches_validation"], out["schema"], out["schema_version"]),
                         (False, False, "ue-agent-qa.prevalidation", 1))


class EvidenceLevelTests(RepoCase):
    def test_a_changed_diff_hash_breaks_file_integrity_and_hides_the_diff_replay(self):
        self.case(lambda runs, *_: edit_manifest(runs[PASS], lambda m: [e.update(sha256="0" * 64) for e in m["files"]
                                                                       if e["role"] == "diff"]),
                  {"file_integrity": ("mismatch", 1), "diff_replay": ("unknown", 1)})

    def test_a_manifest_without_the_engine_is_refused_and_the_later_checks_cannot_judge(self):
        self.case(lambda runs, *_: edit_manifest(runs[SAVE], lambda m: m.pop("engine")),
                  {"manifest_valid": ("mismatch", 1)} | AFTER_MANIFEST)

    def test_a_second_baseline_sidecar_is_refused_as_an_inconsistent_manifest(self):
        extra = {"bytes": 956, "location": "baselines", "name": "other.json", "role": "baseline_sidecar",
                 "sha256": "0" * 64}
        self.case(lambda runs, *_: edit_manifest(runs[SAVE], lambda m: m["files"].append(extra)),
                  {"manifest_valid": ("mismatch", 1)} | AFTER_MANIFEST)

    def test_a_baseline_that_is_not_named_after_the_command_is_refused(self):
        self.case(lambda runs, *_: edit_manifest(runs[SAVE], lambda m: m["files"][0].update(name="other.png")),
                  {"manifest_valid": ("mismatch", 1)} | AFTER_MANIFEST)

    def test_a_changed_source_digest_is_a_mismatch(self):
        self.case(lambda runs, *_: edit_manifest(runs[SAVE], lambda m: m["tool"].update(source_sha256="0" * 64)),
                  {"source_digest": ("mismatch", 1)})

    def test_a_tool_commit_on_a_side_branch_is_a_mismatch(self):
        self.case(lambda runs, repo, _: edit_manifest(runs[PASS], lambda m: m["tool"].update(commit=side_commit(repo))),
                  {"commit_ancestry": ("mismatch", 1)})

    def test_a_tool_commit_that_does_not_exist_is_a_mismatch(self):
        self.case(lambda runs, *_: edit_manifest(runs[PASS], lambda m: m["tool"].update(commit="1" * 40)),
                  {"commit_ancestry": ("mismatch", 1)})

    def test_a_missing_tool_commit_is_unknown_not_ok(self):
        self.case(lambda runs, *_: edit_manifest(runs[PASS], lambda m: m["tool"].update(commit=None)),
                  {"commit_ancestry": ("unknown", 1)})

    def test_a_repeat_run_without_its_determinism_record_is_missing(self):
        self.case(lambda runs, *_: edit_manifest(runs[REPEAT], lambda m: m.update(determinism=None)),
                  {"determinism_pair": ("missing", 1)})

    def test_a_manifest_status_that_disagrees_with_the_run_is_inconsistent(self):
        self.case(lambda runs, *_: edit_manifest(runs[PASS], lambda m: m["result"].update(status="fail")),
                  {"result_consistent": ("mismatch", 1)})

    def test_a_source_folder_that_is_a_symlink_leaves_the_source_digest_unknown(self):
        outside = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, True)
        (outside / "x.py").write_text("X = 1\n")  # sources the walk of the plugin folder would never list
        self.case(delta={"source_digest": ("unknown", 3)},  # one per evidence folder, all against the same digest
                  relink=lambda repo: (repo / PYP / "ue_agent_qa/extra").symlink_to(outside))

    def test_a_manifest_that_is_a_symlink_is_refused_even_with_the_same_bytes(self):
        self.case(delta={"manifest_valid": ("mismatch", 1)} | AFTER_MANIFEST,
                  relink=self.link_to_copy(f"evidence/{SAVE}/manifest.json"))

    def test_a_run_file_that_is_a_symlink_is_refused_even_with_the_same_bytes_and_size(self):
        self.case(delta={"file_integrity": ("mismatch", 1)} | unknown("result_consistent", "determinism_pair",
                                                                      "verdict_replay", "diff_replay"),
                  relink=self.link_to_copy(f"evidence/{REPEAT}/verdict.json", same_length=True))

    def test_a_manifest_above_64_kib_is_refused_even_when_the_extra_bytes_are_spaces(self):
        self.case(lambda runs, *_: runs[SAVE].update({"manifest.json": runs[SAVE]["manifest.json"].ljust(65537)}),
                  {"manifest_valid": ("mismatch", 1)} | AFTER_MANIFEST)


class ManifestRuleTests(unittest.TestCase):
    def manifest(self, run=SAVE):
        return json.loads((ROOT / "evidence" / run / "manifest.json").read_text(encoding="utf-8"))

    def refused(self, manifest, field):
        with self.assertRaises(ManifestError) as raised:
            prevalidate().check_e1(manifest)
        self.assertEqual((raised.exception.code, raised.exception.field), ("inconsistent", field))

    def test_the_real_manifests_pass(self):
        for run in (SAVE, PASS, REPEAT):
            self.assertIsNone(prevalidate().check_e1(self.manifest(run)), run)

    def test_a_repeated_role_names_the_second_occurrence(self):
        manifest = self.manifest()
        manifest["files"].append(dict(manifest["files"][1], name="other.json"))
        self.refused(manifest, "files.2.role")

    def test_a_baseline_named_after_another_image_names_the_file(self):
        manifest = self.manifest()
        manifest["files"][0]["name"] = "other.png"
        self.refused(manifest, "files.0.name")


class ReplayLevelTests(RepoCase):
    def test_a_verdict_that_does_not_replay_is_a_mismatch_even_with_a_matching_hash(self):
        self.case(lambda runs, *_: tamper_verdict(runs, record=True), {"verdict_replay": ("mismatch", 1)})

    def test_a_verdict_changed_without_its_hash_breaks_integrity_and_the_checks_that_read_it(self):
        self.case(lambda runs, *_: tamper_verdict(runs, record=False),
                  {"file_integrity": ("mismatch", 1)} | unknown("result_consistent", "determinism_pair",
                                                                "verdict_replay", "diff_replay"))

    def test_a_capture_that_cannot_be_decoded_leaves_the_replays_unknown(self):
        self.case(lambda runs, *_: replace(runs[PASS], "capture.png", runs[PASS]["capture.png"][:1000]),
                  unknown("verdict_replay", "diff_replay"))

    def test_a_size_mismatch_verdict_replays_when_the_capture_has_another_size(self):
        self.case(lambda runs, *_: incomparable_run(runs, same_size=False))

    def test_a_size_mismatch_verdict_is_refused_when_the_capture_has_the_baseline_size(self):
        self.case(lambda runs, *_: incomparable_run(runs, same_size=True),
                  {"verdict_replay": ("mismatch", 1), "diff_replay": ("mismatch", 1)})

    def test_a_verdict_above_64_kib_is_not_read_even_when_its_hash_matches(self):
        self.case(lambda runs, *_: replace(runs[REPEAT], "verdict.json", runs[REPEAT]["verdict.json"].ljust(65537)),
                  unknown("result_consistent", "determinism_pair", "verdict_replay", "diff_replay"))

    def test_an_image_is_refused_above_16_777_216_pixels_and_decoded_at_exactly_that_many(self):
        mod = prevalidate()

        def header(width, height):  # signature and header chunk only: enough for the ceiling, not for the decoder
            return b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\0\0\0"
        with self.assertRaises(mod._AboveCeiling):
            mod._image(header(4097, 4097))
        with self.assertRaises(PngError):
            mod._image(header(4096, 4096))


class CommandLineTests(RepoCase):
    def main(self, env, argv=None, repo=None):
        """(exit code, output path, stderr) of main run from `repo` with only `env` as inputs."""
        mod = prevalidate()
        out = pathlib.Path(tempfile.mkdtemp()) / "prevalidation.json"
        self.addCleanup(shutil.rmtree, out.parent, True)
        environ = {k: v for k, v in os.environ.items() if k not in INPUTS} | GIT_ENV | env
        before, stderr = os.getcwd(), io.StringIO()
        try:
            os.chdir(repo or before)
            with mock.patch.dict(os.environ, environ, clear=True), contextlib.redirect_stderr(stderr), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = mod.main(["--out", str(out)] if argv is None else argv)
        finally:
            os.chdir(before)
        return code, out, stderr.getvalue()

    def test_invalid_input_exits_with_2_and_writes_no_file(self):
        good = {"BASE_SHA": "a" * 40, "HEAD_SHA": "b" * 40, "PR_NUMBER": "7"}
        for name, value in [("BASE_SHA", "A" * 40), ("BASE_SHA", "a" * 39), ("HEAD_SHA", ""), ("PR_NUMBER", "0"),
                            ("PR_NUMBER", "007"), ("PR_NUMBER", "12345678901")]:
            with self.subTest(name=name, value=value):
                code, out, _ = self.main(good | {name: value})
                self.assertEqual((code, out.exists()), (2, False))
        code, out, _ = self.main(good, argv=[])
        self.assertEqual((code, out.exists()), (2, False), "no --out")

    def test_a_checkout_that_is_not_the_head_to_judge_exits_with_2(self):
        repo, (base, _) = self.tiny_repo()
        code, out, _ = self.main({"BASE_SHA": base, "HEAD_SHA": "1" * 40, "PR_NUMBER": "7"}, repo=repo)
        self.assertEqual((code, out.exists()), (2, False))

    def test_a_failing_file_list_exits_with_2(self):
        repo, (_, head) = self.tiny_repo()
        code, out, _ = self.main({"BASE_SHA": "1" * 40, "HEAD_SHA": head, "PR_NUMBER": "7"}, repo=repo)
        self.assertEqual((code, out.exists()), (2, False))

    def test_the_file_is_sorted_compact_json_and_the_exit_is_0(self):
        repo, (base, head) = self.tiny_repo()
        code, out, _ = self.main({"BASE_SHA": base, "HEAD_SHA": head, "PR_NUMBER": "7"}, repo=repo)
        text = out.read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertEqual(text, json.dumps(json.loads(text), sort_keys=True, separators=(",", ":")))
        self.assertEqual(json.loads(text)["checks"], expected())

    def test_an_unreadable_capture_leaves_no_text_of_the_pull_request_on_stderr(self):
        repo, env = self.build(lambda runs, *_: replace(runs[PASS], "capture.png", BROKEN_PNG))
        code, out, err = self.main(env, repo=repo)
        self.assertEqual(code, 0)
        self.assertNotIn("ZQXW", err)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["checks"],
                         expected(unknown("verdict_replay", "diff_replay")))

    def test_an_output_path_that_is_a_symlink_exits_with_2_and_leaves_its_target_alone(self):
        repo, (base, head) = self.tiny_repo()
        folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        target, link = folder / "target.txt", folder / "prevalidation.json"
        target.write_bytes(b"KEEP\n")
        link.symlink_to(target)
        code, _, _ = self.main({"BASE_SHA": base, "HEAD_SHA": head, "PR_NUMBER": "7"}, argv=["--out", str(link)], repo=repo)
        self.assertEqual((code, target.read_bytes()), (2, b"KEEP\n"))


class IsolationTests(unittest.TestCase):
    def test_the_validator_never_runs_a_module_planted_in_the_plugin_sources(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "tools").mkdir()
        shutil.copy2(ROOT / "tools/prevalidate.py", tmp / "tools/prevalidate.py")
        package = tmp / PYP / "ue_agent_qa"
        shutil.copytree(PY / "ue_agent_qa/core", package / "core", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(PY / "ue_agent_qa/__init__.py", package / "__init__.py")
        (tmp / PYP / "typing.py").write_text(f"print({PLANTED!r})\n")  # a module of the standard library, shadowed
        probe = ("import json, sys; sys.path.append(sys.argv[1]); import prevalidate, ue_agent_qa; "
                 "print(json.dumps([sorted(m for m in sys.modules if m.startswith('ue_agent_qa')), ue_agent_qa.__file__]))")
        done = subprocess.run([sys.executable, "-I", "-B", "-c", probe, str(tmp / "tools")], cwd=tmp, text=True,
                              capture_output=True, timeout=120)
        self.assertNotIn(PLANTED, done.stdout + done.stderr)  # first: it is the reason to fail today
        self.assertEqual(done.returncode, 0, done.stderr)
        modules, where = json.loads(done.stdout.splitlines()[-1])
        core = ("ue_agent_qa", "ue_agent_qa.core")
        self.assertEqual([m for m in modules if m not in core and not m.startswith("ue_agent_qa.core.")], [])
        self.assertTrue(pathlib.Path(where).resolve().is_relative_to(tmp.resolve()), where)


class ScopeTests(unittest.TestCase):
    def test_the_validation_flag_covers_what_the_first_step_runs_or_trusts(self):
        mod = prevalidate()
        env = {"BASE_SHA": STUB_BASE, "HEAD_SHA": STUB_HEAD, "PR_NUMBER": "7", "PR_BODY": "Closes #1", "CI_RESULT": "success"}
        for status, path, touches in [
                ("M", ".gitattributes", True), ("M", "tests/.gitattributes", True),
                ("M", "Demo/UEAgentQA/baselines/demo_front.png", True), ("A", "Demo/UEAgentQA/baselines", True),
                ("M", PYP + "ue_agent_qa/__init__.py", True), ("M", PYP + "ue_agent_qa/__init__.cpython-311-darwin.so", True),
                ("M", PYP + "typing.py", True), ("M", PYP + "ue_agent_qa/__pycache__/x.cpython-311.pyc", True),
                ("M", ".github/workflows/x.yml", True), ("M", "tools/x.py", True), ("M", PYP + "ue_agent_qa/core/x.py", True),
                ("M", "docs/x.md", False), ("M", PYP + "ue_agent_qa/toolsets/visual.py", False)]:
            with self.subTest(path=path):
                git_stub = GitStub([(status, path)], [])
                out = mod.run(ROOT, env, git=git_stub)
                self.assertEqual((out["touches_validation"], git_stub.unexpected), (touches, []))


if __name__ == "__main__":
    unittest.main()
