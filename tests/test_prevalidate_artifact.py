"""Acceptance tests of read_artifact in tools/prevalidate_comment.py: the prevalidation.json that the validator leaves in a
folder, read back as its 17 checks in order, or refused with one reason line on stderr and nothing from the file echoed.
The document is a real one: the validator over a throw-away git repository."""

import contextlib
import copy
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from test_prevalidate import GIT_ENV
from test_prevalidate_comment import SENTINEL, comment, prevalidate  # the latter puts tools/ on the import path

CHANGES = [  # (what is wrong with the document, how to break it, the reason code on stderr)
    ("an extra key", lambda d: d.update(extra=SENTINEL), "keys"), ("a missing key", lambda d: d.pop("checks"), "keys"),
    ("another schema", lambda d: d.update(schema=SENTINEL), "schema"),
    ("a schema version of True", lambda d: d.update(schema_version=True), "schema_version"),
    ("another schema version", lambda d: d.update(schema_version=2), "schema_version"),
    ("another pull request", lambda d: d.update(pr_number=8), "pr_number"),
    ("a pull request number of 7.0", lambda d: d.update(pr_number=7.0), "pr_number"),
    ("another head", lambda d: d.update(head_sha="d" * 40), "head_sha"),
    ("a flag that is not a bool", lambda d: d.update(touches_validation=1), "flags"),
    ("a flag of null", lambda d: d.update(behaviour_change=None), "flags"),
    ("16 checks", lambda d: d["checks"].pop(), "checks"), ("ids out of order", lambda d: d["checks"].insert(0, d["checks"].pop(1)), "checks"),
    ("a check that is null", lambda d: d["checks"].__setitem__(0, None), "checks"),
    ("a check with an extra key", lambda d: d["checks"][0].update(extra=SENTINEL), "checks"),
    ("a wrong level", lambda d: d["checks"][0].update(level=2), "level"),
    ("a level of True", lambda d: d["checks"][0].update(level=True), "level"),
    ("a status off the five", lambda d: d["checks"][0].update(status=SENTINEL), "status"),
    ("a status that is a list", lambda d: d["checks"][0].update(status=["ok"]), "status"),
    ("a negative count", lambda d: d["checks"][0].update(count=-1), "count"),
    ("a count that is a bool", lambda d: d["checks"][0].update(count=True), "count"),
    ("a count above a billion", lambda d: d["checks"][0].update(count=10 ** 9 + 1), "count")]


class ArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """A real document: the validator over a repository of two commits that touch only a note."""
        repo = pathlib.Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, repo, True)
        git = lambda *args: subprocess.run(["git", *args], cwd=repo, env=os.environ | GIT_ENV, capture_output=True,
                                           check=True, timeout=60).stdout.decode().strip()
        git("init", "-q")
        for note in ("one", "two"):
            (repo / "notes.txt").write_text(note)
            git("add", "-A")
            git("commit", "-q", "-s", "-m", note)
        cls.head = git("rev-parse", "HEAD")
        cls.doc = prevalidate.run(repo, {"BASE_SHA": git("rev-parse", "HEAD~1"), "HEAD_SHA": cls.head, "PR_NUMBER": "7",
                                         "PR_BODY": "", "CI_RESULT": "success"})

    def stage(self, doc=None):
        """A fresh artifact folder holding `doc` (the real one by default) as the only file, prevalidation.json."""
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "prevalidation").mkdir()
        (tmp / "prevalidation/prevalidation.json").write_bytes(json.dumps(doc or self.doc, separators=(",", ":")).encode())
        return tmp / "prevalidation"

    def read(self, folder):
        """(what read_artifact returns for PR 7 and the real head, what it writes to stderr); stdout must stay empty."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            found = comment().read_artifact(str(folder), 7, self.head)
        self.assertEqual(out.getvalue(), "")
        return found, err.getvalue()

    def test_a_real_document_is_read_into_the_17_states_whatever_its_flags_say(self):
        want = [(c["id"], c["status"], c["count"]) for c in self.doc["checks"]]
        self.assertEqual((self.read(self.stage()), len(want)), ((want, ""), 17))
        self.assertEqual(set(comment().STATUSES), set(prevalidate._RANK))
        flipped = copy.deepcopy(self.doc)
        flipped.update(behaviour_change=not flipped["behaviour_change"], touches_validation=not flipped["touches_validation"])
        self.assertEqual(self.read(self.stage(flipped)), (want, ""))
        flipped["checks"][16]["count"] = 10 ** 9  # the largest count is still read
        self.assertEqual(self.read(self.stage(flipped)), (want[:16] + [(want[16][0], want[16][1], 10 ** 9)], ""))
        full = self.stage()  # a file of exactly 64 KiB is still read
        (full / "prevalidation.json").write_bytes(json.dumps(self.doc).encode().ljust(64 * 1024))
        self.assertEqual(self.read(full), (want, ""))

    def test_each_departure_in_the_document_is_refused_with_its_own_reason_and_no_echo(self):
        for name, change, code in CHANGES:
            with self.subTest(name):
                doc = copy.deepcopy(self.doc)
                change(doc)
                self.assertEqual(self.read(self.stage(doc)), (None, f"artifact: {code}\n"))

    def test_a_folder_that_is_not_one_plain_json_file_is_refused_with_its_own_reason(self):
        text, path = json.dumps(self.doc).encode(), lambda f: f / "prevalidation.json"
        put = lambda f, data: path(f).write_bytes(data)

        def link_file(folder):
            shutil.move(folder / "prevalidation.json", folder.parent / "copy.json")
            os.symlink(folder.parent / "copy.json", folder / "prevalidation.json")

        def link_folder(folder):
            shutil.move(folder, folder.parent / "real")
            os.symlink(folder.parent / "real", folder)

        cases = [("an empty folder", lambda f: path(f).unlink(), "entries"),
                 ("a second entry", lambda f: (f / "other.txt").write_text("x"), "entries"),
                 ("another file name", lambda f: path(f).rename(f / "result.json"), "entries"),
                 ("a link to an identical copy", link_file, "file"),
                 ("a folder in place of the file", lambda f: (path(f).unlink(), path(f).mkdir()), "file"),
                 ("a file of 64 KiB and a byte", lambda f: put(f, text.ljust(65537)), "size"),
                 ("bytes that are not UTF-8", lambda f: put(f, b"\xff" + text), "encoding"), ("text that is not JSON", lambda f: put(f, b"{"), "json"),
                 ("nesting of 30000 levels", lambda f: put(f, b"[" * 30000 + b"]" * 30000), "json"),
                 ("a FIFO in place of the file", lambda f: (path(f).unlink(), os.mkfifo(path(f))), "file"),
                 ("a JSON list", lambda f: put(f, b"[]"), "keys"),
                 ("a folder that is a link", link_folder, "folder"), ("no folder", shutil.rmtree, "folder")]
        for name, break_it, code in cases:
            with self.subTest(name):
                folder = self.stage()
                break_it(folder)
                self.assertEqual(self.read(folder), (None, f"artifact: {code}\n"))

    def test_a_fifo_is_refused_without_blocking(self):
        for name, lie in (("a plain FIFO", False), ("a FIFO that lstat reports as a file", True)):
            with self.subTest(name):
                folder = self.stage()
                (fifo := folder / "prevalidation.json").unlink()
                os.mkfifo(fifo)
                real, found = os.lstat, []
                fake = lambda path, *a, **k: real(__file__) if lie and str(path) == str(fifo) else real(path, *a, **k)
                worker = threading.Thread(target=lambda: found.append(self.read(folder)), daemon=True)
                with mock.patch.object(os, "lstat", fake):
                    worker.start()
                    worker.join(5)
                    blocked = worker.is_alive()
                    if blocked:  # a writer lets a reader that is stuck in open() go on
                        os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
                        worker.join(5)
                self.assertFalse(blocked, "read_artifact blocks on a FIFO")
                self.assertEqual(found, [(None, "artifact: file\n")])

    def test_descriptor_closed_when_fstat_fails(self):  # also when os.fdopen fails: the descriptor is closed either way
        for broken in ("fstat", "fdopen"):
            with self.subTest(broken):
                folder = self.stage()
                real_open, real_close, opened, closed = os.open, os.close, [], []

                def spy_open(path, *args, **kwargs):  # keeps the descriptor that the artifact file gets
                    fd = real_open(path, *args, **kwargs)
                    if os.fspath(path) == str(folder / "prevalidation.json"):
                        opened.append(fd)
                    return fd

                def spy_close(fd):
                    closed.append(fd)
                    real_close(fd)

                try:
                    with contextlib.ExitStack() as stack:  # the three swaps last only as long as the call
                        stack.enter_context(mock.patch.object(os, "open", spy_open))
                        stack.enter_context(mock.patch.object(os, "close", spy_close))
                        stack.enter_context(mock.patch.object(os, broken, side_effect=OSError("disk error")))
                        got = self.read(folder)
                    self.assertEqual(got, (None, "artifact: file\n"))  # the refusal of today stays
                    self.assertEqual(len(opened), 1)
                    self.assertIn(opened[0], closed, "the descriptor of the artifact file stays open")
                finally:
                    for fd in opened:  # a descriptor left open must not leak into the next test
                        if fd not in closed:
                            with contextlib.suppress(OSError):
                                real_close(fd)
