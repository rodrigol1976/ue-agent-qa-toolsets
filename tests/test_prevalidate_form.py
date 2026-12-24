"""Unit tests for tools/prevalidate_form.py: the pure judgement of the first eight checks of the pull request validator.

Every function takes literal text and returns (status, count); nothing here runs git or reads a file. The module is
imported inside form(), so a missing module fails each test with a clear message and not as one collection error."""

import contextlib
import importlib
import io
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = "Demo/Plugins/UEAgentQAToolsets/Content/Python/"
TITLES = ["What and why", "Linked issue", "Evidence", "Tests", "AI disclosure", "Risks and limits"]
SKIP = "sk" + "ip"  # the markers are assembled, so that this file is not flagged by the check it tests
MARKERS = ["pytest.mark." + SKIP, "pytest." + SKIP + "(", "unittest." + SKIP, SKIP + "Test(", "xf" + "ail"]
LIMIT = 64 * 1024
CEILING = 4 * 1024 * 1024  # the most that one git call may print before its answer is not trusted


def form():
    """The module under test, or a failure that says what is missing."""
    if str(ROOT / "tools") not in sys.path:
        sys.path.insert(0, str(ROOT / "tools"))
    try:
        return importlib.import_module("prevalidate_form")
    except ModuleNotFoundError as err:
        if err.name != "prevalidate_form":
            raise
        raise AssertionError("tools/prevalidate_form.py does not exist yet") from None


def make_body(sections=None, eol="\n"):
    """A body with the six sections; `sections` maps a title to its text, or to None to leave the section out."""
    sections = sections or {}
    parts = [f"## {t}\n{sections.get(t, 'Some text.')}\n" for t in TITLES if sections.get(t, "") is not None]
    return eol.join("\n".join(parts).split("\n"))


def patch(path, *lines):
    """A -U0 diff of one file whose single hunk has `lines`, each with its leading + or -."""
    head = f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n"
    return head + "".join(line + "\n" for line in lines)


def commit(email, *trailers, sha="a" * 40):
    return f"{sha}\x1f{email}\x1f" + "\x1e".join(trailers) + "\0"


class Table(unittest.TestCase):
    def run_table(self, function, cases):
        """Each case is (name, arguments, (status, count)); one failing case does not hide the others."""
        for name, args, want in cases:
            with self.subTest(name):
                self.assertEqual(tuple(function(*args)), want)


class TemplateSectionsTests(Table):
    def test_a_section_counts_only_when_it_has_text_besides_comments(self):
        mod, risks = form(), "Risks and limits"
        padded = lambda n: make_body({risks: "x" * n})
        exact = LIMIT - len(padded(1)) + 1
        t = TITLES[0]
        retitle = lambda line: make_body().replace("## " + t, line, 1)  # only the title line of the first section changes
        self.run_table(mod.template_sections, [
            ("all six with text", (make_body(),), ("ok", 0)),
            ("crlf line ends", (make_body(eol="\r\n"),), ("ok", 0)),
            ("comment then text", (make_body({"Tests": "<!-- c -->\nran it"}),), ("ok", 0)),
            ("only a comment", (make_body({"Tests": "<!-- c -->"}),), ("missing", 1)),
            ("a comment over two lines", (make_body({"Tests": "<!--\nc\n-->"}),), ("missing", 1)),
            ("only blanks", (make_body({"Evidence": " \n\t\n"}),), ("missing", 1)),
            ("a section left out", (make_body({"AI disclosure": None}),), ("missing", 1)),
            ("a comment that is never closed counts as text", (make_body({"Tests": "<!-- never closed"}),), ("ok", 0)),
            ("a heading inside a comment is not a section", (make_body(
                {"Tests": None, "Risks and limits": "<!--\n## Tests\nran it\n-->\ntext"}),), ("missing", 1)),
            ("two sections left out", (make_body({"Tests": None, "Evidence": None}),), ("missing", 2)),
            ("a title with an extra space", (make_body().replace("## Tests", "##  Tests"),), ("missing", 1)),
            ("a comment before the title", (retitle("<!-- -->## " + t),), ("missing", 1)),
            ("a comment inside the title", (retitle("## " + t[:2] + "<!-- -->" + t[2:]),), ("missing", 1)),
            ("a comment between the hashes", (retitle("#<!-- --># " + t),), ("missing", 1)),
            ("a comment after the title", (retitle("## " + t + "<!-- note -->"),), ("ok", 0)),
            ("an empty body", ("",), ("missing", 6)),
            ("exactly 64 KiB", (padded(exact),), ("ok", 0)),
            ("one byte above 64 KiB", (padded(exact + 1),), ("unknown", 1))])


