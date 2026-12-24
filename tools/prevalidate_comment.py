"""GitHub side of the prevalidation comment: API client, inputs, pull request lookup and validation list.

Invalid input writes a fixed message to stderr and exits with 2 before any network call; the token, the input values and
reply bodies never reach the output. Posting the comment is not wired yet.
"""
import http.client
import json
import os
import re
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)  # python -I leaves the folder of the script out of sys.path
if _HERE not in sys.path:
    sys.path.append(_HERE)

import prevalidate  # noqa: E402  the path rule of the validator

MAX_RESPONSE = 16 * 1024 * 1024  # bytes of one reply body
PER_PAGE = 100
LABEL = "prevalidation-not-ok"
CI_WORKFLOW = ".github/workflows/ci.yml"
CONCLUSIONS = ("success", "failure", "cancelled", "skipped", "timed_out", "action_required", "neutral", "stale",
               "startup_failure")
_REPO = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"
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
    """The open pull requests of the repository; ten full pages is an error, never a partial list."""
    pulls, complete = api.pages("/pulls?state=open", 10)
    if not complete:
        raise ApiError("GET /pulls?state=open: more than 10 pages")
    return pulls


def read_inputs(env):
    """The inputs, each checked against its pattern, with ARTIFACT_DIR a direct child of RUNNER_TEMP (never the
    workspace) and CONCLUSION off the known list read as unknown; InputError otherwise."""
    inputs = {key: env.get(key, "") for key in _INPUTS}
    folder = inputs["ARTIFACT_DIR"]
    if (not all(re.fullmatch(pattern, inputs[key]) for key, pattern in _INPUTS.items())
            or os.path.dirname(folder) != inputs["RUNNER_TEMP"] or os.path.basename(folder) in ("", ".", "..")):
        raise InputError("invalid input")
    inputs["CONCLUSION"] = env.get("CONCLUSION") if env.get("CONCLUSION") in CONCLUSIONS else "unknown"
    return inputs


def matching_pulls(pulls, head_sha, head_repository, head_branch):
    """The open pull requests whose head is this commit on this repository and branch; a deleted fork never matches."""
    return [pull for pull in pulls if pull["head"]["sha"] == head_sha and pull["head"]["ref"] == head_branch
            and (pull["head"]["repo"] or {}).get("full_name") == head_repository]


def touched(files, complete):
    """Whether a file, by its new or its old path, is one the validator trusts; an incomplete list always counts."""
    return not complete or any(prevalidate.touches_validation(item[key]) for item in files
                               for key in ("filename", "previous_filename") if key in item)


def main():
    try:
        read_inputs(os.environ)
    except InputError as err:
        sys.stderr.write(f"prevalidate_comment: {err}\n")
        return 2
    sys.stderr.write("prevalidate_comment: the comment is not posted yet\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
