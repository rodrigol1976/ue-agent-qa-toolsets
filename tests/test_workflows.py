"""Local check for the workflow YAML shape that GitHub rejects.

In an unquoted YAML scalar, ": " after the key separator opens a mapping,
so GitHub refuses the whole workflow file ("You have an error in your yaml
syntax"). These tests catch that shape before a push.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"

_ITEM_PREFIX = re.compile(r"^\s*(?:-\s+)*")
_COMMENT = re.compile(r"(?:^|\s)#.*$")
_BLOCK_HEADER = re.compile(r"^[|>][1-9+-]*$")


def find_ambiguous_lines(text):
    """Return (number, line) for each key line whose unquoted scalar value
    contains ": " after the first ": ".

    Skips comments (whole line or end of line), quoted values, flow
    collections and the content of literal or folded blocks.
    """
    found = []
    block_column = None
    for number, line in enumerate(text.splitlines(), start=1):
        if block_column is not None:
            indent = len(line) - len(line.lstrip())
            if not line.strip() or indent > block_column:
                continue
            block_column = None
        column = _ITEM_PREFIX.match(line).end()
        content = _COMMENT.sub("", line[column:]).rstrip()
        _, sep, value = content.partition(": ")
        value = value.strip()
        if not sep or value[:1] in ("'", '"', "[", "{"):
            continue
        if _BLOCK_HEADER.match(value):
            block_column = column
            continue
        if ": " in value:
            found.append((number, line))
    return found


LINE_24_9A13397 = (
    "        run: python -m pip install --require-hashes"
    " --only-binary=:all: -r requirements-dev.txt"
)


class FindAmbiguousLinesTest(unittest.TestCase):
    def test_flags_line_24_of_commit_9a13397(self):
        text = "\n" * 23 + LINE_24_9A13397 + "\n"
        self.assertEqual(find_ambiguous_lines(text), [(24, LINE_24_9A13397)])

    def test_flags_colon_space_in_name_value(self):
        line = "name: CI: lint and tests"
        self.assertEqual(find_ambiguous_lines(line), [(1, line)])

    def test_flags_key_in_list_item(self):
        line = "      - run: a: b"
        self.assertEqual(find_ambiguous_lines(line), [(1, line)])

    def test_flags_key_after_literal_block_ends(self):
        text = "      - run: |\n          echo a: b\n        name: c: d\n"
        expected = [(3, "        name: c: d")]
        self.assertEqual(find_ambiguous_lines(text), expected)

    def test_ignores_url_value(self):
        text = "url: https://example.com/a/b\n"
        self.assertEqual(find_ambiguous_lines(text), [])

    def test_ignores_colon_space_in_end_of_line_comment(self):
        text = "      - uses: actions/checkout@0123abcd # v1: y\n"
        self.assertEqual(find_ambiguous_lines(text), [])

    def test_ignores_quoted_values(self):
        text = "name: \"CI: lint\"\n        run: 'echo a: b'\n"
        self.assertEqual(find_ambiguous_lines(text), [])

    def test_ignores_command_inside_literal_or_folded_block(self):
        text = (
            "      - run: |\n"
            "          python -m pip install --only-binary=:all: -r r.txt\n"
            "      - run: >-\n"
            "          echo a: b\n"
        )
        self.assertEqual(find_ambiguous_lines(text), [])


class WorkflowFilesTest(unittest.TestCase):
    def test_workflows_have_no_ambiguous_lines(self):
        paths = sorted(
            [*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]
        )
        self.assertTrue(paths, f"no workflow file in {WORKFLOWS}")
        found = [
            f"{path.relative_to(ROOT)}:{number}: {line.strip()}"
            for path in paths
            for number, line in find_ambiguous_lines(
                path.read_text(encoding="utf-8")
            )
        ]
        self.assertEqual(found, [], "\n".join(found))