class LinkedIssueTests(Table):
    def test_a_behaviour_change_needs_an_issue_number_or_a_closing_word(self):
        mod, linked = form(), lambda text, eol="\n": make_body({"Linked issue": text}, eol)
        elsewhere = lambda text: make_body({"What and why": text})
        cases = [("no behaviour change", (make_body(), False), ("ok", 0)),
                 ("a number in the section", (linked("Closes #12"), True), ("ok", 0)),
                 ("a bare number in the section", (linked("see #7"), True), ("ok", 0)),
                 ("crlf line ends", (linked("Closes #12", "\r\n"), True), ("ok", 0)),
                 ("text without a number", (linked("no number here"), True), ("missing", 1)),
                 ("a hash without digits", (linked("#abc"), True), ("missing", 1)),
                 ("a number outside the section", (elsewhere("See #12"), True), ("missing", 1)),
                 ("a number inside a comment does not count", (linked("<!-- #12 -->"), True), ("missing", 1)),
                 ("a closing word inside a comment does not count", (elsewhere("<!-- Closes #5 -->"), True), ("missing", 1)),
                 ("a comment that spans a heading hides the number", (linked("<!-- #12\n## Evidence\n-->"), True), ("missing", 1)),
                 ("a number after a closed comment counts", (linked("<!-- c --> #12"), True), ("ok", 0)),
                 ("a comment that is never closed counts as text", (linked("<!-- #12"), True), ("ok", 0)),
                 ("a closing word glued to the hash", (elsewhere("Closes#5"), True), ("missing", 1)),
                 ("a word that ends in a keyword", (elsewhere("prefix #5, disclosed #6"), True), ("missing", 1)),
                 ("above 64 KiB with a behaviour change", (make_body({"Risks and limits": "x" * LIMIT}), True), ("unknown", 1)),
                 ("above 64 KiB without one", (make_body({"Risks and limits": "x" * LIMIT}), False), ("ok", 0))]
        cases += [(f"closing word {w}", (elsewhere(f"{w} #5"), True), ("ok", 0)) for w in
                  ("Closes", "closed", "close", "FIXES", "fixed", "fix", "Resolved", "resolves", "RESOLVE")]
        self.run_table(mod.linked_issue, cases)


class GitTextTests(unittest.TestCase):
    def test_git_text_keeps_output_up_to_the_ceiling(self):
        mod = form()
        self.assertEqual(mod.git_text(0, b"a" * CEILING), "a" * CEILING)
        self.assertIsNone(mod.git_text(0, b"a" * (CEILING + 1)))
        self.assertIsNone(mod.git_text(128, b"x"))
        self.assertEqual(mod.git_text(0, b"\xff"), "\udcff")  # bytes that are not UTF-8 survive as surrogates


class SignedOffTests(Table):
    def test_every_commit_needs_a_trailer_with_its_own_author_email(self):
        mod, me, other = form(), "me@example.invalid", "Other <other@example.invalid>"
        self.run_table(mod.signed_off, [
            ("a matching trailer", (commit(me, "Me <me@example.invalid>"),), ("ok", 0)),
            ("the email in another case", (commit(me, "Me <ME@Example.INVALID>"),), ("ok", 0)),
            ("the last angle brackets win", (commit(me, "Me <x> Name <me@example.invalid>"),), ("ok", 0)),
            ("a second trailer matches", (commit(me, other, "Me <me@example.invalid>"),), ("ok", 0)),
            ("no trailer", (commit(me),), ("missing", 1)),
            ("only another email", (commit(me, other),), ("mismatch", 1)),
            ("a trailer without angle brackets", (commit(me, "Me me@example.invalid"),), ("mismatch", 1)),
            ("a record without its three fields", ("a" * 40 + "\x1f" + me + "\0",), ("unknown", 1)),
            ("two without a trailer", (commit(me, sha="1" * 40) + commit(me, sha="2" * 40),), ("missing", 2)),
            ("one of each", (commit(me, "Me <me@example.invalid>", sha="1" * 40) + commit(me, sha="2" * 40) + commit(me, other, sha="3" * 40),), ("mismatch", 2)),
            ("git failed", (None,), ("unknown", 1))])


