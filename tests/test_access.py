"""L1 acceptance: declared access mode of each tool.

Fixed contract:
  - `ue_agent_qa.core.access.READ == "READ"` and `WRITE == "WRITE"`;
  - `TOOL_ACCESS`: dictionary `"<Class>.<tool>" -> READ | WRITE`;
  - `check_docstring(name, docstring) -> str`: returns the mode (`"READ"`/`"WRITE"`)
    when the first line of the docstring ends, EXACTLY, with the marker
    `[access: <MODE>]` equal to `TOOL_ACCESS[name]`; raises `ValueError`
    when it does not end with it, when the marker names the other mode or when
    `name` is not in the manifest. Missing docstring (None): `ValueError` or `TypeError`.

The manifest is isolated with `mock.patch.dict(clear=True)` over the public data
`access.TOOL_ACCESS` (restored at the end of each test); no real state.
Positives and near-miss negatives in equal number.
"""
import re
import unittest
from unittest import mock

from ue_agent_qa.core import access

READ_TOOL = "VisualToolset.compare_viewport"
WRITE_TOOL = "VisualToolset.save_baseline"
UNLISTED_TOOL = "VisualToolset.delete_everything"

# (tool, docstring, expected mode). The expected mode is literal, independent of the constants.
ACCEPTED = [
    (READ_TOOL, "Compares the viewport with the baseline. [access: READ]", "READ"),
    (WRITE_TOOL, "Writes the baseline into baselines. [access: WRITE]", "WRITE"),
    (READ_TOOL, "[access: READ]", "READ"),
    (READ_TOOL, "Summary. [access: READ]\n\n    Detail: the mode [access: WRITE] does not count here.", "READ"),
    (READ_TOOL, "Compares [pixel] against [ref]. [access: READ]", "READ"),
    (WRITE_TOOL, "Writes the baseline. [access: WRITE]\n", "WRITE"),
    (READ_TOOL, "Compares the viewport view (action). [access: READ]", "READ"),
    (WRITE_TOOL, "Writes and replaces the baseline. [access: WRITE]\n\n    Changes the versioned PNG.", "WRITE"),
]

# Near misses: each one is one step away from being accepted.
REJECTED = [
    (READ_TOOL, "Compares. [access: read]"),                 # lower case
    (READ_TOOL, "Compares the viewport.\n[access: READ]"),   # marker on the second line
    (READ_TOOL, "Compares. [access: READ] "),                # trailing space
    (READ_TOOL, "Compares. [access:READ]"),                  # no space after the colon
    (READ_TOOL, "Compares. [access: WRITE]"),                # wrong mode (the manifest says READ)
    (WRITE_TOOL, "Writes. [access: READ]"),                  # wrong mode the other way round
    (READ_TOOL, "[access: READ] Compares the viewport."),    # marker is not at the end
    (UNLISTED_TOOL, "Deletes everything. [access: WRITE]"),  # right marker, but not in the manifest
]


class ManifestVocabularyTest(unittest.TestCase):
    def test_mode_constants(self):
        self.assertEqual(access.READ, "READ")
        self.assertEqual(access.WRITE, "WRITE")

    def test_every_manifest_value_is_read_or_write(self):
        self.assertIsInstance(access.TOOL_ACCESS, dict)
        for name, mode in access.TOOL_ACCESS.items():
            with self.subTest(tool=name):
                self.assertIn(mode, {access.READ, access.WRITE})

    def test_every_manifest_key_is_class_dot_tool(self):
        # fullmatch, not `$`: no "Class.tool\n" slipping through.
        pattern = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*")
        for name in access.TOOL_ACCESS:
            with self.subTest(tool=name):
                self.assertIsInstance(name, str)
                self.assertIsNotNone(pattern.fullmatch(name), "key outside <Class>.<tool>: %r" % name)


class CheckDocstringTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(
            access.TOOL_ACCESS, {READ_TOOL: "READ", WRITE_TOOL: "WRITE"}, clear=True
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_matching_docstring_returns_the_mode(self):
        for name, docstring, expected in ACCEPTED:
            with self.subTest(tool=name, docstring=docstring):
                self.assertEqual(access.check_docstring(name, docstring), expected)

    def test_near_miss_is_refused_with_value_error(self):
        for name, docstring in REJECTED:
            with self.subTest(tool=name, docstring=docstring):
                with self.assertRaises(ValueError):
                    access.check_docstring(name, docstring)

    def test_accepted_and_refused_cases_in_equal_number(self):
        self.assertEqual(len(ACCEPTED), len(REJECTED))

    def test_empty_docstring_is_refused(self):
        with self.assertRaises(ValueError):
            access.check_docstring(READ_TOOL, "")

    def test_missing_docstring_never_passes(self):
        with self.assertRaises((ValueError, TypeError)):
            access.check_docstring(READ_TOOL, None)


if __name__ == "__main__":
    unittest.main()
