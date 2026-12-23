"""L1 acceptance: pure verdict module of the visual regression tools.

Fixed contract (`ue_agent_qa.core.verdict`, no `unreal`, no state):
  - `SCHEMA = "ue-agent-qa.visual-verdict"`, `SCHEMA_VERSION = 1`,
    `BASELINE_SCHEMA = "ue-agent-qa.visual-baseline"`,
    `REASONS = ("capture_failed", "map_mismatch", "fov_mismatch", "size_mismatch")`,
    `FOV_TOLERANCE = 1e-3` degrees.
  - `check_thresholds(max_changed_ratio, pixel_tolerance)` returns the pair or
    raises `visual.VisualError`: a bool in either place, a ratio that is not an
    int or float, NaN or outside 0..1, a tolerance that is not an int or is
    outside 0..255. The message names the parameter, never the value.
  - `check_overwrite(overwrite)` returns a real bool; any other type is `TypeError`.
  - `decode_capture(image_data)` returns a `png.Image`, or `None` for empty,
    non-str, invalid base64 and undecodable PNG. It never raises.
  - `assemble(...)` returns `(verdict, diff)`. `verdict` is a dict, `summary` first,
    then `schema`, `schema_version`, `name`, `verdict`, `reason`, `metrics`,
    `threshold`; no `files`. `diff` is a `png.Image` only for pass and fail.
    First reason that applies: no capture, other map, FOV off by more than
    `FOV_TOLERANCE` (or missing, or not a finite number), other size.
    "I do not know" is never `pass`.
The baseline sidecar is the real fixture (map `DemoMap`, `camera_fov` 90.0).
Expected values are literals. FOV limits use dyadic offsets (2**-10 is inside the
tolerance, 2**-9 outside) because `90.001 - 90.0` is above 1e-3 in floating point.
Positives and near-miss negatives in equal number.
"""
import base64
import importlib
import json
import os
import unittest

import pngfactory
from ue_agent_qa.core import png as png_module
from ue_agent_qa.core import visual as visual_module

Image = png_module.Image
BASE = (100, 150, 200, 255)
FAR = (150, 150, 200, 255)
KEYS = ["summary", "schema", "schema_version", "name", "verdict", "reason", "metrics", "threshold"]
FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "visual", "sidecar_valid.json")
UNSET = object()


def solid(width, height, rgba=BASE):
    return Image(width, height, bytes(rgba) * (width * height))


def with_changed(width, height, count):
    """`solid` with the first `count` pixels far from BASE (delta 50, above any tolerance)."""
    return Image(width, height, bytes(FAR) * count + bytes(BASE) * (width * height - count))


def sidecar(**override):
    with open(FIXTURE, encoding="utf-8") as handle:
        data = json.load(handle)
    data.update(override)
    return data


class Case(unittest.TestCase):
    @property
    def v(self):
        return importlib.import_module("ue_agent_qa.core.verdict")

    def run_assemble(self, capture=UNSET, baseline=None, fov=90.0, current_map="DemoMap",
                     ratio=0.001, tolerance=8, side=None):
        return self.v.assemble(
            name="qa_demo", baseline=baseline or solid(2, 2), baseline_sidecar=side or sidecar(),
            capture=solid(2, 2) if capture is UNSET else capture, capture_fov=fov,
            current_map=current_map, max_changed_ratio=ratio, pixel_tolerance=tolerance)


class ConstantsTest(Case):
    def test_closed_vocabulary(self):
        self.assertEqual(self.v.SCHEMA, "ue-agent-qa.visual-verdict")
        self.assertEqual(self.v.SCHEMA_VERSION, 1)
        self.assertEqual(self.v.BASELINE_SCHEMA, "ue-agent-qa.visual-baseline")
        self.assertEqual(self.v.REASONS, ("capture_failed", "map_mismatch", "fov_mismatch", "size_mismatch"))
        self.assertEqual(self.v.FOV_TOLERANCE, 1e-3)