class DiffSizeTests(Table):
    def test_the_limit_is_400_changed_lines_and_the_count_is_always_the_total(self):
        mod, line = form(), lambda added, removed, path="a.md": f"{added}\t{removed}\t{path}\0"
        self.run_table(mod.diff_size, [
            ("nothing changed", ("",), ("ok", 0)),
            ("additions plus removals", (line(1, 2),), ("ok", 3)),
            ("exactly 400", (line(399, 1),), ("ok", 400)),
            ("401 in one file", (line(400, 1),), ("mismatch", 401)),
            ("401 over two files", (line(200, 0) + line(200, 1, "b.md"),), ("mismatch", 401)),
            ("a malformed record", (line(1, 1) + "not a numstat record\0",), ("unknown", 0)),
            ("a binary file counts 0", (line("-", "-", "a.png") + line(400, 0),), ("ok", 400)),
            ("git failed", (None,), ("unknown", 0))])


class CiResultTests(Table):
    def test_only_success_passes_and_only_failure_is_a_mismatch(self):
        self.run_table(form().ci_result, [(v or "empty", (v,), want) for v, want in [
            ("success", ("ok", 0)), ("failure", ("mismatch", 1)), ("", ("unknown", 1)), ("cancelled", ("unknown", 1)),
            ("skipped", ("unknown", 1)), ("neutral", ("unknown", 1))]])


class DiffLineTests(Table):
    def test_changed_lines_are_the_hunk_bodies_without_the_file_headers(self):
        mod = form()
        both = patch("a.py", "-old", "+new", "+more") + patch("b.py", "-gone") + "@@ -9 +9 @@\n+again\n"
        marked = patch("a.py", "+++counter", "---comment", "\\ No newline at end of file", "+x")
        for name, text, want in [("two files and two hunks", both, (["new", "more", "again"], ["old", "gone"])),
                                 ("lines that look like headers", marked, (["++counter", "x"], ["--comment"])),
                                 ("nothing", "", ([], []))]:
            with self.subTest(name):
                added, removed = mod.changed_lines(text)
                self.assertEqual((list(added), list(removed)), want)


class HeuristicTests(Table):
    def test_a_skip_marker_is_suspect_only_when_more_are_added_than_removed(self):
        mod, line = form(), lambda sign, marker: f"{sign}    x = {marker}"
        cases = [(f"marker {m}", (patch("t.py", line("+", m)),), ("suspect", 1)) for m in MARKERS]
        cases += [("moved", (patch("t.py", line("-", MARKERS[0]), line("+", MARKERS[0])),), ("ok", 0)),
                  ("removed", (patch("t.py", line("-", MARKERS[1])),), ("ok", 0)),
                  ("three added, one removed", (patch("t.py", *[line("+", MARKERS[2])] * 3, line("-", MARKERS[2])),), ("suspect", 2)),
                  ("another case", (patch("t.py", line("+", MARKERS[0].upper())),), ("ok", 0)),
                  ("a marker in the file name only", (patch("xf" + "ail_notes.py", "+x = 1"),), ("ok", 0)),
                  ("a line that starts with ++", (patch("t.py", "+++" + MARKERS[4]),), ("suspect", 1)),
                  ("no diff", ("",), ("ok", 0)), ("git failed", (None,), ("unknown", 1))]
        self.run_table(mod.skip_markers, cases)

    def test_fewer_asserts_than_before_is_suspect(self):
        mod, fn = form(), lambda sign, text: f"{sign}{text}"
        cases = [(f"removed {t!r}", (patch("t.py", fn("-", t)),), want) for t, want in [
            ("    assert x == 1", ("suspect", 1)), ("\t\tself.assertEqual(a, b)", ("suspect", 1)),
            ("    self.assertRaises(E)", ("suspect", 1)), ("    # assert x", ("ok", 0)), ("    assertion = 1", ("ok", 0)),
            ("    y = self.assertEqual(a)", ("ok", 0))]]
        cases += [("two removed, one added", (patch("t.py", "-    assert a", "-    assert b", "+    assert c"),), ("suspect", 1)),
                  ("one swapped for another", (patch("t.py", "-    assert a", "+    self.assertTrue(a)"),), ("ok", 0)),
                  ("only added", (patch("t.py", "+    assert a", "+    assert b"),), ("ok", 0)),
                  ("git failed", (None,), ("unknown", 1))]
        self.run_table(mod.assert_balance, cases)

    def test_any_change_to_a_visual_default_is_suspect(self):
        mod = form()
        self.run_table(mod.visual_defaults, [
            ("a constant changed", (patch("v.py", "-DEFAULT_MAX_CHANGED_RATIO = 0.5", "+DEFAULT_MAX_CHANGED_RATIO = 0.25"),), ("suspect", 2)),
            ("the tolerance changed", (patch("v.py", "-DEFAULT_PIXEL_TOLERANCE = 8", "+DEFAULT_PIXEL_TOLERANCE = 9"),), ("suspect", 2)),
            ("a keyword in another case", (patch("v.py", "+    Max_Changed_Ratio=1,"),), ("suspect", 1)),
            ("an unrelated change", (patch("v.py", "+    return 1"),), ("ok", 0)),
            ("git failed", (None,), ("unknown", 1))])


