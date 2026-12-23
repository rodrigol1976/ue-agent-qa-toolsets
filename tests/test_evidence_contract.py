"""L1 acceptance: evidence collection and recording (`ue_agent_qa.toolsets._evidence`), no editor.

The module is loaded by path under a private name: `toolsets/__init__.py` imports `toolset_registry`, which
exists only in the editor. Contract, pinned by behaviour:
  - `collect_source_sha256(root)`: the `manifest.source_digest` rule over the `.py` files read from disk;
  - `read_git_commit(dir)`: HEAD of the nearest `.git` above `dir` (directory, or worktree file with `gitdir:`
    and `commondir`), loose ref or `packed-refs`, else `None`; no subprocess;
  - `read_host_os` / `read_engine_version`: printable text cut to 64 / 128 from injected readers;
  - `find_previous_run`: newest sibling run below the current `run_id` with the same command and baseline hashes
    whose verdict bytes match its manifest; any other run is skipped; none found is `None`;
  - `record_run` / `write_manifest`: the file written is valid and equal to the manifest returned.
Every root is a fresh temporary directory, `.git` trees are text files, expected digests come from `hashlib`.
"""
import ast
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone

from ue_agent_qa import __version__
from ue_agent_qa.core import manifest

COMMIT, OTHER = "0123456789abcdef0123456789abcdef01234567", "fedcba9876543210fedcba9876543210fedcba98"
SAVE_ARGS = {"name": "demo_front", "overwrite": False}
ARGS = {"name": "demo_front", "max_changed_ratio": 0.001, "pixel_tolerance": 8}
COMMAND = {"toolset": manifest.TOOLSET, "tool": "compare_to_baseline", "arguments": ARGS}
BASELINE_PNG, BASELINE_JSON = b"baseline-png", b'{"v": 1}'
NOW = datetime(2026, 12, 22, 17, 5, 9, tzinfo=timezone.utc)
RUN_FILES = (("capture", "capture.png", b"cap"), ("capture_sidecar", "capture.json", b"{}"),
             ("diff", "diff.png", b"diff"), ("verdict", "verdict.json", b""))
SOURCES = {"ue_agent_qa/__init__.py": b"V = 1\n", "ue_agent_qa/core/ids.py": b"import re\n", "extra/t.py": b"x = 2\n"}
IGNORED = {"ue_agent_qa/tests/test_a.py": b"assert 1\n", "ue_agent_qa/core/__pycache__/ids.py": b"c\n", "n.txt": b"t\n"}


def sha(data):
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def rid(hhmm):
    return "20261222T%s00Z" % hhmm


def expected_digest(files):
    """The digest rule written out by hand: `<path>\\0<sha256>\\n` lines, sorted by path."""
    return sha("".join("%s\0%s\n" % (path, sha(files[path])) for path in sorted(files)))


def verdict_text(verdict="pass", ratio=0.0, mean_abs_error=None):
    """A verdict of 100 pixels; `ratio` sets the counts, `mean_abs_error` (when given) adds the fine metric."""
    metrics = {"changed_pixels": round(ratio * 100), "total_pixels": 100, "changed_ratio": ratio}
    if mean_abs_error is not None:
        metrics["mean_abs_error"] = mean_abs_error
    return json.dumps({"verdict": verdict, "reason": "", "metrics": metrics}) + "\n"


def result_sha(text):
    return manifest.result_digest(json.loads(text))


def entry(role, location, name, digest, size=1):
    return {"role": role, "location": location, "name": name, "sha256": digest, "bytes": size}


def sample(run_id, tool="save_baseline", arguments=SAVE_ARGS, extra=(), status="saved", base=sha("b"), side=sha("s"),
           **fixed):
    files = [entry("baseline", "baselines", "demo_front.png", base),
             entry("baseline_sidecar", "baselines", "demo_front.json", side)] + list(extra)
    call = dict(run_id=run_id, created_at="2026-12-22T17:05:09Z", tool_version="0.1.0", tool_commit=None,
                source_sha256=sha("src"), engine_version="5.8.3", host_os="Darwin 15.2", tool=tool,
                arguments=arguments, files=files, status=status)
    return manifest.build_manifest(**dict(call, **fixed))


def evidence_path():
    return os.path.join(os.path.dirname(importlib.util.find_spec("ue_agent_qa").origin), "toolsets", "_evidence.py")


