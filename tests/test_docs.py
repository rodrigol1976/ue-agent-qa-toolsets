"""Contract checks for the public documents: each test reads one document, checks every anchor of one
group and fails once, listing what is missing. A section runs from its "## Title" line to the next "## ".
An anchor with an uppercase letter (a name or a path) matches exactly; any other ignores case and wrapping."""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENTRY = "Demo/Plugins/UEAgentQAToolsets"
PLUGINS = ["ModelContextProtocol", "ToolsetRegistry", "EditorToolset", "AutomationTestToolset", "PythonScriptPlugin",
           "UEAgentQAToolsets"]  # all six named in one list item, not scattered over the section
# The author reviewed and understands the code; the tests pass, with editor proof; the AI use is declared.
AI_CONDITIONS = [("review", "understand"), ("test", "pass", "editor"), ("declar",)]
# One list item each: file path (no inline image); same machine and viewport size only; Saved/UEAgentQA/ written
# even by read-only tools; Epic plugin experimental in 5.8; pre-validation does not run the editor; active viewport.
LIMITATIONS = [("file path",), ("machine", "viewport size"), ("Saved/UEAgentQA/", "read"),
               ("experimental", "5.8"), ("does not run",), ("active viewport",)]
RULES = ["issue", "template", "400", "fail", "threshold", "editor", "determinis", "git status",
         "caller", "5.8", "Apache-2.0", "14 days", "Signed-off-by", "changelog", "green"]


def has(text, anchor):
    return anchor in (text.casefold() if anchor == anchor.casefold() else text)


def sections(text):
    """Map each lowercased "## " title (outside code fences) to its body."""
    found, title, fenced = {}, None, False
    for line in text.splitlines():
        fenced ^= line.lstrip().startswith("```")
        if not fenced and line.startswith("## "):
            title = line[3:].strip().casefold()
            found[title] = []
        elif title is not None:
            found[title].append(line)
    return {title: "\n".join(body) for title, body in found.items()}


def items(body, top_level=False):
    """List the (marker, text) items of a Markdown list, wrapped lines joined."""
    found, previous_blank = [], True
    for line in body.splitlines():
        match = re.match(r"(\s*)([-*+]|\d+\.)\s+(.*)", line)
        if match and not (top_level and match[1]):
            found.append((match[2], match[3]))
        elif found and line.strip() and (line[0].isspace() or not previous_blank):
            found[-1] = (found[-1][0], f"{found[-1][1]} {line.strip()}")
        previous_blank = not line.strip()
    return found


class DocTest(unittest.TestCase):
    FILE = None
    longMessage = False  # a failure shows only our message, not the whole document

    def text(self):
        path = ROOT / self.FILE
        if not path.is_file():
            self.fail(f"{self.FILE} is missing: create it at {path}")
        return path.read_text(encoding="utf-8")

    def section(self, title):
        found = sections(self.text())
        if title.casefold() not in found:
            self.fail(f"{self.FILE} has no '## {title}' section (sections found: {', '.join(found) or 'none'})")
        return found[title.casefold()]

    def check(self, title=None, anchors=(), mask=None, banned=(), groups=(), at_least=0, extra=()):
        """Fail once, listing every problem of a section (the whole text when title is None); extra ones as given."""
        text = self.text() if title is None else self.section(title)
        body, where = " ".join(text.split()), "the text" if title is None else f"'## {title}'"
        masked, listed = (body.replace(mask, "") if mask else body), [item for _, item in items(text)]
        problems = list(extra) + [f"{where} lacks {a!r}" for a in anchors if not has(body if a == mask else masked, a)]
        problems += [f"{where} must not mention {a!r}" for a in banned if has(body, a)]
        problems += [f"{where} lists {len(listed)} items, expected at least {at_least}"] * (len(listed) < at_least)
        problems += [f"{where} has no list item with {', '.join(map(repr, g))}"
                     for g in groups if not any(all(has(item, a) for a in g) for item in listed)]
        if problems:
            self.fail(f"{self.FILE} does not meet the contract:\n  - " + "\n  - ".join(problems))