class CheckThresholdsTest(Case):
    def test_accepts_defaults_and_both_edges(self):
        for ratio, tolerance in [(0.001, 8), (0, 0), (1, 255), (0.5, 128), (1.0, 255)]:
            with self.subTest(ratio=ratio, tolerance=tolerance):
                self.assertEqual(self.v.check_thresholds(ratio, tolerance), (ratio, tolerance))

    def test_rejects_ratio_outside_unit_interval_and_not_a_number(self):
        for ratio in (-1e-9, 1.0000001, 2, -1, float("nan"), float("inf"), float("-inf")):
            with self.subTest(ratio=ratio), self.assertRaises(visual_module.VisualError):
                self.v.check_thresholds(ratio, 8)

    def test_rejects_tolerance_outside_byte_range(self):
        for tolerance in (-1, 256, 1000):
            with self.subTest(tolerance=tolerance), self.assertRaises(visual_module.VisualError):
                self.v.check_thresholds(0.001, tolerance)

    def test_rejects_bool_where_a_number_is_asked(self):
        for ratio, tolerance in [(True, 8), (False, 8), (0.001, True), (0.001, False)]:
            with self.subTest(ratio=ratio, tolerance=tolerance), self.assertRaises(visual_module.VisualError):
                self.v.check_thresholds(ratio, tolerance)

    def test_rejects_wrong_types(self):
        for ratio, tolerance in [("0.5", 8), (None, 8), (0.001, 8.0), (0.001, 8.5), (0.001, "8"), (0.001, None)]:
            with self.subTest(ratio=ratio, tolerance=tolerance), self.assertRaises(visual_module.VisualError):
                self.v.check_thresholds(ratio, tolerance)

    def test_error_names_the_parameter_and_never_the_value(self):
        for args, parameter, secret in [((7.25, 8), "max_changed_ratio", "7.25"), ((0.5, 4096), "pixel_tolerance", "4096")]:
            with self.subTest(parameter=parameter):
                with self.assertRaises(visual_module.VisualError) as caught:
                    self.v.check_thresholds(*args)
                self.assertIn(parameter, str(caught.exception))
                self.assertNotIn(secret, str(caught.exception))


class CheckOverwriteTest(Case):
    def test_real_bool_comes_back(self):
        self.assertIs(self.v.check_overwrite(True), True)
        self.assertIs(self.v.check_overwrite(False), False)

    def test_anything_else_is_a_type_error(self):
        for value in (0, 1, "true", "", None, 1.0, [True]):
            with self.subTest(value=value), self.assertRaises(TypeError):
                self.v.check_overwrite(value)


class DecodeCaptureTest(Case):
    @staticmethod
    def b64(png_bytes):
        return base64.b64encode(png_bytes).decode("ascii")

    def test_decodes_rgba_and_expands_rgb(self):
        rgba = bytes(range(16))
        image = self.v.decode_capture(self.b64(pngfactory.make_png(2, 2, color_type=6, pixels=rgba)))
        self.assertEqual((image.width, image.height, bytes(image.pixels)), (2, 2, rgba))
        rgb = bytes(range(12))
        image = self.v.decode_capture(self.b64(pngfactory.make_png(2, 2, color_type=2, pixels=rgb)))
        self.assertEqual(bytes(image.pixels), pngfactory.rgb_to_rgba(rgb))

    def test_unusable_data_is_none_and_never_raises(self):
        good = pngfactory.make_png(2, 2)
        cases = {
            "empty": "", "none": None, "bytes": good, "number": 12345,
            "not base64": "!!!not base64!!!", "newline in base64": self.b64(good) + "\n",
            "base64 of text": self.b64(b"hello"), "truncated": self.b64(good[:-20]),
            "bad crc": self.b64(pngfactory.make_png(2, 2, corrupt_crc=True)),
        }
        for label, data in cases.items():
            with self.subTest(case=label):
                self.assertIsNone(self.v.decode_capture(data))


class AssembleShapeTest(Case):
    def test_pass_shape(self):
        verdict, diff = self.run_assemble(ratio=0.5, tolerance=3)
        self.assertEqual(list(verdict), KEYS)
        self.assertEqual((verdict["schema"], verdict["name"], verdict["verdict"], verdict["reason"]),
                         ("ue-agent-qa.visual-verdict", "qa_demo", "pass", ""))
        self.assertEqual(verdict["schema_version"], 1)
        self.assertIs(type(verdict["schema_version"]), int)
        self.assertEqual(verdict["threshold"], {"max_changed_ratio": 0.5, "pixel_tolerance": 3})
        self.assertEqual((verdict["metrics"]["changed_pixels"], verdict["metrics"]["total_pixels"]), (0, 4))
        self.assertEqual((diff.width, diff.height), (2, 2))
        self.assertNotIn("files", verdict)

    def test_summary_starts_with_the_verdict_on_one_short_line(self):
        for capture, expected in [(solid(2, 2), "pass"), (with_changed(2, 2, 2), "fail"), (None, "incomparable")]:
            with self.subTest(expected=expected):
                summary = self.run_assemble(capture=capture)[0]["summary"]
                self.assertTrue(summary.startswith(expected + ":"), summary)
                self.assertNotIn("\n", summary)
                self.assertLess(len(summary), 120)
        self.assertIn("capture_failed", self.run_assemble(capture=None)[0]["summary"])

    def test_fail_has_metrics_and_a_diff_of_the_same_size(self):
        verdict, diff = self.run_assemble(capture=with_changed(2, 2, 2))
        self.assertEqual(verdict["verdict"], "fail")
        self.assertEqual(verdict["reason"], "")
        self.assertEqual((verdict["metrics"]["changed_pixels"], verdict["metrics"]["total_pixels"]), (2, 4))
        self.assertIsInstance(diff, Image)
        self.assertEqual((diff.width, diff.height), (2, 2))

    def test_ratio_limit_is_inclusive_to_the_last_digit(self):
        capture = with_changed(2, 2, 1)
        self.assertEqual(self.run_assemble(capture=capture, ratio=0.25)[0]["verdict"], "pass")
        self.assertEqual(self.run_assemble(capture=capture, ratio=0.2499)[0]["verdict"], "fail")

    def test_pixel_tolerance_limit_is_inclusive(self):
        capture = with_changed(2, 2, 4)
        self.assertEqual(self.run_assemble(capture=capture, tolerance=50)[0]["verdict"], "pass")
        self.assertEqual(self.run_assemble(capture=capture, tolerance=49)[0]["verdict"], "fail")

    def test_invalid_thresholds_raise_even_when_the_capture_is_absent(self):
        for ratio, tolerance in [(2, 8), (True, 8), (0.001, 256), (0.001, 8.0)]:
            with self.subTest(ratio=ratio, tolerance=tolerance), self.assertRaises(visual_module.VisualError):
                self.run_assemble(capture=None, ratio=ratio, tolerance=tolerance)