_LOADED = []


def load_evidence():
    """The module under test, loaded once by path (FileNotFoundError while the file does not exist)."""
    if not _LOADED:
        spec = importlib.util.spec_from_file_location("_evidence_under_test", evidence_path())
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _LOADED.append(module)
    return _LOADED[0]


class Case(unittest.TestCase):
    def setUp(self):
        self.ev = load_evidence()
        self.root = tempfile.mkdtemp(prefix="evidence-l1-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def put(self, *parts, data=b""):
        os.makedirs(os.path.dirname(self.path(*parts)), exist_ok=True)
        with open(self.path(*parts), "wb") as handle:
            handle.write(data.encode("utf-8") if isinstance(data, str) else data)
        return self.path(*parts)


class SourceDigestTests(Case):
    def digest_of(self, sources, ignored=IGNORED):
        for path, data in {**sources, **ignored}.items():
            self.put("py", *path.split("/"), data=data)
        return self.ev.collect_source_sha256(self.path("py"))

    def test_digest_is_the_sorted_path_and_hash_lines_of_the_py_files_and_follows_every_byte(self):
        self.assertEqual(self.digest_of(SOURCES), expected_digest(SOURCES))
        for path in SOURCES:
            with self.subTest(path=path):
                changed = dict(SOURCES, **{path: SOURCES[path] + b"#"})
                self.assertEqual(self.digest_of(changed), expected_digest(changed))
                self.assertNotEqual(expected_digest(changed), expected_digest(SOURCES))

    def test_changing_a_discarded_file_keeps_the_digest(self):
        for path in IGNORED:
            with self.subTest(path=path):
                self.assertEqual(self.digest_of(SOURCES, dict(IGNORED, **{path: b"other"})), expected_digest(SOURCES))


class GitCommitTests(Case):
    def repo(self, name, files):
        for path, data in files.items():
            self.put(name, ".git", *path.split("/"), data=data)
        return self.path(name)

    def test_commit_is_read_from_every_repository_layout_from_the_root_and_from_below(self):
        head = {"HEAD": "ref: refs/heads/main\n"}
        packed = "# pack-refs with: peeled \n%s refs/heads/dev\n^%s\n%s refs/heads/main\n"
        layouts ={"loose ref": dict(head, **{"refs/heads/main": COMMIT + "\n"}),
                   "packed refs only": dict(head, **{"packed-refs": packed % (OTHER, OTHER, COMMIT)}),
                   "detached HEAD": {"HEAD": COMMIT + "\n"}}
        for i, (label, files) in enumerate(layouts.items()):
            with self.subTest(layout=label):
                work = self.repo("r%d" % i, files)
                os.makedirs(os.path.join(work, "a", "b"))
                self.assertEqual(self.ev.read_git_commit(work), COMMIT)
                self.assertEqual(self.ev.read_git_commit(os.path.join(work, "a", "b")), COMMIT)

    def test_worktree_file_resolves_gitdir_and_commondir_for_a_ref_only_in_the_common_folder(self):
        for style in ("relative", "absolute"):
            with self.subTest(commondir=style):
                main, common = "main-" + style, "../.." if style == "relative" else self.path("main-" + style, ".git")
                self.repo(main, {"refs/heads/feat": COMMIT + "\n", "worktrees/wt/HEAD": "ref: refs/heads/feat\n",
                                 "worktrees/wt/commondir": common + "\n"})
                self.put("wt-" + style, ".git", data="gitdir: ../%s/.git/worktrees/wt\n" % main)
                self.assertEqual(self.ev.read_git_commit(self.path("wt-" + style)), COMMIT)

    def test_a_repository_that_cannot_answer_is_none_and_never_raises(self):
        head = {"HEAD": "ref: refs/heads/main\n"}
        broken = {"ref in no file": dict(head, **{"packed-refs": "%s refs/heads/dev\n" % COMMIT}),
                  "HEAD not utf-8": {"HEAD": b"\xff\xfe\x00ref: refs/heads/main\n", "refs/heads/main": COMMIT},
                  "loose ref not a hash": dict(head, **{"refs/heads/main": "not-a-hash\n"}),
                  "ref only in a comment": dict(head, **{"packed-refs": "# %s refs/heads/main\n" % COMMIT})}
        for i, (label, files) in enumerate(broken.items()):
            with self.subTest(broken=label):
                self.assertIsNone(self.ev.read_git_commit(self.repo("b%d" % i, files)))
        self.put("w", ".git", data="not a pointer\n")
        os.makedirs(self.path("empty"))
        self.assertIsNone(self.ev.read_git_commit(self.path("w")))
        self.assertIsNone(self.ev.read_git_commit(self.path("empty")))


class ReaderTests(Case):
    def test_host_os_joins_system_and_mac_version_cleans_cuts_at_64_and_falls_back_to_unknown(self):
        table = (("Darwin", "15.2", "Darwin 15.2"), ("Linux", "", "Linux"), ("", "15.2", "15.2"), ("", "", "unknown"),
                 ("Dar\x00win\x1b", "15.2", "Darwin 15.2"), ("D" * 64, "", "D" * 64), ("D" * 100, "15", "D" * 64))
        for system, mac, want in table:
            with self.subTest(system=system[:12], mac=mac):
                got = self.ev.read_host_os(system=lambda: system, mac_ver=lambda: (mac, ("", "", ""), "arm64"))
                self.assertEqual(got, want)

    def test_engine_version_keeps_printable_text_up_to_128_and_drops_control_characters(self):
        version = "5.8.3-12345+++UE5+Release-5.8 (build 7)"
        for raw, want in ((version, version), ("5.8.\x003", "5.8.3"), ("E" * 128, "E" * 128), ("E" * 129, "E" * 128)):
            with self.subTest(raw=raw[:12]):
                self.assertEqual(self.ev.read_engine_version(lambda: raw), want)


class PreviousRunTests(Case):
    DEFECTS = {
        "another tool": {"tool": "save_baseline"}, "another pixel_tolerance": {"tolerance": 9},
        "another baseline": {"base": sha("x")}, "another baseline sidecar": {"side": sha("x")},
        "manifest run_id differs from the folder": {"manifest_id": rid("0001")},
        "verdict bytes changed after the manifest": {"listed": 0.9}, "verdict.json missing": {"with_verdict": False},
        "invalid manifest": {"raw": b'{"schema": "ue-agent-qa.evidence-manifest"}'},
        "manifest above the size ceiling": {"raw": b" " * (manifest.MAX_MANIFEST_BYTES + 1)},
        "folder that is not a run_id": {"folder": "1999-notes"},
    }

    def run_folder(self, run_id, folder=None, tool="compare_to_baseline", tolerance=8, base=sha("b"), side=sha("s"),
                   ratio=0.0, listed=None, manifest_id=None, raw=None, vname="verdict.json", with_verdict=True):
        """A run folder under `visual/`; an option spoils one item. Returns what `find_previous_run` must give."""
        text, dest = verdict_text(ratio=ratio), ("visual", folder or run_id)
        listed_text = text if listed is None else verdict_text(ratio=listed)
        extra = [entry("capture", "run", "capture.png", sha("c")), entry("diff", "run", "diff.png", sha("e")),
                 entry("capture_sidecar", "run", "capture.json", sha("d")), entry("verdict", "run", vname, sha(listed_text))]
        built = (sample(manifest_id or run_id, base=base, side=side) if tool == "save_baseline" else
                 sample(manifest_id or run_id, tool, dict(ARGS, pixel_tolerance=tolerance), extra, "pass", base, side))
        self.put(*dest, "manifest.json", data=manifest.dumps_manifest(built) if raw is None else raw)
        if with_verdict:
            self.put(*dest, vname, data=text)
        return run_id, result_sha(text)

    def find(self, current=rid("1200")):
        return self.ev.find_previous_run(self.path("visual"), current, COMMAND, sha("b"), sha("s"))

    def test_the_newest_run_below_the_current_one_wins_and_the_digest_is_of_its_verdict(self):
        runs = {hhmm: self.run_folder(rid(hhmm), ratio=ratio)
                for hhmm, ratio in (("1000", 0.1), ("1100", 0.2), ("1200", 0.3), ("1300", 0.4))}
        self.assertEqual(self.find(), runs["1100"])

    def test_a_labelled_run_id_is_a_candidate_and_the_verdict_name_comes_from_its_manifest(self):
        self.run_folder(rid("1000"))
        want = self.run_folder("20261222T105959Z-nightly", ratio=0.5, vname="outcome.json")
        self.assertEqual(self.find(rid("1100")), want)

    def test_a_defective_run_is_skipped_and_the_search_goes_on_to_the_older_one(self):
        for label, spoil in self.DEFECTS.items():
            with self.subTest(defect=label):
                shutil.rmtree(self.path("visual"), ignore_errors=True)
                older = self.run_folder(rid("1000"), ratio=0.1)
                self.run_folder(rid("1100"), ratio=0.2, **spoil)
                self.assertEqual(self.find(), older)

    def test_nothing_qualifying_is_none(self):
        os.makedirs(self.path("visual"))
        self.assertIsNone(self.find())
        self.run_folder(rid("1200"))
        self.run_folder(rid("1300"))
        self.assertIsNone(self.find())


class RecordRunTests(Case):
    def setUp(self):
        super().setUp()
        self.put("py", "ue_agent_qa", "a.py", data=b"A = 1\n")
        self.put("py", "ue_agent_qa", "tests", "t.py", data=b"T = 1\n")
        self.put("proj", ".git", "HEAD", data="ref: refs/heads/main\n")
        self.put("proj", ".git", "refs", "heads", "main", data=COMMIT + "\n")

    def record(self, run_id, tool="compare_to_baseline", verdict=None, drop=None, **overrides):
        compare, text = tool == "compare_to_baseline", verdict or verdict_text()
        files = [("baseline", "baselines", self.put("baselines", "demo_front.png", data=BASELINE_PNG)),
                 ("baseline_sidecar", "baselines", self.put("baselines", "demo_front.json", data=BASELINE_JSON))]
        for role, name, data in RUN_FILES if compare else ():
            files.append((role, "run", self.put("visual", run_id, name, data=text if role == "verdict" else data)))
        call = dict(run_dir=self.path("visual", run_id), run_id=run_id, tool=tool,
                    arguments=ARGS if compare else SAVE_ARGS,
                    files=[item for item in files if item[0] != drop], python_root=self.path("py"),
                    status=json.loads(text)["verdict"] if compare else "saved", project_dir=self.path("proj"),
                    engine_version="5.8.3-test", host_os="Darwin 15.2", now=lambda: NOW)
        call.update(overrides)
        return self.ev.record_run(**call), call["run_dir"]

    def test_save_baseline_manifest_is_written_valid_equal_to_the_one_returned_and_complete(self):
        returned, run_dir = self.record(rid("1000"), "save_baseline", visual_dir=self.path("visual"))
        with open(os.path.join(run_dir, "manifest.json"), "rb") as handle:
            self.assertEqual(manifest.loads_manifest(handle.read()), returned)
        self.assertEqual(os.listdir(run_dir), ["manifest.json"])
        self.assertEqual(returned, sample(
            rid("1000"), tool_version=__version__, tool_commit=COMMIT, engine_version="5.8.3-test",
            source_sha256=expected_digest({"ue_agent_qa/a.py": b"A = 1\n"}),
            files=[entry("baseline", "baselines", "demo_front.png", sha(BASELINE_PNG), len(BASELINE_PNG)),
                   entry("baseline_sidecar", "baselines", "demo_front.json", sha(BASELINE_JSON), len(BASELINE_JSON))]))

    def test_determinism_pairs_only_the_previous_comparison(self):
        v1, v2 = verdict_text("pass", 0.0), verdict_text("fail", 0.25)
        cmp, save = "compare_to_baseline", "save_baseline"
        order = (("0900", save, None), ("1000", cmp, v1), ("1100", cmp, v1), ("1130", save, None), ("1200", cmp, v2))
        got = {hhmm: self.record(rid(hhmm), tool, verdict=text)[0] for hhmm, tool, text in order}
        self.assertEqual([got[k]["determinism"] for k in ("0900", "1000", "1130")], [None, None, None])
        self.assertEqual(got["1100"]["determinism"], {"previous_run_id": rid("1000"), "equal": True,
                         "previous_result_sha256": result_sha(v1), "result_sha256": result_sha(v1)})
        self.assertEqual(got["1200"]["determinism"], {"previous_run_id": rid("1100"), "equal": False,
                         "previous_result_sha256": result_sha(v1), "result_sha256": result_sha(v2)})
        self.assertEqual([got[k]["result"]["status"] for k in ("1100", "1200")], ["pass", "fail"])
        self.assertEqual([item["role"] for item in got["1200"]["files"]],
                         ["baseline", "baseline_sidecar", "capture", "capture_sidecar", "diff", "verdict"])

    def test_fine_metric_noise_keeps_pair_equal(self):
        quiet = verdict_text("pass", 0.0, mean_abs_error=0.11353395936289283)
        noisy = verdict_text("pass", 0.0, mean_abs_error=0.11427538565870139)
        moved = verdict_text("pass", 0.01, mean_abs_error=0.11427538565870139)
        self.assertNotEqual(quiet, noisy)
        got = {hhmm: self.record(rid(hhmm), verdict=text)[0] for hhmm, text in (("1000", quiet), ("1100", noisy),
                                                                              ("1200", moved))}
        same = sha('{"metrics":{"changed_pixels":0,"total_pixels":100},"reason":"","verdict":"pass"}')
        other = sha('{"metrics":{"changed_pixels":1,"total_pixels":100},"reason":"","verdict":"pass"}')
        self.assertIsNone(got["1000"]["determinism"])
        self.assertEqual(got["1100"]["determinism"], {"previous_run_id": rid("1000"), "equal": True,
                                                     "previous_result_sha256": same, "result_sha256": same})
        self.assertEqual(got["1200"]["determinism"], {"previous_run_id": rid("1100"), "equal": False,
                                                     "previous_result_sha256": same, "result_sha256": other})

    def test_a_refused_manifest_leaves_no_manifest_and_no_leftover(self):
        known = {"capture.png", "capture.json", "diff.png", "verdict.json"}
        for label, kwargs in (("status of another tool", dict(tool="save_baseline", status="pass")),
                              ("missing baseline sidecar", dict(drop="baseline_sidecar"))):
            with self.subTest(refused=label):
                with self.assertRaises(manifest.ManifestError):
                    self.record(rid("1000"), **kwargs)
                run_dir = self.path("visual", rid("1000"))
                self.assertLessEqual(set(os.listdir(run_dir) if os.path.isdir(run_dir) else ()), known)

    def test_write_manifest_creates_the_folder_replaces_atomically_and_keeps_the_old_file_on_refusal(self):
        run_dir, second = self.path("a", "b"), sample(rid("1100"))
        path = self.ev.write_manifest(run_dir, sample(rid("1000")))
        self.assertEqual(path, os.path.join(run_dir, "manifest.json"))
        self.assertEqual(self.ev.write_manifest(run_dir, second), path)
        with self.assertRaises(manifest.ManifestError):
            self.ev.write_manifest(run_dir, {"schema": "x"})
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), manifest.dumps_manifest(second))
        self.assertEqual(os.listdir(run_dir), ["manifest.json"])

    def test_file_entry_reads_name_hash_and_size_from_the_disk(self):
        path = self.put("deep", "dir", "demo_front.png", data=BASELINE_PNG)
        self.assertEqual(self.ev.file_entry("baseline", "baselines", path),
                         entry("baseline", "baselines", "demo_front.png", sha(BASELINE_PNG), len(BASELINE_PNG)))

    def test_plugin_python_root_is_two_levels_above_the_toolsets_folder(self):
        want = os.path.dirname(os.path.dirname(os.path.dirname(evidence_path())))
        self.assertEqual(os.path.realpath(self.ev.plugin_python_root()), os.path.realpath(want))


