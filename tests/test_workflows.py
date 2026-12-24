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


def block_under(lines, header):
    """Return the lines indented deeper than `header` (found by exact match),
    up to the first line at its depth or less. Blank and comment-only lines
    are left out; empty when the header is absent.
    """
    if header not in lines:
        return []
    depth, found = len(header) - len(header.lstrip()), []
    for line in lines[lines.index(header) + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if len(line) - len(line.lstrip()) <= depth:
            break
        found.append(line)
    return found


def job_block(text, name):
    """Return the lines under the job `name`; its keys sit at 4 spaces."""
    return block_under(text.splitlines(), f"  {name}:")


class BlockUnderTest(unittest.TestCase):
    def test_a_comment_line_inside_a_job_does_not_end_its_block(self):
        lines = ["  job:", "    a: 1", "# at column 0", "  # at column 2", "    b: 2", "  next:"]
        self.assertEqual(block_under(lines, "  job:"), ["    a: 1", "    b: 2"])


def job_steps(job):
    """Return the steps of a job block, each one a list of lines."""
    steps = []
    for line in block_under(job, "    steps:"):
        if line.startswith("      - "):
            steps.append([])
        steps[-1].append(line)
    return steps


CHECKOUT = [
    "      - uses: actions/checkout@"
    "3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
    "        with:",
    "          ref: ${{ github.event.pull_request.head.sha }}",
    "          fetch-depth: 0",
    "          persist-credentials: false",
]
SETUP_PYTHON = [
    "      - uses: actions/setup-python@"
    "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0",
    "        with:",
    '          python-version: "3.11"',
]
VALIDATOR = [
    "      - run: python -I -B --check-hash-based-pycs always "
    'tools/prevalidate.py --out "$RUNNER_TEMP/prevalidation.json"',
    "        env:",
    "          BASE_SHA: ${{ github.event.pull_request.base.sha }}",
    "          HEAD_SHA: ${{ github.event.pull_request.head.sha }}",
    "          PR_NUMBER: ${{ github.event.pull_request.number }}",
    "          PR_BODY: ${{ github.event.pull_request.body }}",
    "          CI_RESULT: ${{ needs.tests-without-editor.result }}",
]
UPLOAD = [
    "      - uses: actions/upload-artifact@"
    "cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2",
    "        with:",
    "          name: prevalidation",
    "          path: ${{ runner.temp }}/prevalidation.json",
    "          if-no-files-found: error",
    "          retention-days: 7",
    "          overwrite: true",
]
DOWNLOAD = ["      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2",
            "        continue-on-error: true", "        with:", "          name: prevalidation",
            "          run-id: ${{ github.event.workflow_run.id }}", "          github-token: ${{ github.token }}",
            "          path: ${{ runner.temp }}/prevalidation"]
COMMENT_RUN = ["      - run: python -I -B --check-hash-based-pycs always tools/prevalidate_comment.py", "        env:",
               "          GITHUB_TOKEN: ${{ github.token }}", "          RUN_ID: ${{ github.event.workflow_run.id }}",
               "          RUN_PATH: ${{ github.event.workflow_run.path }}",
               "          HEAD_SHA: ${{ github.event.workflow_run.head_sha }}",
               "          HEAD_REPOSITORY: ${{ github.event.workflow_run.head_repository.full_name }}",
               "          HEAD_BRANCH: ${{ github.event.workflow_run.head_branch }}",
               "          CONCLUSION: ${{ github.event.workflow_run.conclusion }}",
               "          ARTIFACT_DIR: ${{ runner.temp }}/prevalidation"]


class CommentWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue((path := WORKFLOWS / "pr-comentario.yml").is_file(), "pr-comentario.yml does not exist")
        self.text = path.read_text(encoding="utf-8")
        self.job = job_block(self.text, "comment")

    def test_it_runs_only_after_ci_and_drops_the_default_permissions(self):  # T13
        lines = self.text.splitlines()
        self.assertEqual(block_under(lines, "on:"),
                         ["  workflow_run:", "    workflows: [ci]", "    types: [completed]"])
        self.assertIn("permissions: {}", lines)

    def test_the_job_reads_and_writes_only_what_it_needs(self):  # T14
        for line in ("    if: ${{ github.event.workflow_run.event == 'pull_request' }}", "    runs-on: ubuntu-24.04",
                     "    timeout-minutes: 10"):
            with self.subTest(line):
                self.assertIn(line, self.job)
        self.assertEqual(block_under(self.job, "    permissions:"),
                         ["      contents: read", "      actions: read", "      pull-requests: write"])

    def test_the_steps_check_out_the_default_branch_and_fill_an_empty_folder(self):  # T15
        *first, last = job_steps(self.job)
        checkout = [CHECKOUT[0], "        with:", "          persist-credentials: false"]
        self.assertEqual(first, [checkout, SETUP_PYTHON, ['      - run: mkdir "$RUNNER_TEMP/prevalidation"'], DOWNLOAD])
        self.assertEqual((last[:2], sorted(last[2:])), (COMMENT_RUN[:2], sorted(COMMENT_RUN[2:])))


class PrevalidationJobTest(unittest.TestCase):
    def setUp(self):
        self.text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        self.job = job_block(self.text, "prevalidation")
        self.assertTrue(self.job, "ci.yml has no job named prevalidation")
        self.steps = job_steps(self.job)

    def test_the_prevalidation_job_runs_after_the_tests_only_on_pull_requests(
        self,
    ):
        for line in (
            "    needs: tests-without-editor",
            "    if: ${{ !cancelled() && github.event_name == 'pull_request' }}",
            "    runs-on: ubuntu-24.04",
            "    timeout-minutes: 10",
        ):
            with self.subTest(line):
                self.assertIn(line, self.job)
        self.assertEqual(
            [line for line in self.job if line.startswith("    name:")], []
        )
        self.assertTrue(job_block(self.text, "tests-without-editor"))
        self.assertEqual(
            block_under(self.text.splitlines(), "on:"),
            ["  push:", "    branches: [main]", "  pull_request:"],
        )

    def test_the_prevalidation_job_only_reads_the_repository(self):
        self.assertEqual(
            block_under(self.job, "    permissions:"), ["      contents: read"]
        )
        self.assertEqual(
            block_under(self.text.splitlines(), "permissions:"),
            ["  contents: read"],
        )

    def test_the_checkout_is_the_head_with_full_history_and_no_credentials(
        self,
    ):
        self.assertEqual(self.steps[0], CHECKOUT)

    def test_the_validator_runs_isolated_with_its_inputs_from_the_environment(
        self,
    ):
        runs = [step for step in self.steps if step[0].startswith("      - run:")]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0][:2], VALIDATOR[:2])
        self.assertEqual(sorted(runs[0][2:]), sorted(VALIDATOR[2:]))
        self.assertEqual(self.steps[1], SETUP_PYTHON)
        self.assertEqual(len(self.steps), 4)  # no extra step, such as one that installs packages, fits between them
        self.assertIsNone(re.search(r"\bpip\b", "\n".join(self.job)))

    def test_the_result_is_uploaded_only_when_the_validator_succeeds(self):
        self.assertEqual(self.steps[-1], UPLOAD)
        conditions = [
            line
            for step in self.steps
            for line in step
            if line[_ITEM_PREFIX.match(line).end():].startswith("if:")
        ]
        self.assertEqual(conditions, [])
        self.assertNotIn("always()", "\n".join(self.job))
