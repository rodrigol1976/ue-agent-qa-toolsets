"""Aceite L1 do ticket 01 (parte 01a): adaptador puro da porta nativa.

Contrato fixado (design-v0.1.md:101-105 e :243-244):
  `ue_agent_qa.core.native.parse_result(result, toolset, tool)` sobre um objeto
  com `is_complete`, `error` e `value`:
    - `is_complete` falso            -> levanta `NativeToolPending`
    - `error` nao vazio              -> levanta `NativeToolError`, mensagem
                                        `"<toolset>.<tool>: <erro nativo>"`
    - senao                          -> `json.loads(value)`; se vier texto JSON
                                        dentro de texto, decodifica de novo
    - `value` que nao e JSON         -> levanta `NativeToolError` com
                                        `<toolset>.<tool>` na mensagem
  As duas excecoes vem de `ue_agent_qa.core.native`. O objeto de resultado e um
  `types.SimpleNamespace`: nenhum `unreal`, nenhum estado real.

Nao fixado de proposito [NV]: precedencia quando `is_complete` e falso E `error`
vem preenchido; resultado cujo texto interno nao e JSON (`'"abc"'`).
Positivos e quase-acertos negativos em numero igual (A-260).
"""
import json
import types
import unittest

from ue_agent_qa.core.native import NativeToolError, NativeToolPending, parse_result

TOOLSET = "EditorToolset.EditorAppToolset"
TOOL = "CaptureViewport"
PREFIX = "EditorToolset.EditorAppToolset.CaptureViewport:"


def result(is_complete=True, error="", value=""):
    return types.SimpleNamespace(is_complete=is_complete, error=error, value=value)


# (valor bruto, esperado) com is_complete verdadeiro e error vazio.
# Esperados sao literais, nao recomputados pelo json do teste.
DECODED = [
    ('{"tests": []}', {"tests": []}),
    ('"{\\"tests\\": []}"', {"tests": []}),               # JSON dentro de texto
    ("[1, 2]", [1, 2]),
    ('{\n  "total": 0,\n  "tests": []\n}', {"total": 0, "tests": []}),
]

# Quase-acertos que NAO podem devolver sucesso.
REJECTED = [
    ("pendente", result(is_complete=False, value="")),
    ("pendente com valor ja valido", result(is_complete=False, value='{"tests": []}')),
    ("erro nativo", result(error="falhou")),
    ("texto que nao e JSON", result(value="{nao json")),
    ("JSON truncado", result(value='{"tests": [')),
    ("completo sem carga", result(value="")),
]


class ParseResultTest(unittest.TestCase):
    def test_pendente_levanta_native_tool_pending(self):
        with self.assertRaises(NativeToolPending):
            parse_result(result(is_complete=False), TOOLSET, TOOL)

    def test_pendente_vence_mesmo_com_valor_ja_valido(self):
        with self.assertRaises(NativeToolPending):
            parse_result(result(is_complete=False, value='{"tests": []}'), TOOLSET, TOOL)

    def test_erro_nativo_levanta_native_tool_error_com_toolset_ponto_tool(self):
        with self.assertRaises(NativeToolError) as caught:
            parse_result(result(error="falhou"), TOOLSET, TOOL)
        message = str(caught.exception)
        self.assertTrue(message.startswith(PREFIX), "mensagem: %r" % message)
        self.assertIn("falhou", message)

    def test_json_valido_vira_o_objeto(self):
        self.assertEqual(parse_result(result(value='{"tests": []}'), TOOLSET, TOOL), {"tests": []})

    def test_json_dentro_de_texto_e_decodificado_de_novo(self):
        raw = '"{\\"tests\\": []}"'
        self.assertIsInstance(json.loads(raw), str)  # guarda: o literal de fato e texto com JSON dentro
        self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), {"tests": []})

    def test_valor_que_nao_e_json_levanta_native_tool_error_com_toolset_ponto_tool(self):
        with self.assertRaises(NativeToolError) as caught:
            parse_result(result(value="{nao json"), "AutomationTestToolset.AutomationTestToolset", "GetTestResults")
        self.assertIn(
            "AutomationTestToolset.AutomationTestToolset.GetTestResults", str(caught.exception)
        )

    def test_erro_vazio_com_valor_valido_nao_levanta(self):
        self.assertEqual(
            parse_result(result(error="", value='{"tests": []}'), TOOLSET, TOOL), {"tests": []}
        )

    def test_erro_none_com_valor_valido_nao_levanta(self):
        self.assertEqual(
            parse_result(result(error=None, value='{"tests": []}'), TOOLSET, TOOL), {"tests": []}
        )

    def test_decodificacoes_aceitas(self):
        for raw, expected in DECODED:
            with self.subTest(valor=raw):
                self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), expected)

    def test_quase_acertos_nunca_devolvem_sucesso(self):
        for label, native_result in REJECTED:
            with self.subTest(caso=label):
                with self.assertRaises((NativeToolPending, NativeToolError)):
                    parse_result(native_result, TOOLSET, TOOL)

    def test_aceitos_e_rejeitados_em_numero_igual(self):
        accepted = len(DECODED) + 2  # + os dois "erro vazio/None com valor valido"
        self.assertEqual(accepted, len(REJECTED))


# Envelope real do execute_tool (sonda sem interface, Demo/Saved/UEAgentQA/probe/
# get_test_results.json): `value` e texto JSON de {"returnValue": "<texto JSON>"}.
INNER = {"tests": [], "passed": 0, "failed": 0, "skipped": 0, "total": 0, "duration": 0}
INNER_TEXT = '{"tests": [], "passed": 0, "failed": 0, "skipped": 0, "total": 0, "duration": 0}'


class ReturnValueEnvelopeTest(unittest.TestCase):
    def test_return_value_com_texto_json_devolve_o_objeto_de_dentro(self):
        raw = json.dumps({"returnValue": INNER_TEXT})
        self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), INNER)

    def test_return_value_ja_objeto_devolve_o_objeto(self):
        raw = '{"returnValue": {"tests": [], "total": 0}}'
        self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), {"tests": [], "total": 0})

    def test_return_value_com_texto_que_nao_e_json_levanta_native_tool_error(self):
        raw = '{"returnValue": "{nao json"}'
        with self.assertRaises(NativeToolError) as caught:
            parse_result(result(value=raw), "AutomationTestToolset.AutomationTestToolset", "GetTestResults")
        self.assertIn(
            "AutomationTestToolset.AutomationTestToolset.GetTestResults", str(caught.exception)
        )

    # Quase-acertos do envelope: `returnValue` junto de outra chave nao e o envelope
    # e volta como esta (dois, o mesmo numero dos dois desembrulhos acima, A-260).
    def test_return_value_com_outra_chave_nao_e_desembrulhado(self):
        cases = [
            ('{"returnValue": "{\\"total\\": 0}", "error": ""}',
             {"returnValue": '{"total": 0}', "error": ""}),
            ('{"returnValue": {"total": 0}, "extra": 1}',
             {"returnValue": {"total": 0}, "extra": 1}),
        ]
        for raw, expected in cases:
            with self.subTest(valor=raw):
                self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), expected)


if __name__ == "__main__":
    unittest.main()
