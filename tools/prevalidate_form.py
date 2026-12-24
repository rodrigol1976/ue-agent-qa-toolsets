"""Form checks of a pull request: the first eight checks of the prevalidator, judged from text.

Each check takes the pull request body, the CI result or the text a git call printed (None when the call failed or
printed more than MAX_OUTPUT bytes) and returns (status, count). Nothing here runs git, reads a file or looks at the
environment, so every rule can be tested without a repository. The argument lists of the git calls are data: the
caller puts the commit range in "{range}", BASE...HEAD in the numstat and the three diffs and BASE..HEAD in the log.
"""
import re

PY = "Demo/Plugins/UEAgentQAToolsets/Content/Python/"
TITLES = ("What and why", "Linked issue", "Evidence", "Tests", "AI disclosure", "Risks and limits")
MAX_BODY = 64 * 1024  # bytes of the pull request body
MAX_LINES = 400  # added plus removed lines outside the excluded paths
MAX_OUTPUT = 4 * 1024 * 1024  # bytes of one git output read for the form checks

_PATCH = ["diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "{range}", "--"]
NUMSTAT_ARGV = ["diff", "--numstat", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", "{range}", "--", ".",
                ":(exclude)tests/fixtures", ":(exclude)Demo/Content/UEAgentQADemo",
                ":(exclude)Demo/UEAgentQA/baselines", ":(exclude)evidence"]
DIFF_PYTHON_ARGV = _PATCH + ["*.py"]
DIFF_TESTS_ARGV = _PATCH + ["tests/*.py", PY + "ue_agent_qa/tests/*.py"]
DIFF_VISUAL_ARGV = _PATCH + [PY + "ue_agent_qa/core/visual.py"]
LOG_ARGV = ["log", "-z", "--no-color",
            "--format=%H%x1f%ae%x1f%(trailers:key=Signed-off-by,valueonly,unfold,separator=%x1e)", "{range}", "--"]

_IDS = ("template_sections", "linked_issue", "signed_off", "diff_size", "ci_result", "skip_markers", "assert_balance",
        "visual_defaults")
_TITLE_LINES = {"## " + title for title in TITLES}
_ISSUE = re.compile(r"#[0-9]+")
_CLOSING = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#[0-9]+", re.I)
_EMAIL = re.compile(r"<([^<>]*)>")
_NUMSTAT = re.compile(r"(-|[0-9]+)\t(-|[0-9]+)\t")
# the markers are written as escaped patterns, so that this file does not carry them and is not flagged by its own check
_SKIP = re.compile(r"pytest\.mark\.skip|pytest\.skip\(|unittest\.skip|skipTest\(|xfai[l]")
_ASSERT = re.compile(r"^\s*(?:assert\b|self\.assert[A-Za-z]*\()")
_VISUAL = re.compile(r"max_changed_ratio|pixel_tolerance", re.I)
_RANK = ("ok", "suspect", "unknown", "missing", "mismatch")


def git_text(rc, out):
    """The git output as text, or None when git failed or wrote more than MAX_OUTPUT bytes."""
    if rc != 0 or len(out) > MAX_OUTPUT:
        return None
    return out.decode("utf-8", "surrogateescape")


def template_sections(body):
    """Each template title must be a line of its own, "## <title>", with text under it besides comments and blanks.
    Comments go out first, each one leaving a line break: text on either side never joins into a title, and a title
    inside one does not count."""
    if _above_ceiling(body):
        return "unknown", 1
    sections = _sections(_uncomment(body))
    empty = sum(1 for title in TITLES if not sections.get(title, "").strip())
    return ("missing", empty) if empty else ("ok", 0)


def linked_issue(body, behaviour_change):
    """A behaviour change needs an issue number in the linked issue section, or a closing word and a number anywhere,
    outside comments. A section title inside a comment does not count, as in template_sections."""
    if not behaviour_change:
        return "ok", 0
    if _above_ceiling(body):
        return "unknown", 1
    if _ISSUE.search(_sections(_uncomment(body)).get("Linked issue", "")) or _CLOSING.search(_uncomment(body)):
        return "ok", 0
    return "missing", 1


def signed_off(log):
    """Every commit of the log needs a Signed-off-by trailer whose last <email> is its author email, in any case."""
    if log is None:
        return "unknown", 1
    return _worst(_signature(record) for record in log.split("\0") if record.strip())


def diff_size(numstat):
    """Added plus removed lines, at most MAX_LINES; a binary file counts 0. The count is always the total."""
    if numstat is None:
        return "unknown", 0
    total = 0
    for record in numstat.split("\0"):
        if not record.strip():
            continue
        match = _NUMSTAT.match(record)
        if not match:
            return "unknown", 0
        total += sum(int(number) for number in match.groups() if number != "-")
    return ("ok" if total <= MAX_LINES else "mismatch"), total


def ci_result(value):
    """Only a successful run passes and only a failed one is a mismatch; any other value cannot be judged."""
    return {"success": ("ok", 0), "failure": ("mismatch", 1)}.get(value, ("unknown", 1))


def changed_lines(diff):
    """(added, removed): the text of the + and - lines in the hunks of a -U0 diff, without the file headers."""
    added, removed, in_hunk = [], [], False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line[:1] in ("+", "-"):
            (added if line[0] == "+" else removed).append(line[1:])
    return added, removed


def skip_markers(diff):
    """More added than removed lines with a skip marker, in exact case, is suspect; the count is the surplus."""
    if diff is None:
        return "unknown", 1
    added, removed = changed_lines(diff)
    return _surplus(_SKIP, added, removed)


def assert_balance(diff):
    """More removed than added assertion lines is suspect; the count is the surplus."""
    if diff is None:
        return "unknown", 1
    added, removed = changed_lines(diff)
    return _surplus(_ASSERT, removed, added)


def visual_defaults(diff):
    """Any changed line that names a default threshold of the visual comparison, in any case, is suspect."""
    if diff is None:
        return "unknown", 1
    added, removed = changed_lines(diff)
    hits = sum(1 for line in added + removed if _VISUAL.search(line))
    return ("suspect", hits) if hits else ("ok", 0)


def form_checks(outputs, body, ci, behaviour_change, report=None):
    """The eight (status, count) pairs in check order; a check that raises is unknown, with count 0 for diff_size.

    `outputs` maps "numstat", "diff_python", "diff_tests", "diff_visual" and "log" to the text printed by the git call
    of the matching list (NUMSTAT_ARGV for "numstat"), or to None when that call failed or printed more than MAX_OUTPUT
    bytes. `report(check, err)`, when given, is told the id of a check that raised and the exception; without it
    nothing is printed."""
    calls = (lambda: template_sections(body), lambda: linked_issue(body, behaviour_change),
             lambda: signed_off(outputs["log"]), lambda: diff_size(outputs["numstat"]), lambda: ci_result(ci),
             lambda: skip_markers(outputs["diff_python"]), lambda: assert_balance(outputs["diff_tests"]),
             lambda: visual_defaults(outputs["diff_visual"]))
    found = []
    for check, call in zip(_IDS, calls):
        try:
            found.append(call())
        except Exception as err:  # fail closed: a check that cannot be judged is unknown, never ok
            if report:
                report(check, err)
            found.append(("unknown", 0 if check == "diff_size" else 1))
    return found


def _above_ceiling(body):
    return len(body.encode("utf-8", "replace")) > MAX_BODY


def _sections(body):
    """{title: text under it, up to the next title line}; CRLF counts as LF and a repeated title joins its texts."""
    lines = body.replace("\r\n", "\n").split("\n")
    heads = [n for n, line in enumerate(lines) if line in _TITLE_LINES]
    found = {}
    for start, end in zip(heads, heads[1:] + [len(lines)]):
        title = lines[start][3:]
        found[title] = found.get(title, "") + "\n" + "\n".join(lines[start + 1:end])
    return found


def _uncomment(text):
    """`text` with each <!-- --> comment turned into a line break and a space, so the text around it never joins into a
    title; an opening with no closing after it counts as text up to the end."""
    kept, pos = [], 0
    while True:
        start = text.find("<!--", pos)
        end = text.find("-->", start + 4) if start >= 0 else -1
        if end < 0:
            return "".join(kept) + text[pos:]
        kept.append(text[pos:start] + "\n ")
        pos = end + 3


def _signature(record):
    """ok, missing (no trailer), mismatch (only other emails) or unknown (unreadable) for one commit of the log."""
    fields = record.split("\x1f")
    if len(fields) != 3:
        return "unknown"
    trailers = [trailer for trailer in fields[2].split("\x1e") if trailer.strip()]
    emails = {found[-1].casefold() for found in map(_EMAIL.findall, trailers) if found}
    return "ok" if fields[1].casefold() in emails else "mismatch" if trailers else "missing"


def _surplus(pattern, more, fewer):
    """suspect with the number of lines of `more` that match beyond those of `fewer`; ok when there are none beyond."""
    surplus = sum(1 for line in more if pattern.search(line)) - sum(1 for line in fewer if pattern.search(line))
    return ("suspect", surplus) if surplus > 0 else ("ok", 0)


def _worst(found):
    bad = [status for status in found if status != "ok"]
    return (max(bad, key=_RANK.index), len(bad)) if bad else ("ok", 0)
