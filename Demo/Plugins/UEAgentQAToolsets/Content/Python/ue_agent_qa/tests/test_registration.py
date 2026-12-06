"""Aceite L2 do ticket 01 (parte 01b): a porta nativa responde no editor.

Roda SO no editor (grupo `UEAgentQA.Editor`, G2 do design :265-275): importa
`unreal`, que nao existe fora dele. O `compileall` do G1 compila este arquivo
sem importa-lo.

Contrato (ticket 01, matriz de testes; design :31; `toolsets/_native.py:15-24`):
  - `toolset_registry` importa e `unreal.ToolsetRegistry.execute_tool` existe;
  - `call_native('AutomationTestToolset.AutomationTestToolset', 'GetTestResults', {})`
    volta sem levantar `NativeToolPending` (NV3) e devolve `dict` (NV1) com
    `tests` lista e `passed`, `failed`, `skipped`, `total`, `duration` numeros.

Nao afirmado de proposito: "total 0 sem rodada". `GetTestResults` descreve so a
ultima rodada de automacao e este proprio teste roda dentro de uma; o "total 0
sem rodada" fica para a sonda da R1, fora do editor em automacao. Aqui afirma-se
a FORMA do resultado, nunca os valores.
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
            self.fail("GetTestResults devolveu resultado incompleto (NV3): %s" % exc)

    def test_toolset_registry_module_imports(self):
        import toolset_registry

        self.assertIsNotNone(toolset_registry)

    def test_registry_is_available_in_the_editor(self):
        registry = getattr(unreal, "ToolsetRegistry", None)
        self.assertIsNotNone(registry, "unreal.ToolsetRegistry ausente")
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
                self.assertTrue(is_number(results[key]), "%s nao e numero: %r" % (key, results[key]))


if __name__ == "__main__":
    unittest.main()