class AssembleIncomparableTest(Case):
    def assert_incomparable(self, reason, **kwargs):
        verdict, diff = self.run_assemble(**kwargs)
        self.assertEqual(list(verdict), KEYS)
        self.assertEqual((verdict["verdict"], verdict["reason"]), ("incomparable", reason))
        self.assertIsNone(verdict["metrics"])
        self.assertIsNone(diff)
        self.assertEqual(verdict["threshold"], {"max_changed_ratio": kwargs.get("ratio", 0.001),
                                                "pixel_tolerance": kwargs.get("tolerance", 8)})

    def test_capture_failed(self):
        self.assert_incomparable("capture_failed", capture=None, ratio=0.3, tolerance=5)

    def test_map_mismatch_is_exact(self):
        self.assert_incomparable("map_mismatch", current_map="OtherMap")
        self.assert_incomparable("map_mismatch", current_map="demomap")
        self.assert_incomparable("map_mismatch", current_map="")
        self.assertEqual(self.run_assemble(current_map="DemoMap")[0]["verdict"], "pass")

    def test_size_mismatch_by_one_pixel(self):
        self.assert_incomparable("size_mismatch", capture=solid(2, 3))
        self.assert_incomparable("size_mismatch", capture=solid(3, 2))
        self.assertEqual(self.run_assemble(capture=solid(2, 2))[0]["verdict"], "pass")

    def test_fov_inside_and_outside_the_tolerance_on_both_sides(self):
        for fov in (90.0, 90.0 + 2 ** -10, 90.0 - 2 ** -10):
            with self.subTest(fov=fov):
                self.assertEqual(self.run_assemble(fov=fov)[0]["verdict"], "pass")
        for fov in (90.0 + 2 ** -9, 90.0 - 2 ** -9, 60.0, 0, 360.0):
            with self.subTest(fov=fov):
                self.assert_incomparable("fov_mismatch", fov=fov)

    def test_fov_that_is_not_a_finite_number_is_never_a_pass(self):
        for fov in (None, "90", "", float("nan"), float("inf"), [90.0], {}):
            with self.subTest(fov=fov):
                self.assert_incomparable("fov_mismatch", fov=fov)

    def test_fov_is_compared_with_the_baseline_not_a_constant(self):
        side = sidecar()
        side["provenance"][0]["camera_fov"] = 60.0
        self.assertEqual(self.run_assemble(fov=60.0, side=side)[0]["verdict"], "pass")
        self.assert_incomparable("fov_mismatch", fov=90.0, side=side)

    def test_first_reason_wins(self):
        self.assert_incomparable("capture_failed", capture=None, current_map="Other", fov=10.0)
        self.assert_incomparable("map_mismatch", current_map="Other", fov=10.0, capture=solid(3, 3))
        self.assert_incomparable("fov_mismatch", fov=10.0, capture=solid(3, 3))
        self.assert_incomparable("size_mismatch", capture=solid(3, 3))

    def test_nothing_unknown_ever_passes(self):
        unknown = [dict(capture=None), dict(current_map="Other"), dict(fov=None), dict(capture=solid(1, 1))]
        for kwargs in unknown:
            with self.subTest(kwargs=sorted(kwargs)):
                verdict, diff = self.run_assemble(**kwargs)
                self.assertNotEqual(verdict["verdict"], "pass")
                self.assertIn(verdict["reason"], self.v.REASONS)
                self.assertIsNone(diff)


if __name__ == "__main__":
    unittest.main()