class ReadmeTest(DocTest):
    FILE = "README.md"

    def test_readme_drops_the_stale_claims_and_says_windows_is_not_tested(self):
        text = self.text()
        parts = text.splitlines() + re.split(r"\n\s*\n|(?<=[.!?])\s+", text)
        found = any("Windows" in part and "not tested" in " ".join(part.split()).casefold() for part in parts)
        self.check(banned=["pre-alpha", "tested on macos as well as windows"],
                   extra=[] if found else ["no line or sentence holds both 'Windows' and 'not tested'"])

    def test_readme_v0_1_scope_names_the_toolset_and_leaves_v0_2_work_out(self):
        self.check("v0.1 scope", ["VisualRegressionTools", "pre-validation"], banned=["test report", "audit"])

    def test_readme_v0_2_scope_names_the_test_report_and_the_audit(self):
        self.check("v0.2 scope", ["test report", "audit"])

    def test_readme_installation_names_the_plugins_and_how_the_server_starts(self):
        wanted = [ENTRY, "Plugins/", "StartServer"]
        loose = [line.strip() for line in self.section("Installation").splitlines()
                 if "MCPClientToolset" in line and not re.search(r"\bnot\b", line, re.I)]
        self.check("Installation", wanted, mask=ENTRY, groups=[PLUGINS],
                   extra=[f"'## Installation' names MCPClientToolset without saying 'not': {line!r}" for line in loose])

    def test_readme_usage_names_the_baseline_tools_and_the_camera_call(self):
        self.check("Usage", ["save_baseline", "compare_to_baseline", "SetCameraTransform"])

    def test_readme_usage_names_the_two_test_report_tools(self):
        self.check("Usage", ["report_last_run", "compare_reports"])

    def test_readme_usage_names_the_audit_tool(self):
        self.check("Usage", ["audit_current_level"])

    def test_readme_known_limitations_lists_each_of_the_six_limits(self):
        self.check("Known limitations", groups=LIMITATIONS)

    def test_readme_known_limitations_warns_that_without_a_renderer_a_material_function_texture_is_missed(self):
        self.check("Known limitations", groups=[("-nullrhi", "material function")])

    def test_readme_development_names_the_local_checks(self):
        self.check("Development", [".venv", "pytest", "compileall", "UnrealEditor-Cmd"])

    def test_readme_says_the_project_is_developed_with_Claude_Code(self):
        self.check(anchors=["Claude Code"])

    def test_readme_ai_contributions_lists_the_three_conditions(self):
        self.check("AI-assisted contributions", groups=AI_CONDITIONS, at_least=3)


class ContributingTest(DocTest):
    FILE = "CONTRIBUTING.md"

    def test_contributing_states_no_evidence_no_review(self):
        self.check(anchors=["no evidence, no review"])

    def test_contributing_rules_are_fifteen_numbered_items_each_with_its_keyword(self):
        rules = [(mark, text) for mark, text in items(self.section("Rules"), top_level=True) if mark.endswith(".")]
        marks = [mark for mark, _ in rules]
        order = [] if marks == [f"{n}." for n in range(1, 16)] else [f"'## Rules' must hold items '1.' to '15.', found {marks}"]
        self.check(extra=order + [f"'## Rules': rule {n} lacks {a!r}" for n, a in enumerate(RULES, start=1)
                                  if n > len(rules) or not has(rules[n - 1][1], a)])

    def test_contributing_ai_contributions_lists_the_three_conditions(self):
        self.check("AI-assisted contributions", groups=AI_CONDITIONS, at_least=3)

    def test_contributing_evidence_names_the_folder_the_manifest_the_three_levels_and_the_limit(self):
        self.check("Evidence", ["evidence/<run_id>/", "manifest.json", "template", "hash", "recalculat", "does not run"])


class PullRequestTemplateTest(DocTest):
    FILE = ".github/pull_request_template.md"

    def test_pull_request_template_has_the_six_titles(self):
        found = sections(self.text())
        titles = ["What and why", "Linked issue", "Evidence", "Tests", "AI disclosure", "Risks and limits"]
        self.check(extra=[f"no '## {title}' section" for title in titles if title.casefold() not in found])


class ChangelogTest(DocTest):
    FILE = "CHANGELOG.md"

    def test_changelog_keeps_the_0_1_0_entry_with_at_least_one_item(self):
        entry = next((body for title, body in sections(self.text()).items() if title.startswith("[0.1.0]")), "")
        self.check(extra=[] if items(entry) else ["no '## [0.1.0]' entry with at least one list item"])

    def test_changelog_consolidates_the_parts_in_the_0_2_0_entry(self):
        found = sections(self.text())
        entry = next((body for title, body in found.items() if title.startswith("[0.2.0]")), "")
        self.check(extra=[f"'## {title}' still holds list items; they belong to '## [0.2.0]'"
                          for title in ("unreleased", "[unreleased]") if items(found.get(title, ""))]
                   + ([] if items(entry) else ["no '## [0.2.0]' entry with at least one list item"]))


class GitattributesTest(DocTest):
    FILE = ".gitattributes"

    def test_gitattributes_forces_lf_line_endings_for_python_files(self):
        self.check(extra=[] if "*.py text eol=lf" in self.text().splitlines() else ["missing the line '*.py text eol=lf'"])


if __name__ == "__main__":
    unittest.main()
