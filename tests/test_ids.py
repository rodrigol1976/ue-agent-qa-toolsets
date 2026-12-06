"""L1 acceptance: nothing that comes from the caller becomes a path unchecked.

Fixed contract:
  - `validate_name(v)`    accepts `^[a-z0-9][a-z0-9_-]{0,63}$`;
  - `validate_run_id(v)`  accepts `^[0-9]{8}T[0-9]{6}Z(-[a-z0-9_-]{1,32})?$`;
  - `validate_label(v)`   accepts up to 32 characters, the same limit and the same
    alphabet (`[a-z0-9_-]`) as the run_id suffix (the label alphabet is inferred
    from the suffix and not yet confirmed);
  - valid: returns the value itself, unchanged; invalid: `ValueError`;
  - wrong type (None, 1, bytes, list): `ValueError` OR `TypeError` (this test's
    choice: accept both; what must never happen is a success, for instance
    coercing `1` into `"1"`).

The rule is WHOLE TEXT: `demo_front\\n` (a trailing newline) is refused;
in Python `$` matches before the final `\\n`, so the test needs it.
Positives and near-the-edge negatives in equal number per validator.
"""
import unittest

from ue_agent_qa.core import ids

STAMP = "20261206T150000Z"

NAME_OK = [
    "demo_front", "a", "a" * 64, "0abc", "9", "a-b_c", "demo-front-2", "baseline_01",
]
NAME_BAD = [
    "demo_front\n", "Demo_front", "-demo", "demo front", "../demo", "a" * 65, "démo", "",
]

RUN_ID_OK = [
    STAMP,
    STAMP + "-fixtures-pass",
    STAMP + "-a",
    STAMP + "-" + "a" * 32,
    STAMP + "-a_b-c",
    "00000000T000000Z",
    "99991231T235959Z",
    STAMP + "-0",
    STAMP + "-run_2-b",
]
RUN_ID_BAD = [
    "20261206T150000",            # no Z
    STAMP + "\n",                 # trailing newline
    STAMP + "-",                  # separator without a suffix
    STAMP + "-" + "a" * 33,       # 33-character suffix
    "20261206T150000z",           # lower-case z
    STAMP + "-A",                 # upper-case suffix
    "",
    "٢٠٢٦١٢٠٦T150000Z",  # Arabic-Indic digits
    "../" + STAMP,                # path
]

LABEL_OK = [
    "a" * 32, "a", "fixtures-pass", "pass_1", "0", "ab-cd_ef", "x9", "a1-b2_c3",
]
LABEL_BAD = [
    "a" * 33, "fix pass", "Fixtures", "a\n", "../x", "ação", "a/b", "a.b",
]

WRONG_TYPES = [None, 1, b"demo", ["demo"]]


class _ValidatorCases:
    """Mixin (not a TestCase: only the three classes below are collected, never an empty base)."""

    validator = None
    ok = ()
    bad = ()

    def test_valid_returns_the_value_itself(self):
        for value in self.ok:
            with self.subTest(value=value):
                self.assertEqual(type(self).validator(value), value)

    def test_invalid_raises_value_error(self):
        for value in self.bad:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    type(self).validator(value)

    def test_wrong_type_raises_and_never_returns_success(self):
        for value in WRONG_TYPES:
            with self.subTest(value=value):
                with self.assertRaises((ValueError, TypeError)):
                    type(self).validator(value)

    def test_positives_and_negatives_in_equal_number(self):
        self.assertEqual(len(self.ok), len(self.bad))


class ValidateNameTest(_ValidatorCases, unittest.TestCase):
    validator = staticmethod(ids.validate_name)
    ok = NAME_OK
    bad = NAME_BAD


class ValidateRunIdTest(_ValidatorCases, unittest.TestCase):
    validator = staticmethod(ids.validate_run_id)
    ok = RUN_ID_OK
    bad = RUN_ID_BAD


class ValidateLabelTest(_ValidatorCases, unittest.TestCase):
    validator = staticmethod(ids.validate_label)
    ok = LABEL_OK
    bad = LABEL_BAD


if __name__ == "__main__":
    unittest.main()
