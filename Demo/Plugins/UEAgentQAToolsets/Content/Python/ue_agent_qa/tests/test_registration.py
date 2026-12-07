"""L2 acceptance: the native port answers inside the editor.

Runs ONLY in the editor (group `UEAgentQA.Editor`): it imports `unreal`, which
does not exist outside it. The local `compileall` check compiles this file
without importing it.

Contract (`toolsets/_native.py`):
  - `toolset_registry` imports and `unreal.ToolsetRegistry.execute_tool` exists;
  - `call_native('AutomationTestToolset.AutomationTestToolset', 'GetTestResults', {})`
    comes back without raising `NativeToolPending` (the call completes
    synchronously) and returns a `dict` with `tests` a list and `passed`,
    `failed`, `skipped`, `total`, `duration` numbers.

Deliberately not asserted: "total 0 without a run". `GetTestResults` describes
only the last automation run, and this very test runs inside one; "total 0
without a run" is left to the native-tool probe, outside an automation run.
Here the SHAPE of the result is asserted, never the values.
"""
import unittest

import unreal

from ue_agent_qa.core.native import NativeToolPending
from ue_agent_qa.toolsets._native import call_native

TOOLSET = "AutomationTestToolset.AutomationTestToolset"
TOOL = "GetTestResults"
NUMERIC_KEYS = ("passed", "failed", "skipped", "total", "duration")


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class RegistrationTest(unittest.TestCase):
    def results(self):
        try:
            return call_native(TOOLSET, TOOL, {})
        except NativeToolPending as exc:
            self.fail("GetTestResults returned an incomplete result (the call did not complete synchronously): %s" % exc)

    def test_toolset_registry_module_imports(self):
        import toolset_registry

        self.assertIsNotNone(toolset_registry)

    def test_registry_is_available_in_the_editor(self):
        registry = getattr(unreal, "ToolsetRegistry", None)
        self.assertIsNotNone(registry, "unreal.ToolsetRegistry missing")
        self.assertTrue(callable(getattr(registry, "execute_tool", None)))

    def test_get_test_results_comes_back_complete(self):
        self.results()

    def test_get_test_results_is_a_dict(self):
        self.assertIsInstance(self.results(), dict)

    def test_get_test_results_tests_is_a_list(self):
        results = self.results()
        self.assertIsInstance(results, dict)
        self.assertIn("tests", results)
        self.assertIsInstance(results["tests"], list)

    def test_get_test_results_counters_are_numbers(self):
        results = self.results()
        self.assertIsInstance(results, dict)
        for key in NUMERIC_KEYS:
            with self.subTest(key=key):
                self.assertIn(key, results)
                self.assertTrue(is_number(results[key]), "%s is not a number: %r" % (key, results[key]))


if __name__ == "__main__":
    unittest.main()
