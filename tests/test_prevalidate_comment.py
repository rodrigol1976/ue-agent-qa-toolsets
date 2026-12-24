"""Acceptance tests of tools/prevalidate_comment.py, the GitHub side of the prevalidation comment: the API client, the
inputs, the pull request lookup and the validation list. The module is imported inside each test, so a missing module fails
that test with a clear message and not the whole run. The network is a server on 127.0.0.1."""

import http.client
import importlib
import json
import os
import pathlib
import shutil
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlsplit

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
import prevalidate  # noqa: E402

SHA, TOKEN, SENTINEL, RUNNER = "c" * 40, "ghs_secret-token-value", "SENTINEL-BODY-TEXT", "/runner/tmp"
FILE = {"filename": "docs/x.md"}
HEADERS = {"authorization": "Bearer " + TOKEN, "accept": "application/vnd.github+json",
           "x-github-api-version": "2022-11-28", "user-agent": "ue-agent-qa-prevalidation"}
VALID = {"GITHUB_TOKEN": TOKEN, "RUN_ID": "123456", "HEAD_SHA": SHA, "CONCLUSION": "success",
         "RUN_PATH": ".github/workflows/ci.yml", "ARTIFACT_DIR": RUNNER + "/prevalidation", "RUNNER_TEMP": RUNNER,
         "GITHUB_REPOSITORY": "octo/repo", "HEAD_REPOSITORY": "someone/fork", "HEAD_BRANCH": "feature/x"}


def comment():
    """The module under test, or a failure that says what is missing."""
    try:
        return importlib.import_module("prevalidate_comment")
    except ModuleNotFoundError as err:
        if err.name != "prevalidate_comment":
            raise
        raise AssertionError("tools/prevalidate_comment.py does not exist yet") from None


def raw(status, body=b"", *headers):
    """A raw HTTP/1.1 reply, byte for byte."""
    return ("HTTP/1.1 " + status + "".join("\r\n" + h for h in headers) + "\r\n\r\n").encode() + body


def ok(value, status="200 OK"):
    body = json.dumps(value).encode()
    return raw(status, body, f"Content-Length: {len(body)}")


def empty(status, *headers):
    return raw(status, b"", "Content-Length: 0", *headers)


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        lines = []
        while (line := self.rfile.readline()) not in (b"\r\n", b""):
            lines.append(line.decode().rstrip("\r\n"))
        head = {k.lower(): v for k, v in (line.split(": ", 1) for line in lines[1:])}
        self.server.seen.append((lines[0], head, self.rfile.read(int(head.get("content-length", 0)))))
        reply = self.server.replies.pop(0) if self.server.replies else b""
        if reply is None:
            self.server.release.wait()  # accepts and never answers, until the test ends
        self.wfile.write(reply or b"")


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        """A client that hangs up on a long reply is part of the cases: no traceback."""


