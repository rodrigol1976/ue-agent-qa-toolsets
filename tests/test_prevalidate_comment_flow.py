"""Acceptance tests of the comment job: main() over a real prevalidation document and a server on 127.0.0.1."""

import contextlib
import http.client
import io
import json
import pathlib
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from test_prevalidate import BODY, git
from test_prevalidate_comment import (FILE, SENTINEL, VALID, _Handler, _Server, comment, empty, ok, prevalidate, pull,
                                      raw)

MARKER = "<!-- ue-agent-qa:prevalidation -->"
TOUCHED = ("This pull request changes files the prevalidation relies on, so the label `prevalidation-not-ok` "
           "stays on whatever the result.")
BOT, LABEL, NO_FILE = "github-actions[bot]", "prevalidation-not-ok", "artifact: entries\n"  # NO_FILE: empty folder
PULLS, FILES = "GET /pulls?state=open&per_page=100&page=1", "GET /pulls/7/files?per_page=100&page=1"
COMMENTS = "GET /issues/7/comments?per_page=100&page=1"
PULL = "GET /pulls/7"  # the second look at the pull request, after its files
POST_LABEL, POST_COMMENT = "POST /issues/7/labels", "POST /issues/7/comments"
LABELED = [PULLS, FILES, PULL, POST_LABEL, COMMENTS, POST_COMMENT]
NOT_RUN = [PULLS, "GET /actions/runs/123456/artifacts?name=prevalidation", FILES, PULL, POST_LABEL, COMMENTS,
           POST_COMMENT]
NEW = [ok([{"name": LABEL}]), ok([]), ok({"id": 11}, "201 Created")]  # label on, no comment yet, comment created


class MainFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        repo = pathlib.Path(tempfile.mkdtemp())  # the validator's own document, from two commits that touch a note
        cls.addClassCleanup(shutil.rmtree, repo, True)
        git(repo, "init", "-q")
        for note in ("one", "two"):
            (repo / "notes.txt").write_text(note)
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-s", "-m", note)
        cls.head = git(repo, "rev-parse", "HEAD")
        cls.doc = prevalidate.run(repo, {"BASE_SHA": git(repo, "rev-parse", "HEAD~1"), "HEAD_SHA": cls.head,
                                         "PR_NUMBER": "7", "PR_BODY": BODY, "CI_RESULT": "success"})
        assert all(c["status"] == "ok" for c in cls.doc["checks"]), cls.doc["checks"]
        cls.pulls = ok([pull(7, sha=cls.head)])

    def drive(self, replies, doc=None, **changes):  # -> (exit code, stderr, request lines, JSON bodies) of main()
        temp = tempfile.mkdtemp()  # not resolved: on macOS it sits under a link
        self.addCleanup(shutil.rmtree, temp, True)
        (folder := pathlib.Path(temp, "prevalidation")).mkdir()
        if doc is not None:  # None: an empty folder
            (folder / "prevalidation.json").write_text(json.dumps(doc, separators=(",", ":")))
        env = VALID | {"RUNNER_TEMP": temp, "ARTIFACT_DIR": str(folder), "HEAD_SHA": self.head} | changes
        server = _Server(("127.0.0.1", 0), _Handler)
        server.seen, server.replies, server.release = [], list(replies), threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.release.set(), server.shutdown(), server.server_close()))
        connect = lambda: http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=0.5)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = comment().main(env, connect)
        self.assertEqual(out.getvalue(), "")
        lines = [line.removesuffix(" HTTP/1.1").replace("/repos/octo/repo", "", 1) for line, _, _ in server.seen]
        return code, err.getvalue(), lines, [json.loads(body) for _, _, body in server.seen if body]

    def listed(self, *others, files=(FILE,)):  # the replies for the pull request, its files and its reread, then more
        return [self.pulls, ok(files), ok(pull(7, sha=self.head)), *others]

    def body(self, doc, passed, touched=False):  # word for word, with a blank line before the table and the note
        rows = [f"| {c['id']} | {c['status']} | {c['count']} |" for c in doc["checks"]]
        return "\n".join([MARKER, f"Prevalidation of {self.head[:12]}: {passed} of 17 checks ok.", "",
                          "| check | status | count |", "|---|---|---|", *rows, *(["", TOUCHED] if touched else [])])

    def test_all_ok_edits_the_bot_comment_and_then_takes_the_label_off(self):  # T1
        other = {"id": 5, "user": {"login": "someone"}, "body": MARKER + "\nnot written by the bot"}
        mine = {"id": 9, "user": {"login": BOT}, "body": MARKER + "\nolder text"}
        got = self.drive(self.listed(ok([other, mine]), ok({"id": 9}), empty("404 Not Found")), self.doc)
        self.assertEqual(got, (0, "", [PULLS, FILES, PULL, COMMENTS, "PATCH /issues/comments/9",
                                       f"DELETE /issues/7/labels/{LABEL}"], [{"body": self.body(self.doc, 17)}]))

    def test_a_check_not_ok_puts_the_label_on_before_a_new_comment(self):  # T2
        doc = json.loads(json.dumps(self.doc))
        doc["checks"][0].update(status="suspect", count=3)
        got = self.drive(self.listed(*NEW), doc)
        self.assertEqual(got, (0, "", LABELED, [{"labels": [LABEL]}, {"body": self.body(doc, 16)}]))

    def test_a_change_to_a_file_the_validator_trusts_keeps_the_label_and_says_why(self):  # T3
        got = self.drive(self.listed(*NEW, files=[{"filename": "tools/x.py"}]), self.doc)
        self.assertEqual(got, (0, "", LABELED, [{"labels": [LABEL]}, {"body": self.body(self.doc, 17, True)}]))

    def without_artifact(self, total):  # main() on an empty folder after a failed ci run listing `total` artifacts
        replies = [self.pulls, ok({"total_count": total, "artifacts": []}), ok([FILE]), ok(pull(7, sha=self.head)),
                   *NEW]
        return self.drive(replies, None, CONCLUSION="failure")

    def test_a_run_without_the_artifact_says_the_prevalidation_did_not_run(self):  # T4
        text = f"{MARKER}\nPrevalidation of {self.head[:12]} did not run (ci: failure)."
        self.assertEqual(self.without_artifact(0), (0, NO_FILE, NOT_RUN, [{"labels": [LABEL]}, {"body": text}]))

    def test_an_artifact_that_exists_but_cannot_be_read_exits_2_after_writing(self):  # T5
        text = f"{MARKER}\nThe prevalidation result of {self.head[:12]} could not be read."
        self.assertEqual(self.without_artifact(1), (2, NO_FILE, NOT_RUN, [{"labels": [LABEL]}, {"body": text}]))

    def test_no_or_several_pulls_with_that_head_write_nothing(self):  # T6
        head = self.head[:12]
        cases = [("none", [], 0, f"prevalidate_comment: no open pull request has head {head}; nothing to do\n"),
                 ("two", [pull(7, sha=self.head), pull(8, sha=self.head)], 2,
                  f"prevalidate_comment: more than one open pull request has head {head}\n")]
        for name, pulls, code, text in cases:
            with self.subTest(name):
                self.assertEqual(self.drive([ok(pulls)], self.doc), (code, text, [PULLS], []))

    def test_an_api_error_exits_2_with_one_fixed_line(self):  # T7
        denied = raw("403 Forbidden", SENTINEL.encode(), f"Content-Length: {len(SENTINEL)}")
        want = (2, "prevalidate_comment: GET /pulls/7/files?per_page=100&page=1: HTTP 403\n", [PULLS, FILES], [])
        self.assertEqual(self.drive([self.pulls, denied], self.doc), want)

    def test_an_unexpected_reply_exits_2_without_its_text(self):  # T8
        for error in (KeyError, TypeError, AttributeError):
            with self.subTest(error.__name__), mock.patch.object(comment(), "run", side_effect=error(SENTINEL)):
                self.assertEqual(self.drive([], self.doc), (2, "prevalidate_comment: unexpected API reply\n", [], []))

    def test_a_malformed_artifact_list_exits_2_before_any_write(self):  # T9
        text = NO_FILE + "prevalidate_comment: artifact list: unexpected shape\n"
        for name, listing in (("a list", []), ("no count", {}), ("a text count", {"total_count": "1"}),
                              ("a True count", {"total_count": True}), ("a negative count", {"total_count": -1})):
            with self.subTest(name):
                self.assertEqual(self.drive([self.pulls, ok(listing)]), (2, text, NOT_RUN[:2], []))

    def test_head_moved_after_files_writes_nothing(self):  # T13
        moved = [("another head", pull(7, sha="e" * 40)),
                 ("another repository", pull(7, sha=self.head, repo="other/fork")),
                 ("another branch", pull(7, sha=self.head, ref="other"))]
        said = ("prevalidate_comment: the head of pull request #7 moved during the run; "
                "the run of the new head decides\n")
        for name, again in moved:
            with self.subTest(name):
                got = self.drive([self.pulls, ok([FILE]), ok(again)], self.doc)
                self.assertEqual(got, (0, said, [PULLS, FILES, PULL], []))

    def test_reread_error_exits_2_without_writes(self):  # T14
        failed = raw("500 Internal Server Error", SENTINEL.encode(), f"Content-Length: {len(SENTINEL)}")
        want = (2, "prevalidate_comment: GET /pulls/7: HTTP 500\n", [PULLS, FILES, PULL], [])
        self.assertEqual(self.drive([self.pulls, ok([FILE]), failed], self.doc), want)