BAD_IMPORTS = frozenset({"unreal", "toolset_registry", "subprocess", "_paths", "_native"})
BAD_USES = frozenset({("os", "system"), ("os", "popen"), ("platform", "processor")})
CONTROL_ACCUSED = ["import unreal", "from subprocess import run", "from ._paths import project_dir",
                   "from . import _native", "try:\n    import toolset_registry\nexcept ImportError:\n    pass",
                   "import os\nos.popen('x')", "def f():\n    return platform.processor()"]
CONTROL_CLEAN = ["def f():\n    import unreal", "def f():\n    from ._paths import project_dir",
                 "import platform\nplatform.system()", "import os\nos.walk('.')", "# import unreal",
                 "s = 'import unreal'", "import unrealish\nimport my_subprocess"]


def load_time_nodes(node):
    """Nodes that run when the module loads: everything but function bodies."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            yield from load_time_nodes(child)


def offences(source):
    """Editor imports at load time, and process or processor reads anywhere (empty list = clean)."""
    tree, found = ast.parse(source), []
    for node in load_time_nodes(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] + ([node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            found += [n for n in names if BAD_IMPORTS & set(n.split("."))]
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            use = (node.value.id, node.attr)
            found += ["%s.%s" % use] if use in BAD_USES else []
        if isinstance(node, ast.ImportFrom):
            found += ["%s.%s" % (node.module, a.name) for a in node.names if (node.module, a.name) in BAD_USES]
    return found


class SeamScanTests(Case):
    def test_the_module_imports_no_editor_module_at_load_time_and_starts_no_process(self):
        with open(evidence_path(), encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("def record_run", source)
        self.assertEqual(offences(source), [])


class SeamScanControlTests(unittest.TestCase):
    def test_the_scan_accuses_every_positive_control_and_clears_every_near_miss(self):
        for source in CONTROL_ACCUSED:
            with self.subTest(accused=source):
                self.assertNotEqual(offences(source), [])
        for source in CONTROL_CLEAN:
            with self.subTest(clean=source):
                self.assertEqual(offences(source), [])


# Second guard, wider than `offences` (which only bans editor modules at load time): process,
# network and processor access ANYWHERE in the module, function bodies and aliases included.
# `visual.py` and `verdict.py` reuse it (test_visual_tool_contract).
PROCESS_MODULES = frozenset({"subprocess", "multiprocessing", "socket", "urllib"})
PROCESS_ACCUSED = [
    "import subprocess", "def f():\n    import subprocess", "def f():\n    from subprocess import run",
    "import multiprocessing", "import socket", "def f():\n    import socket as s", "from urllib import request",
    "import urllib.parse", "import http.client", "from http import client", "from http.client import HTTPConnection",
    "import os\nos.system('x')", "import os\nos.popen('x')", "import os\nos.execv('x', [])",
    "import os\nos.spawnl(0, 'x')", "import os\nos.posix_spawn('x', [], {})", "import os\nos.fork()",
    "import os\nos.forkpty()", "from os import system", "from os import fork", "import os as o\no.popen('x')",
    "def f():\n    return platform.processor()", "from platform import processor"]
PROCESS_CLEAN = [
    "import os\nos.walk('.')\nos.path.join('a', 'b')", "import os\nos.environ.get('A')\nos.getcwd()",
    "import sys\nsys.executable", "import platform\nplatform.system()", "from os import path",
    "import http\nhttp.HTTPStatus", "from http import HTTPStatus", "import my_socket\nimport subprocess_tools",
    "import socketserver", "# import subprocess", "s = 'import socket'\nt = 'os.system'",
    "def forked():\n    return 1\nforked()", "import json\nimport hashlib"]


def banned_module(dotted):
    return dotted.split(".")[0] in PROCESS_MODULES or dotted == "http.client" or dotted.startswith("http.client.")


def banned_use(module, attr):
    if module == "platform":
        return attr == "processor"
    return module == "os" and (attr in ("system", "popen") or attr.startswith(("exec", "spawn", "posix_spawn", "fork")))


def process_offences(source):
    """Banned process, network or processor access anywhere in `source` (empty list = clean)."""
    tree, found, alias = ast.parse(source), [], {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                alias[item.asname or item.name.split(".")[0]] = item.name.split(".")[0]
                found += [item.name] if banned_module(item.name) else []
        elif isinstance(node, ast.ImportFrom) and not node.level:
            found += ["%s.%s" % (node.module, item.name) for item in node.names
                      if banned_module("%s.%s" % (node.module, item.name)) or banned_use(node.module, item.name)]
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if banned_use(alias.get(node.value.id, node.value.id), node.attr):
                found.append("%s.%s" % (node.value.id, node.attr))
    return found


class ProcessScanTests(Case):
    def test_the_evidence_module_starts_no_process_and_opens_no_connection_anywhere(self):
        with open(evidence_path(), encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("def record_run", source)
        self.assertEqual(process_offences(source), [])


class ProcessScanControlTests(unittest.TestCase):
    def test_the_scan_accuses_every_positive_control_and_clears_every_near_miss(self):
        for source in PROCESS_ACCUSED:
            with self.subTest(accused=source):
                self.assertNotEqual(process_offences(source), [])
        for source in PROCESS_CLEAN:
            with self.subTest(clean=source):
                self.assertEqual(process_offences(source), [])


if __name__ == "__main__":
    unittest.main()
