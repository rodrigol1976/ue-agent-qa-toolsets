"""L1 acceptance: pure adapter of the native port.

Fixed contract:
  `ue_agent_qa.core.native.parse_result(result, toolset, tool)` over an object
  with `is_complete`, `error` and `value`:
    - `is_complete` false            -> raises `NativeToolPending`
    - `error` not empty              -> raises `NativeToolError`, message
                                        `"<toolset>.<tool>: <native error>"`
    - otherwise                      -> `json.loads(value)`; if it is JSON text
                                        inside text, decodes again
    - `value` that is not JSON       -> raises `NativeToolError` with
                                        `<toolset>.<tool>` in the message
  Both exceptions come from `ue_agent_qa.core.native`. The result object is a
  `types.SimpleNamespace`: no `unreal`, no real state.

Deliberately not fixed (not yet confirmed against the engine): precedence when
`is_complete` is false AND `error` is filled; a result whose inner text is not
JSON (`'"abc"'`).
Positives and near-miss negatives in equal number.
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


# (raw value, expected) with is_complete true and error empty.
# The expected values are literals, not recomputed by the test's json.
DECODED = [
    ('{"tests": []}', {"tests": []}),
    ('"{\\"tests\\": []}"', {"tests": []}),               # JSON inside text
    ("[1, 2]", [1, 2]),
    ('{\n  "total": 0,\n  "tests": []\n}', {"total": 0, "tests": []}),
]

# Near misses that must NOT return success.
REJECTED = [
    ("pending", result(is_complete=False, value="")),
    ("pending with an already valid value", result(is_complete=False, value='{"tests": []}')),
    ("native error", result(error="failed")),
    ("text that is not JSON", result(value="{not json")),
    ("truncated JSON", result(value='{"tests": [')),
    ("complete without a payload", result(value="")),
]


class ParseResultTest(unittest.TestCase):
    def test_pending_raises_native_tool_pending(self):
        with self.assertRaises(NativeToolPending):
            parse_result(result(is_complete=False), TOOLSET, TOOL)

    def test_pending_wins_even_with_an_already_valid_value(self):
        with self.assertRaises(NativeToolPending):
            parse_result(result(is_complete=False, value='{"tests": []}'), TOOLSET, TOOL)

    def test_native_error_raises_native_tool_error_with_toolset_dot_tool(self):
        with self.assertRaises(NativeToolError) as caught:
            parse_result(result(error="failed"), TOOLSET, TOOL)
        message = str(caught.exception)
        self.assertTrue(message.startswith(PREFIX), "message: %r" % message)
        self.assertIn("failed", message)

    def test_valid_json_becomes_the_object(self):
        self.assertEqual(parse_result(result(value='{"tests": []}'), TOOLSET, TOOL), {"tests": []})

    def test_json_inside_text_is_decoded_again(self):
        raw = '"{\\"tests\\": []}"'
        self.assertIsInstance(json.loads(raw), str)  # guard: the literal really is text with JSON inside
        self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), {"tests": []})

    def test_value_that_is_not_json_raises_native_tool_error_with_toolset_dot_tool(self):
        with self.assertRaises(NativeToolError) as caught:
            parse_result(result(value="{not json"), "AutomationTestToolset.AutomationTestToolset", "GetTestResults")
        self.assertIn(
            "AutomationTestToolset.AutomationTestToolset.GetTestResults", str(caught.exception)
        )

    def test_empty_error_with_valid_value_does_not_raise(self):
        self.assertEqual(
            parse_result(result(error="", value='{"tests": []}'), TOOLSET, TOOL), {"tests": []}
        )

    def test_none_error_with_valid_value_does_not_raise(self):
        self.assertEqual(
            parse_result(result(error=None, value='{"tests": []}'), TOOLSET, TOOL), {"tests": []}
        )

    def test_accepted_decodings(self):
        for raw, expected in DECODED:
            with self.subTest(value=raw):
                self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), expected)

    def test_near_misses_never_return_success(self):
        for label, native_result in REJECTED:
            with self.subTest(case=label):
                with self.assertRaises((NativeToolPending, NativeToolError)):
                    parse_result(native_result, TOOLSET, TOOL)

    def test_accepted_and_rejected_in_equal_number(self):
        accepted = len(DECODED) + 2  # + the two "empty/None error with valid value"
        self.assertEqual(accepted, len(REJECTED))


# Real execute_tool envelope (headless probe, Demo/Saved/UEAgentQA/probe/
# get_test_results.json): `value` is JSON text of {"returnValue": "<JSON text>"}.
INNER = {"tests": [], "passed": 0, "failed": 0, "skipped": 0, "total": 0, "duration": 0}
INNER_TEXT = '{"tests": [], "passed": 0, "failed": 0, "skipped": 0, "total": 0, "duration": 0}'


class ReturnValueEnvelopeTest(unittest.TestCase):
    def test_return_value_with_json_text_returns_the_inner_object(self):
        raw = json.dumps({"returnValue": INNER_TEXT})
        self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), INNER)

    def test_return_value_already_an_object_returns_the_object(self):
        raw = '{"returnValue": {"tests": [], "total": 0}}'
        self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), {"tests": [], "total": 0})

    def test_return_value_with_text_that_is_not_json_raises_native_tool_error(self):
        raw = '{"returnValue": "{not json"}'
        with self.assertRaises(NativeToolError) as caught:
            parse_result(result(value=raw), "AutomationTestToolset.AutomationTestToolset", "GetTestResults")
        self.assertIn(
            "AutomationTestToolset.AutomationTestToolset.GetTestResults", str(caught.exception)
        )

    # Envelope near misses: `returnValue` next to another key is not the envelope
    # and comes back as is (two, the same number as the two unwraps above).
    def test_return_value_with_another_key_is_not_unwrapped(self):
        cases = [
            ('{"returnValue": "{\\"total\\": 0}", "error": ""}',
             {"returnValue": '{"total": 0}', "error": ""}),
            ('{"returnValue": {"total": 0}, "extra": 1}',
             {"returnValue": {"total": 0}, "extra": 1}),
        ]
        for raw, expected in cases:
            with self.subTest(value=raw):
                self.assertEqual(parse_result(result(value=raw), TOOLSET, TOOL), expected)


class CapturePayloadTest(unittest.TestCase):
    """`core.native.capture_payload(transform)`: the `CaptureViewport` argument for a saved pose.

    Fixed contract: a dict with exactly `captureTransform` (the received transform, no
    conversion, not mutated) and `annotations` (`gridSpacing` 0 and `maxLabelDistance` 0, ints).
    Reached through the module, so the rest of this file does not depend on the new name.
    """

    POSE = {"translation": {"x": 100.0, "y": -250.5, "z": 180.0},
            "rotation": {"w": 0.7, "x": 0.0, "y": 0.1, "z": 0.7}, "scale3D": {"x": 1.0, "y": 1.0, "z": 1.0}}

    def payload(self, transform):
        from ue_agent_qa.core import native as native_module
        return native_module.capture_payload(transform)

    def test_exact_keys_and_zeroed_annotations(self):
        payload = self.payload(self.POSE)
        self.assertEqual(sorted(payload), ["annotations", "captureTransform"])
        self.assertEqual(payload["annotations"], {"gridSpacing": 0, "maxLabelDistance": 0})
        for value in payload["annotations"].values():
            self.assertIs(type(value), int)

    def test_transform_passes_through_without_conversion_or_mutation(self):
        original = json.loads(json.dumps(self.POSE))
        for transform in (self.POSE, {"w": 1.0, "x": 0.0, "y": 0.0, "z": 0.0}, {}, [1.0, 2.0], "opaque"):
            with self.subTest(transform=transform):
                before = json.dumps(transform, sort_keys=True)
                self.assertEqual(self.payload(transform)["captureTransform"], transform)
                self.assertEqual(json.dumps(transform, sort_keys=True), before)
        self.assertEqual(self.POSE, original)

    def test_every_call_returns_its_own_annotations(self):
        first = self.payload(self.POSE)
        first["annotations"]["gridSpacing"] = 99
        self.assertEqual(self.payload(self.POSE)["annotations"], {"gridSpacing": 0, "maxLabelDistance": 0})


if __name__ == "__main__":
    unittest.main()