class CommentTextTests(unittest.TestCase):
    def test_the_three_bodies_word_for_word(self):  # T10
        head, top = "0123456789ab" + "c" * 28, f"{MARKER}\nPrevalidation of 0123456789ab"
        table = "| check | status | count |\n|---|---|---|\n| a | ok | 0 |\n| b | suspect | 3 |"
        cases = [("read", [("a", "ok", 0), ("b", "suspect", 3)], False, f"{top}: 1 of 17 checks ok.\n\n{table}"),
                 ("did not run", None, False, f"{top} did not run (ci: failure)."),
                 ("not readable", None, True, f"{MARKER}\nThe prevalidation result of 0123456789ab could not be read.")]
        for name, checks, listed, want in cases:
            for hit, tail in ((False, ""), (True, "\n\n" + TOUCHED)):
                with self.subTest(f"{name}, touched {hit}"):
                    self.assertEqual(comment().comment_body(head, checks, listed, "failure", hit), want + tail)

    def test_only_a_bot_comment_with_the_marker_first_is_found(self):  # T11
        mine = lambda number, body: {"id": number, "user": {"login": BOT}, "body": body}
        cases = [("the marker on the second line", [mine(1, "intro\n" + MARKER)], None),
                 ("the marker with more text on its line", [mine(1, MARKER + " more")], None),
                 ("another author", [{**mine(2, MARKER), "user": {"login": "someone"}}], None),
                 ("a user that is null", [{**mine(3, MARKER), "user": None}], None),
                 ("a body that is null", [mine(4, None)], None),
                 ("two comments of the bot", [mine(6, MARKER + "\none"), mine(5, MARKER + "\ntwo")], 6),
                 ("a line end of CR LF", [mine(8, MARKER + "\r\ntext")], 8)]
        for name, comments, want in cases:
            with self.subTest(name):
                self.assertEqual(comment().find_comment(comments), want)

    def test_a_comment_entry_without_an_int_id_is_an_api_error(self):  # T12
        for name, entry in (("a text id", {"id": "9"}), ("a bool id", {"id": True}), ("not a mapping", "x")):
            with self.subTest(name), self.assertRaisesRegex(comment().ApiError, r"^issue comments: unexpected shape\Z"):
                comment().find_comment([{"id": 1, "user": {"login": BOT}, "body": MARKER}, entry])