class ClientTests(unittest.TestCase):
    def serve(self, *replies):
        """(an Api over a throwaway server on 127.0.0.1, the server): each connection gets the next raw reply, None
        stalls it, and `server.seen` lists what arrived as (request line, headers, body)."""
        mod = comment()
        server = _Server(("127.0.0.1", 0), _Handler)
        server.seen, server.replies, server.release = [], list(replies), threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.release.set(), server.shutdown(), server.server_close()))
        connect = lambda: http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=0.5)
        return mod.Api(TOKEN, "octo/repo", connect), server

    def test_a_reply_is_decoded_however_its_body_is_framed(self):
        chunked = raw("200 OK", b'6\r\n{"a": \r\n2\r\n1}\r\n0\r\n\r\n', "Transfer-Encoding: chunked")
        for name, reply in (("a length", ok({"a": 1})), ("chunks", chunked), ("a close", raw("200 OK", b'{"a": 1}', "Connection: close"))):
            with self.subTest(name):
                self.assertEqual(self.serve(reply)[0].call("GET", "/pulls"), {"a": 1})

    def test_every_other_outcome_is_an_error_that_leaks_neither_the_token_nor_the_body(self):
        mod, big = comment(), comment().MAX_RESPONSE + 1
        cases = [("a length above the body", raw("200 OK", b'{"a": 1}', "Content-Length: 99"), ""),
                 ("a length that is not a number", raw("200 OK", b"null", "Content-Length: abc"), ""),
                 ("a length with a sign", raw("200 OK", b"null", "Content-Length: +4"), ""),
                 ("a length given twice", raw("200 OK", b"null", "Content-Length: 4", "Content-Length: 4"), ""),
                 ("chunks cut short", raw("200 OK", b'8\r\n{"a"', "Transfer-Encoding: chunked"), ""),
                 ("a body above the ceiling", raw("200 OK", b"[" + b" " * (mod.MAX_RESPONSE - 1) + b"]", f"Content-Length: {big}"), ""),
                 ("a 404 with a body", raw("404 Not Found", SENTINEL.encode(), f"Content-Length: {len(SENTINEL)}"), "GET /pulls: HTTP 404"),
                 ("a redirect", empty("302 Found", "Location: http://127.0.0.1:1/x"), "HTTP 302"),
                 ("a server that never answers", None, "")]
        for name, reply, text in cases:
            with self.subTest(name):
                api, server = self.serve(reply)
                with self.assertRaises(mod.ApiError) as caught:
                    api.call("GET", "/pulls")
                self.assertEqual(len(server.seen), 1)  # nothing was followed or repeated
                self.assertIn(text, str(caught.exception))
                for secret in (TOKEN, SENTINEL):
                    self.assertNotIn(secret, str(caught.exception))

    def test_a_call_sends_the_token_the_required_headers_and_the_payload_as_json(self):
        api, server = self.serve(ok({"id": 5}, "201 Created"), empty("204 No Content"))
        self.assertEqual(api.call("POST", "/issues/7/comments", {"body": "hi"}), {"id": 5})
        self.assertIsNone(api.call("DELETE", "/issues/comments/5"))
        (line, head, body), (last, _, _) = server.seen
        self.assertEqual((line, json.loads(body), last), ("POST /repos/octo/repo/issues/7/comments HTTP/1.1", {"body": "hi"},
                                                          "DELETE /repos/octo/repo/issues/comments/5 HTTP/1.1"))
        self.assertEqual({key: head.get(key) for key in HEADERS}, HEADERS)

    def test_removing_the_label_accepts_a_label_that_is_already_absent(self):
        api, server = self.serve(empty("404 Not Found"), empty("500 Internal Server Error"))
        api.remove_label(7)
        self.assertEqual(server.seen[0][0], f"DELETE /repos/octo/repo/issues/7/labels/{comment().LABEL} HTTP/1.1")
        with self.assertRaises(comment().ApiError):
            api.remove_label(7)

    def test_a_listing_is_read_page_by_page_until_a_short_page(self):
        api, server = self.serve(ok([FILE] * 100), ok([FILE] * 100), ok([FILE] * 3))
        items, complete = api.pages("/pulls?state=open", 10)
        queries = [parse_qs(urlsplit(line.split()[1]).query) for line, _, _ in server.seen]
        self.assertEqual((len(items), complete), (203, True))
        self.assertEqual(queries, [{"state": ["open"], "per_page": ["100"], "page": [str(n)]} for n in (1, 2, 3)])

    def test_a_last_page_that_is_full_leaves_the_list_incomplete(self):
        api, server = self.serve(*[ok([FILE] * 100)] * 30)
        items, complete = api.pages("/pulls/7/files", 30)
        self.assertEqual((len(items), complete, len(server.seen)), (3000, False, 30))

    def test_more_than_ten_pages_of_open_pull_requests_is_an_error(self):
        api, server = self.serve(*[ok([pull(1)] * 100)] * 10)
        with self.assertRaises(comment().ApiError) as caught:
            comment().open_pulls(api)
        self.assertEqual(str(caught.exception), "GET /pulls?state=open: 1000 or more open pulls")
        self.assertEqual(len(server.seen), 10)


