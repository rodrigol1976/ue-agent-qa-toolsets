"""GitHub side of the prevalidation comment: reads the inputs and the artifact, then keeps one comment of its own
and the label on the pull request.

Invalid input writes a fixed message to stderr and exits with 2 before any network call. The token and reply bodies
never reach the output; an API failure or an unexpected reply exits with 2 after one fixed line on stderr."""
import http.client
import json
import os
import re
import stat
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)  # python -I leaves the folder of the script out of sys.path
if sys.path[:1] != [_HERE]:
    sys.path.insert(0, _HERE)

import prevalidate  # noqa: E402  the path rule of the validator

MAX_RESPONSE = 16 * 1024 * 1024  # bytes of one reply body
MAX_JSON = 64 * 1024  # the prevalidation.json
ARTIFACT = "prevalidation.json"
STATUSES = ("ok", "suspect", "unknown", "missing", "mismatch")
_TOP = {"schema", "schema_version", "pr_number", "head_sha", "behaviour_change", "touches_validation", "checks"}
_ITEM = {"id", "level", "status", "count"}
TIMEOUT = 10  # seconds of each connect or read of an API connection, not of the whole call
PER_PAGE = 100
LABEL = "prevalidation-not-ok"
MARKER = "<!-- ue-agent-qa:prevalidation -->"  # first line of the one comment the job keeps
BOT = "github-actions[bot]"
ARTIFACT_NAME = "prevalidation"
TOUCHED = ("This pull request changes files the prevalidation relies on, so the label `prevalidation-not-ok` "
           "stays on whatever the result.")
CI_WORKFLOW = ".github/workflows/ci.yml"
CONCLUSIONS = ("success", "failure", "cancelled", "skipped", "timed_out", "action_required", "neutral", "stale",
               "startup_failure")
_PART = r"(?!\.{1,2}(?:/|\Z))[A-Za-z0-9_.-]+"
_REPO = _PART + "/" + _PART
_INPUTS = {"GITHUB_TOKEN": r"\S+", "RUN_ID": r"[0-9]{1,20}", "HEAD_SHA": r"[0-9a-f]{40}",
           "RUN_PATH": re.escape(CI_WORKFLOW), "RUNNER_TEMP": r".+", "ARTIFACT_DIR": r".+", "GITHUB_REPOSITORY": _REPO,
           "HEAD_REPOSITORY": _REPO, "HEAD_BRANCH": r"[^\x00-\x1f\x7f]{1,255}"}