class ArgumentsTests(unittest.TestCase):
    def test_the_git_calls_are_fixed_word_by_word(self):
        mod, safe = form(), ["--no-renames", "--no-ext-diff"]
        patch_head = ["diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "{range}", "--"]
        for name, want in [
                ("NUMSTAT_ARGV", ["diff", "--numstat", "-z", *safe, "--no-textconv", "{range}", "--", ".", ":(exclude)tests/fixtures",
                                  ":(exclude)Demo/Content/UEAgentQADemo", ":(exclude)Demo/UEAgentQA/baselines", ":(exclude)evidence"]),
                ("DIFF_PYTHON_ARGV", patch_head + ["*.py"]),
                ("DIFF_TESTS_ARGV", patch_head + ["tests/*.py", PY + "ue_agent_qa/tests/*.py"]),
                ("DIFF_VISUAL_ARGV", patch_head + [PY + "ue_agent_qa/core/visual.py"]),
                ("LOG_ARGV", ["log", "-z", "--no-color", "--format=%H%x1f%ae%x1f%(trailers:key=Signed-off-by,valueonly,unfold,separator=%x1e)",
                              "{range}", "--"])]:
            with self.subTest(name):
                self.assertEqual(getattr(mod, name), want)


class FormChecksTests(unittest.TestCase):
    OUTPUTS = {"numstat": "1\t1\ta.py\0", "diff_python": "", "diff_tests": "", "diff_visual": "",
               "log": commit("me@example.invalid", "Me <me@example.invalid>")}

    def test_the_eight_pairs_come_in_check_order(self):
        mod = form()
        got = mod.form_checks(self.OUTPUTS, make_body({"Linked issue": "Closes #1"}), "success", True)
        self.assertEqual([tuple(p) for p in got], [("ok", 0)] * 3 + [("ok", 2)] + [("ok", 0)] * 4)

    def test_a_git_call_that_failed_turns_into_unknown_and_the_rest_is_still_judged(self):
        mod = form()
        got = mod.form_checks(dict.fromkeys(self.OUTPUTS), "", "", True)
        self.assertEqual([tuple(p) for p in got], [("missing", 6), ("missing", 1), ("unknown", 1), ("unknown", 0),
                                                   ("unknown", 1), ("unknown", 1), ("unknown", 1), ("unknown", 1)])

    def test_a_missing_output_only_blinds_its_own_check(self):
        mod, seen = form(), []
        outputs = {name: text for name, text in self.OUTPUTS.items() if name != "numstat"}
        got = mod.form_checks(outputs, make_body({"Linked issue": "Closes #1"}), "success", True,
                              report=lambda check, err: seen.append((check, type(err).__name__)))
        self.assertEqual([tuple(p) for p in got], [("ok", 0)] * 3 + [("unknown", 0)] + [("ok", 0)] * 4)
        self.assertEqual(seen, [("diff_size", "KeyError")])

    BODY = make_body({"Linked issue": "Closes #1"})
    CHECKS = ("template_sections", "linked_issue", "signed_off", "diff_size", "ci_result", "skip_markers",
              "assert_balance", "visual_defaults")

    def test_a_check_that_raises_is_unknown_and_is_named_to_the_injected_report_only(self):
        mod = form()
        for position, name in enumerate(self.CHECKS):
            with self.subTest(name):
                seen = []
                with mock.patch.object(mod, name, side_effect=ValueError("text of the body")):
                    got = mod.form_checks(self.OUTPUTS, self.BODY, "success", True, report=lambda check, err: seen.append((check, type(err).__name__)))
                want = [("ok", 0)] * 3 + [("ok", 2)] + [("ok", 0)] * 4
                want[position] = ("unknown", 0 if name == "diff_size" else 1)
                self.assertEqual([tuple(p) for p in got], want)
                self.assertEqual(seen, [(name, "ValueError")])

    def test_without_a_report_a_check_that_raises_is_still_unknown_and_nothing_is_printed(self):
        mod, out, err = form(), io.StringIO(), io.StringIO()
        with mock.patch.object(mod, "skip_markers", side_effect=ValueError("text of the body")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = mod.form_checks(self.OUTPUTS, self.BODY, "success", True)
        self.assertEqual([tuple(p) for p in got], [("ok", 0)] * 3 + [("ok", 2), ("ok", 0), ("unknown", 1), ("ok", 0), ("ok", 0)])
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))


if __name__ == "__main__":
    unittest.main()