class ConnectionTests(unittest.TestCase):
    def test_the_production_connection_checks_the_certificate_and_gives_up_after_ten_seconds(self):
        mod = comment()
        conn = mod.connect_github()  # built and not connected: nothing here touches the network
        self.assertEqual((conn.host, conn.port, conn.timeout, mod.TIMEOUT, conn.sock), ("api.github.com", 443, 10, 10, None))
        self.assertEqual((conn._context.verify_mode, conn._context.check_hostname), (ssl.CERT_REQUIRED, True))


class InputsTests(unittest.TestCase):
    BAD = [("no token", {"GITHUB_TOKEN": None}), ("an empty token", {"GITHUB_TOKEN": ""}), ("no run id", {"RUN_ID": None}),
           ("a run id with a letter", {"RUN_ID": "12a"}), ("a run id of 21 digits", {"RUN_ID": "1" * 21}),
           ("an upper case head", {"HEAD_SHA": "C" * 40}), ("a short head", {"HEAD_SHA": "c" * 39}),
           ("a workflow file that is not ci.yml", {"RUN_PATH": ".github/workflows/other.yml"}), ("no workflow path", {"RUN_PATH": None}),
           ("no runner temp", {"RUNNER_TEMP": None}), ("the runner temp itself", {"ARTIFACT_DIR": RUNNER}),
           ("a relative runner temp", {"RUNNER_TEMP": "runner", "ARTIFACT_DIR": "runner/prevalidation"}),
           ("a repository owned by a dot", {"GITHUB_REPOSITORY": "./x"}), ("a repository named two dots", {"GITHUB_REPOSITORY": "x/.."}),
           ("a head repository owned by two dots", {"HEAD_REPOSITORY": "../x"}), ("a head repository named a dot", {"HEAD_REPOSITORY": "x/."}),
           ("the parent of the runner temp", {"ARTIFACT_DIR": RUNNER + "/.."}), ("a grandchild", {"ARTIFACT_DIR": RUNNER + "/a/b"}),
           ("a sibling with the same prefix", {"ARTIFACT_DIR": RUNNER + "x/prevalidation"}),
           ("the workspace", {"ARTIFACT_DIR": "/work/repo/prevalidation"}), ("no owner", {"GITHUB_REPOSITORY": "repo"}),
           ("a space in the repository", {"GITHUB_REPOSITORY": "a b/c"}), ("no head repository", {"HEAD_REPOSITORY": None}),
           ("a head repository of three parts", {"HEAD_REPOSITORY": "a/b/c"}), ("an empty branch", {"HEAD_BRANCH": ""}),
           ("a branch with a newline", {"HEAD_BRANCH": "a\nb"}), ("a branch of 256 characters", {"HEAD_BRANCH": "b" * 256})]

    def env(self, **changes):
        return {key: value for key, value in (VALID | changes).items() if value is not None}

    def test_valid_inputs_are_returned_and_a_conclusion_off_the_list_becomes_unknown(self):
        mod = comment()
        self.assertEqual(mod.read_inputs(self.env())["CONCLUSION"], "success")
        self.assertEqual(mod.read_inputs(self.env(CONCLUSION="weird"))["CONCLUSION"], "unknown")
        mod.read_inputs(self.env(RUN_ID="9" * 20, HEAD_BRANCH="b" * 255))  # the longest values still pass
        mod.read_inputs(self.env(GITHUB_REPOSITORY="x/...", HEAD_REPOSITORY="x/.github"))  # a name that only starts with dots passes

    def test_each_invalid_input_raises_the_same_fixed_message(self):
        mod = comment()
        for name, changes in self.BAD:
            with self.subTest(name):
                with self.assertRaises(mod.InputError) as caught:
                    mod.read_inputs(self.env(**changes))
                self.assertEqual(str(caught.exception), "invalid input")

    def test_the_script_run_in_isolated_mode_without_inputs_exits_2_with_the_fixed_message(self):
        comment()
        env = {key: value for key, value in os.environ.items() if key not in VALID}
        done = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools/prevalidate_comment.py")], cwd=ROOT, env=env,
                              text=True, capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (2, "", "prevalidate_comment: invalid input\n"))