class ApiError(Exception):
    """A failed API call, named by method, route and at most the HTTP status: never the token nor the reply body."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class InputError(Exception):
    """An input of the step is missing or malformed; the message is always the same."""


class Api:
    """The REST API of one repository over `connect`, a factory of a new http.client connection per call: no redirect
    is followed, no proxy is read from the environment and the host is the one of the factory."""

    def __init__(self, token, repo, connect):
        self._token, self._repo, self._connect = token, repo, connect

    def call(self, method, route, payload=None):
        """The decoded JSON reply of `method` on /repos/<repo><route>, or None for an empty body; ApiError on a status
        outside 2xx, on a broken, slow or oversized reply and on invalid JSON."""
        headers = {"Authorization": "Bearer " + self._token, "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ue-agent-qa-prevalidation"}
        body = None
        if payload is not None:
            body, headers["Content-Type"] = json.dumps(payload).encode(), "application/json"
        conn = self._connect()
        try:
            conn.request(method, "/repos/" + self._repo + route, body, headers)
            reply = conn.getresponse()
            if not 200 <= reply.status < 300:
                raise ApiError(f"{method} {route}: HTTP {reply.status}", reply.status)
            data = _read(reply)
            return json.loads(data) if data else None
        except (OSError, http.client.HTTPException, ValueError):
            raise ApiError(f"{method} {route}: no valid reply") from None
        finally:
            conn.close()

    def pages(self, route, cap):
        """(items, complete) of a listing read PER_PAGE at a time, up to `cap` pages; a full last page is incomplete."""
        items, glue = [], "&" if "?" in route else "?"
        for page in range(1, cap + 1):
            chunk = self.call("GET", f"{route}{glue}per_page={PER_PAGE}&page={page}")
            if not isinstance(chunk, list):
                raise ApiError(f"GET {route}: not a list")
            items.extend(chunk)
            if len(chunk) < PER_PAGE:
                return items, True
        return items, False

    def remove_label(self, number):
        """Take LABEL off pull request `number`; a label that is already absent (HTTP 404) is fine."""
        try:
            self.call("DELETE", f"/issues/{number}/labels/{LABEL}")
        except ApiError as err:
            if err.status != 404:
                raise


def connect_github():
    """The connection the comment job talks through: certificate and host checked, no proxy, and TIMEOUT seconds for
    each connect or read, not for the whole call."""
    return http.client.HTTPSConnection("api.github.com", timeout=TIMEOUT)


def _read(reply):
    """The body, read in blocks up to MAX_RESPONSE bytes; a size other than its Content-Length is an error."""
    blocks, size, length = [], 0, reply.getheader("Content-Length")
    while block := reply.read(64 * 1024):
        size += len(block)
        if size > MAX_RESPONSE:
            raise ValueError("reply above MAX_RESPONSE")
        blocks.append(block)
    if length is not None and length != str(size):
        raise ValueError("reply shorter than its Content-Length")
    return b"".join(blocks)


def open_pulls(api):
    """The open pull requests of the repository, never a partial list.
    At 1000 open pull requests or more the list is refused: the cap is 10 pages of 100."""
    pulls, complete = api.pages("/pulls?state=open", 10)
    if not complete:
        raise ApiError("GET /pulls?state=open: 1000 or more open pulls")
    return pulls


def read_inputs(env):
    """The inputs, each checked against its pattern, with ARTIFACT_DIR a direct child of RUNNER_TEMP (never the
    workspace) and CONCLUSION off the known list read as unknown; InputError otherwise."""
    inputs = {key: env.get(key, "") for key in _INPUTS}
    folder = inputs["ARTIFACT_DIR"]
    if (not all(re.fullmatch(pattern, inputs[key]) for key, pattern in _INPUTS.items())
            or not os.path.isabs(inputs["RUNNER_TEMP"])
            or os.path.dirname(folder) != inputs["RUNNER_TEMP"] or os.path.basename(folder) in ("", ".", "..")):
        raise InputError("invalid input")
    inputs["CONCLUSION"] = env.get("CONCLUSION") if env.get("CONCLUSION") in CONCLUSIONS else "unknown"
    return inputs


def matching_pulls(pulls, head_sha, head_repository, head_branch):
    """The open pull requests whose head is this commit on this repository and branch; a deleted fork never matches.
    A pull of any other shape than number, head.sha, head.ref and head.repo (null or with a full_name) is an
    ApiError."""
    if not all(_is_pull(pull) for pull in pulls):
        raise ApiError("GET /pulls?state=open: unexpected shape")
    return [pull for pull in pulls if pull["head"]["sha"] == head_sha and pull["head"]["ref"] == head_branch
            and (pull["head"]["repo"] or {}).get("full_name") == head_repository]


def _is_pull(pull):
    """Whether `pull` has an int number and a head with a text sha and ref and a repo null or with a text full_name."""
    if type(pull) is not dict or type(pull.get("number")) is not int or type(pull.get("head")) is not dict:
        return False
    head = pull["head"]
    repo = head.get("repo", ())
    return (type(head.get("sha")) is str and type(head.get("ref")) is str
            and (repo is None or type(repo) is dict and type(repo.get("full_name")) is str))


def touched(files, complete):
    """Whether a file, by its new or its old path, is one the validator trusts; an incomplete list always counts.
    An entry without a text filename, or with a previous_filename that is not text, is an ApiError, even in an
    incomplete list."""
    if not all(type(item) is dict and type(item.get("filename")) is str
               and type(item.get("previous_filename", "")) is str for item in files):
        raise ApiError("pull files: unexpected shape")
    return not complete or any(prevalidate.touches_validation(item[key]) for item in files
                               for key in ("filename", "previous_filename") if key in item)


class _Refused(Exception):
    """A departure of the artifact from its shape, named by its code."""


def read_artifact(folder, pr_number, head_sha):
    """The 17 checks of the prevalidation.json alone in `folder`, as (id, status, count) in the order of
    prevalidate.IDS. Anything else gives None after one line on stderr, "artifact: <reason>"; nothing read from the
    file is echoed."""
    try:
        checks = _artifact_checks(folder, pr_number, head_sha)
    except _Refused as err:
        print(f"artifact: {err}", file=sys.stderr)
        return None
    return [(c["id"], c["status"], c["count"]) for c in checks]


def _artifact_checks(folder, pr_number, head_sha):
    """The checks of the artifact, with links never followed; _Refused with the code of the first departure."""
    try:
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            raise _Refused("folder")
        entries = os.listdir(folder)
    except OSError:
        raise _Refused("folder") from None
    if entries != [ARTIFACT]:
        raise _Refused("entries")
    path = os.path.join(folder, ARTIFACT)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:  # until os.fdopen owns the descriptor, any way out closes it
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise _Refused("file")
            handle = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            data = handle.read(MAX_JSON + 1)
    except OSError:
        raise _Refused("file") from None
    if len(data) > MAX_JSON:
        raise _Refused("size")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _Refused("encoding") from None
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        raise _Refused("json") from None
    if type(doc) is not dict or set(doc) != _TOP:
        raise _Refused("keys")
    for key, kind, want in (("schema", str, prevalidate.SCHEMA), ("schema_version", int, prevalidate.SCHEMA_VERSION),
                            ("pr_number", int, pr_number), ("head_sha", str, head_sha)):
        if type(doc[key]) is not kind or doc[key] != want:
            raise _Refused(key)
    if type(doc["behaviour_change"]) is not bool or type(doc["touches_validation"]) is not bool:
        raise _Refused("flags")
    checks = doc["checks"]
    if type(checks) is not list or len(checks) != len(prevalidate.IDS):
        raise _Refused("checks")
    for n, item in enumerate(checks):
        if type(item) is not dict or set(item) != _ITEM or item["id"] != prevalidate.IDS[n]:
            raise _Refused("checks")
        if type(item["level"]) is not int or item["level"] != (1 if n < 8 else 2 if n < 15 else 3):
            raise _Refused("level")
        if item["status"] not in STATUSES:
            raise _Refused("status")
        if type(item["count"]) is not int or not 0 <= item["count"] <= 10 ** 9:
            raise _Refused("count")
    return checks


def comment_body(head_sha, checks, listed, conclusion, hit):
    """The text of the one comment: MARKER, then the result of the checks or why there is none."""
    head = head_sha[:12]
    if checks is not None:
        passed = sum(status == "ok" for _, status, _ in checks)
        lines = [MARKER, f"Prevalidation of {head}: {passed} of {len(prevalidate.IDS)} checks ok.", "",
                 "| check | status | count |", "|---|---|---|"]
        lines += [f"| {check} | {status} | {count} |" for check, status, count in checks]
    elif listed:
        lines = [MARKER, f"The prevalidation result of {head} could not be read."]
    else:
        lines = [MARKER, f"Prevalidation of {head} did not run (ci: {conclusion})."]
    if hit:
        lines += ["", TOUCHED]
    return "\n".join(lines)


def artifact_listed(api, run_id):
    """Whether ci run `run_id` lists an artifact named ARTIFACT_NAME, expired or not; ApiError on any other shape."""
    reply = api.call("GET", f"/actions/runs/{run_id}/artifacts?name={ARTIFACT_NAME}")
    if type(reply) is not dict or type(reply.get("total_count")) is not int or reply["total_count"] < 0:
        raise ApiError("artifact list: unexpected shape")
    return reply["total_count"] > 0


def find_comment(comments):
    """The id of the first comment of BOT whose first line is MARKER, or None; ApiError if an entry has no int id."""
    if not all(type(c) is dict and type(c.get("id")) is int for c in comments):
        raise ApiError("issue comments: unexpected shape")
    for c in comments:
        user, body = c.get("user"), c.get("body")
        if type(user) is dict and user.get("login") == BOT and type(body) is str and body.splitlines()[:1] == [MARKER]:
            return c["id"]
    return None


def run(api, inputs):
    """Keep the comment and the label of the pull request whose head the ci run tested; the exit status."""
    head_sha = inputs["HEAD_SHA"]
    pulls = matching_pulls(open_pulls(api), head_sha, inputs["HEAD_REPOSITORY"], inputs["HEAD_BRANCH"])
    if not pulls:
        sys.stderr.write(f"prevalidate_comment: no open pull request has head {head_sha[:12]}; nothing to do\n")
        return 0
    if len(pulls) > 1:
        sys.stderr.write(f"prevalidate_comment: more than one open pull request has head {head_sha[:12]}\n")
        return 2
    number = pulls[0]["number"]
    checks = read_artifact(inputs["ARTIFACT_DIR"], number, head_sha)
    listed = checks is None and artifact_listed(api, inputs["RUN_ID"])
    files, complete = api.pages(f"/pulls/{number}/files", 30)
    pull = api.call("GET", f"/pulls/{number}")  # the head again: a push since the lookup must not mix two commits
    if not matching_pulls([pull], head_sha, inputs["HEAD_REPOSITORY"], inputs["HEAD_BRANCH"]):
        sys.stderr.write(f"prevalidate_comment: the head of pull request #{number} moved during the run; "
                         "the run of the new head decides\n")
        return 0
    hit = touched(files, complete)
    body = comment_body(head_sha, checks, listed, inputs["CONCLUSION"], hit)
    wanted = checks is None or hit or any(status != "ok" for _, status, _ in checks)
    if wanted:
        api.call("POST", f"/issues/{number}/labels", {"labels": [LABEL]})
    comments, complete = api.pages(f"/issues/{number}/comments", 50)
    if not complete:
        raise ApiError(f"GET /issues/{number}/comments: 5000 or more comments")
    found = find_comment(comments)
    if found is None:
        api.call("POST", f"/issues/{number}/comments", {"body": body})
    else:
        api.call("PATCH", f"/issues/comments/{found}", {"body": body})
    if not wanted:
        api.remove_label(number)
    return 2 if listed else 0


def main(env=os.environ, connect=connect_github):
    try:
        inputs = read_inputs(env)
    except InputError as err:
        sys.stderr.write(f"prevalidate_comment: {err}\n")
        return 2
    try:
        return run(Api(inputs["GITHUB_TOKEN"], inputs["GITHUB_REPOSITORY"], connect), inputs)
    except ApiError as err:
        sys.stderr.write(f"prevalidate_comment: {err}\n")
        return 2
    except (KeyError, TypeError, AttributeError):  # a reply of an unexpected shape: its text never reaches the output
        sys.stderr.write("prevalidate_comment: unexpected API reply\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