class ImportPathTests(unittest.TestCase):
    def test_the_tools_folder_wins_the_import_of_prevalidate(self):
        rival = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, rival, True)
        (rival / "prevalidate.py").write_text("")  # a module of the same name, with none of the names the tool reads
        code = (f"import runpy, sys\nsys.path.append({str(rival)!r})\ntry:\n    runpy.run_path({str(ROOT / 'tools/prevalidate_comment.py')!r})\n"
                "except AttributeError:\n    pass\nprint(sys.modules['prevalidate'].__file__)")
        env = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")}
        done = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=ROOT, env=env, text=True, capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stderr, done.stdout.strip()), (0, "", str(ROOT / "tools/prevalidate.py")))


def pull(number, sha=SHA, repo="someone/fork", ref="feature/x"):
    return {"number": number, "head": {"sha": sha, "ref": ref, "repo": {"full_name": repo} if repo else None}}


class PullsAndListTests(unittest.TestCase):
    def test_a_pull_request_matches_only_by_head_commit_repository_and_branch(self):
        pulls = [pull(1, sha="d" * 40), pull(2), pull(3, repo="other/fork"), pull(4, ref="other"), pull(5, repo=None), pull(6)]
        found = comment().matching_pulls(pulls, SHA, "someone/fork", "feature/x")
        self.assertEqual([p["number"] for p in found], [2, 6])  # a fork on the same commit, another branch or no fork stay out

    def test_a_pull_of_another_shape_is_an_api_error(self):
        head = pull(5)["head"]
        bent = [("not a mapping", None), ("a null head", {**pull(5), "head": None}), ("a number that is text", {**pull(5), "number": "5"}),
                ("a head without a sha", {**pull(5), "head": {key: head[key] for key in ("ref", "repo")}}),
                ("a branch that is a number", pull(5, ref=7)), ("a repository that is text", {**pull(5), "head": {**head, "repo": "someone/fork"}}),
                ("a repository without a name", {**pull(5), "head": {**head, "repo": {}}})]
        for name, odd in bent:
            with self.subTest(name):
                with self.assertRaises(comment().ApiError) as caught:
                    comment().matching_pulls([pull(1), odd], SHA, "someone/fork", "feature/x")
                self.assertEqual(str(caught.exception), "GET /pulls?state=open: unexpected shape")

    def test_the_path_rule_of_the_validator_is_public(self):
        self.assertEqual([prevalidate.touches_validation(p) for p in ("tools/x.py", "docs/x.py")], [True, False])

    def test_the_validation_list_lights_up_for_a_rename_out_of_a_validated_folder_and_for_an_incomplete_list(self):
        cases = [("a validated path", [{"filename": "tools/x.py"}], True, True),
                 ("a rename out of tools", [{"filename": "docs/x.py", "previous_filename": "tools/x.py"}], True, True),
                 ("an unrelated path", [{"filename": "docs/x.py"}], True, False),
                 ("an incomplete list", [{"filename": "docs/x.py"}], False, True)]
        for name, files, complete, want in cases:
            with self.subTest(name):
                self.assertIs(comment().touched(files, complete), want)

    def test_a_file_entry_of_another_shape_is_an_api_error(self):
        cases = [("not a mapping", [None], True), ("no filename", [{}], True), ("a filename that is a number", [{"filename": 3}], True),
                 ("a previous filename that is null", [{"filename": "docs/x.py", "previous_filename": None}], True),
                 ("a bad entry in an incomplete list", [None], False)]
        for name, files, complete in cases:
            with self.subTest(name):
                with self.assertRaises(comment().ApiError) as caught:
                    comment().touched(files, complete)
                self.assertEqual(str(caught.exception), "pull files: unexpected shape")
