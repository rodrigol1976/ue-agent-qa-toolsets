"""L1 acceptance: image comparison, verdict and difference image (`ue_agent_qa.core.visual`).

Fixed contract:
  - `DEFAULT_MAX_CHANGED_RATIO = 0.001` and `DEFAULT_PIXEL_TOLERANCE = 8`;
  - `VisualError` subclasses `ValueError`. It is raised when `max_changed_ratio` is not an
    int or float in 0..1 (finite, never a bool), when `pixel_tolerance` is not an int in
    0..255 (never a bool), or when `len(pixels) != width*height*4`; the message names the
    parameter and never the value received;
  - `compare(baseline, capture, max_changed_ratio=..., pixel_tolerance=...)` takes two
    `png.Image` and returns a dict with `verdict`, `reason`, `metrics`, `threshold`,
    `baseline_size` and `capture_size` (`[width, height]`). Same size: `pass` when
    `changed_ratio <= max_changed_ratio`, else `fail`, `reason` is "", `metrics` holds
    `changed_pixels`, `total_pixels`, `changed_ratio`, `mean_abs_error`, `max_channel_delta`.
    Different size: `incomparable`, `size_mismatch`, `metrics` is None. `threshold` always
    holds `max_changed_ratio` and `pixel_tolerance`;
  - a pixel changed when its largest |delta| over R, G, B and A is strictly above
    `pixel_tolerance`; `mean_abs_error` is the sum of |delta| over R, G and B of every pixel
    divided by 3 * total_pixels (alpha is not in it); `max_channel_delta` is an int over
    R, G, B and A;
  - `diff_image(baseline, capture, pixel_tolerance=...)` returns a `png.Image` of the same
    size: a changed pixel is (255, 0, 0, 255), any other is grey (`luma // 3` on the three
    channels, alpha 255) with `luma = (299*R + 587*G + 114*B) // 1000` of the capture;
    different sizes raise `VisualError`.

Every edge is tested on both sides: |delta| equal to the tolerance and one above, a ratio
equal to the limit and one above. Images are tiny (at most 40x25), built here by hand.
Positives and near-miss negatives in equal number.
"""
import hashlib
import json
import unittest

from ue_agent_qa.core import png as png_module
from ue_agent_qa.core import visual as visual_module

Image = png_module.Image
BASE = (100, 150, 200, 255)
RED = (255, 0, 0, 255)

# Eight pixels (4x2) worked by hand. Grey = luma // 3 with luma taken from the CAPTURE:
# 18150 -> 18 -> 6; 141490 -> 141 -> 47 (the baseline would give 140 -> 46); 255000 -> 255 -> 85;
# 0 -> 0; 95304 -> 95 -> 31. Pixels 4, 5 and 7 changed (|delta| 9, 55 and 9); pixel 3 (alpha 8)
# and pixel 6 (green 8) sit exactly on the default tolerance and did not.
HAND_BASELINE = [(10, 20, 30, 255), (100, 150, 200, 255), (255, 255, 255, 255), (0, 0, 0, 255),
                 (100, 100, 100, 255), (100, 100, 100, 255), (100, 100, 100, 255), (100, 100, 100, 255)]
HAND_CAPTURE = [(10, 20, 30, 255), (104, 150, 196, 255), (255, 255, 255, 255), (0, 0, 0, 247),
                (109, 100, 100, 255), (50, 60, 70, 200), (100, 92, 100, 255), (100, 100, 91, 255)]
HAND_DIFF = [(6, 6, 6, 255), (47, 47, 47, 255), (85, 85, 85, 255), (0, 0, 0, 255),
             RED, RED, (31, 31, 31, 255), RED]


def solid(width, height, rgba=BASE):
    return Image(width, height, bytes(rgba) * (width * height))


def from_pixels(width, height, pixels):
    return Image(width, height, b"".join(bytes(pixel) for pixel in pixels))


def pixel_list(image):
    return [tuple(image.pixels[i:i + 4]) for i in range(0, len(image.pixels), 4)]


def put(image, index, rgba):
    """Copy of `image` with pixel `index` (row by row) replaced by `rgba`."""
    data = bytearray(image.pixels)
    data[index * 4:index * 4 + 4] = bytes(rgba)
    return Image(image.width, image.height, bytes(data))


def changed_capture(width, height, count):
    """A `solid` image whose first `count` pixels have red moved by 50 (far above any tolerance)."""
    far = bytes((BASE[0] + 50,) + BASE[1:])
    return Image(width, height, far * count + bytes(BASE) * (width * height - count))


class VisualCase(unittest.TestCase):
    visual = visual_module

    def compare(self, baseline, capture, **kwargs):
        return self.visual.compare(baseline, capture, **kwargs)

    def changed_pixels(self, baseline, capture, **kwargs):
        return self.compare(baseline, capture, **kwargs)["metrics"]["changed_pixels"]


class DefaultsTests(VisualCase):
    def test_default_values_are_fixed(self):
        self.assertEqual(self.visual.DEFAULT_MAX_CHANGED_RATIO, 0.001)
        self.assertEqual(self.visual.DEFAULT_PIXEL_TOLERANCE, 8)
        self.assertEqual(self.compare(solid(2, 2), solid(2, 2))["threshold"],
                         {"max_changed_ratio": 0.001, "pixel_tolerance": 8})

    def test_default_tolerance_is_applied(self):
        base = solid(10, 10)
        self.assertEqual(self.changed_pixels(base, put(base, 0, (108, 150, 200, 255))), 0)
        self.assertEqual(self.changed_pixels(base, put(base, 0, (109, 150, 200, 255))), 1)

    def test_default_ratio_is_applied(self):
        base = solid(40, 25)  # 1000 pixels: one changed pixel is exactly 0.001
        self.assertEqual(self.compare(base, changed_capture(40, 25, 1))["verdict"], "pass")
        self.assertEqual(self.compare(base, changed_capture(40, 25, 2))["verdict"], "fail")


class MetricsTests(VisualCase):
    # (channel, sign): alpha starts at 255, so it can only go down
    MOVES = [(0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1), (3, -1)]

    def test_identical_images_have_zero_metrics_and_pass(self):
        result = self.compare(solid(10, 10), solid(10, 10))
        self.assertEqual(set(result), {"verdict", "reason", "metrics", "threshold",
                                       "baseline_size", "capture_size"})
        self.assertEqual((result["verdict"], result["reason"]), ("pass", ""))
        self.assertEqual(result["metrics"], {"changed_pixels": 0, "total_pixels": 100,
                                             "changed_ratio": 0.0, "mean_abs_error": 0.0,
                                             "max_channel_delta": 0})
        self.assertIs(type(result["metrics"]["max_channel_delta"]), int)
        self.assertEqual((result["baseline_size"], result["capture_size"]), ([10, 10], [10, 10]))

    def test_pixel_changes_only_above_the_tolerance_in_any_channel(self):
        base = solid(10, 10)
        for channel, sign in self.MOVES:
            for delta, changed, ratio in ((8, 0, 0.0), (9, 1, 0.01)):
                with self.subTest(channel=channel, sign=sign, delta=delta):
                    pixel = list(BASE)
                    pixel[channel] += sign * delta
                    metrics = self.compare(base, put(base, 0, pixel))["metrics"]
                    self.assertEqual(metrics["changed_pixels"], changed)
                    self.assertAlmostEqual(metrics["changed_ratio"], ratio)
                    self.assertEqual(metrics["max_channel_delta"], delta)

    def test_custom_tolerance_edges(self):
        base = solid(10, 10)
        cases = [(0, (100, 150, 200, 255), 0), (0, (101, 150, 200, 255), 1),
                 (20, (120, 150, 200, 255), 0), (20, (121, 150, 200, 255), 1),
                 (255, (100, 150, 200, 0), 0), (254, (100, 150, 200, 0), 1)]
        for tolerance, pixel, changed in cases:
            with self.subTest(tolerance=tolerance, pixel=pixel):
                self.assertEqual(
                    self.changed_pixels(base, put(base, 0, pixel), pixel_tolerance=tolerance), changed)

    def test_changed_is_the_largest_channel_never_the_sum(self):
        base = solid(10, 10)
        on_the_edge = self.compare(base, put(base, 0, (108, 158, 208, 247)))["metrics"]
        self.assertEqual(on_the_edge["changed_pixels"], 0)
        self.assertEqual(on_the_edge["max_channel_delta"], 8)
        self.assertAlmostEqual(on_the_edge["mean_abs_error"], 0.08)  # 24 over 3 * 100: unchanged pixels count
        one_above = self.compare(base, put(base, 0, (109, 158, 208, 247)))["metrics"]
        self.assertEqual(one_above["changed_pixels"], 1)

    def test_mean_abs_error_and_max_channel_delta_worked_example(self):
        base = solid(2, 2)
        capture = put(put(put(base, 0, (110, 150, 200, 255)), 1, (100, 140, 203, 255)),
                      2, (100, 150, 200, 200))
        metrics = self.compare(base, capture)["metrics"]
        # RGB |delta| sum is 10 + (10 + 3) + 0 + 0 = 23 over 3 * 4 samples; alpha (55) is not in it
        self.assertEqual((metrics["changed_pixels"], metrics["total_pixels"]), (3, 4))
        self.assertAlmostEqual(metrics["changed_ratio"], 0.75)
        self.assertAlmostEqual(metrics["mean_abs_error"], 1.9166666667, places=9)
        self.assertEqual(metrics["max_channel_delta"], 55)


class VerdictTests(VisualCase):
    def test_verdict_on_the_ratio_edge(self):
        base = solid(10, 10)
        for count, ratio, verdict in ((24, 0.24, "pass"), (25, 0.25, "pass"), (26, 0.26, "fail")):
            with self.subTest(count=count):
                result = self.compare(base, changed_capture(10, 10, count), max_changed_ratio=0.25)
                self.assertEqual((result["verdict"], result["reason"]), (verdict, ""))
                self.assertAlmostEqual(result["metrics"]["changed_ratio"], ratio)
                self.assertEqual(result["threshold"], {"max_changed_ratio": 0.25, "pixel_tolerance": 8})

    def test_verdict_with_the_limit_at_zero_and_at_one(self):
        base = solid(10, 10)
        cases = [(0, 0, "pass"), (0.0, 0, "pass"), (0, 1, "fail"), (0.0, 1, "fail"), (0, 100, "fail"),
                 (1, 100, "pass"), (1, 1, "pass"), (1.0, 100, "pass")]
        for limit, count, verdict in cases:
            with self.subTest(limit=limit, count=count):
                result = self.compare(base, changed_capture(10, 10, count), max_changed_ratio=limit)
                self.assertEqual(result["verdict"], verdict)

    def test_different_sizes_are_incomparable(self):
        for one, other in (((10, 10), (10, 11)), ((10, 10), (11, 10)), ((10, 20), (20, 10))):
            with self.subTest(one=one, other=other):
                result = self.compare(solid(*one), solid(*other), max_changed_ratio=0.5,
                                      pixel_tolerance=20)
                self.assertEqual((result["verdict"], result["reason"]), ("incomparable", "size_mismatch"))
                self.assertIsNone(result["metrics"])
                self.assertEqual((result["baseline_size"], result["capture_size"]), (list(one), list(other)))
                self.assertEqual(result["threshold"], {"max_changed_ratio": 0.5, "pixel_tolerance": 20})
        for size in ((10, 20), (20, 10), (11, 10)):  # same size, same pixel count: comparable
            with self.subTest(same=size):
                result = self.compare(solid(*size), solid(*size))
                self.assertEqual((result["verdict"], result["reason"]), ("pass", ""))


class ValidationTests(VisualCase):
    def assertRefused(self, parameter, value):
        with self.assertRaises(self.visual.VisualError) as ctx:
            self.compare(solid(2, 2), solid(2, 2), **{parameter: value})
        self.assertIn(parameter, str(ctx.exception))
        self.assertNotIn("7391", str(ctx.exception))

    def assertAccepted(self, parameter, value):
        result = self.compare(solid(2, 2), solid(2, 2), **{parameter: value})
        self.assertEqual(result["threshold"][parameter], value)

    def test_visual_error_is_a_value_error(self):
        self.assertTrue(issubclass(self.visual.VisualError, ValueError))

    def test_max_changed_ratio_range_and_type(self):
        refused = [-0.001, 1.001, 7391.5, float("nan"), float("inf"), float("-inf"), True, False,
                   "0.5", None]
        accepted = [0, 0.0, 1e-9, 0.5, 0.999999, 1.0, 1]
        for value in refused:
            with self.subTest(refused=value):
                self.assertRefused("max_changed_ratio", value)
        for value in accepted:
            with self.subTest(accepted=value):
                self.assertAccepted("max_changed_ratio", value)

    def test_pixel_tolerance_range_and_type(self):
        refused = [-1, 256, 7391, 8.0, True, False, "8", None]
        accepted = [0, 1, 8, 100, 128, 254, 255]
        for value in refused:
            with self.subTest(refused=value):
                self.assertRefused("pixel_tolerance", value)
        for value in accepted:
            with self.subTest(accepted=value):
                self.assertAccepted("pixel_tolerance", value)

    def test_diff_image_checks_the_tolerance_like_compare(self):
        good = solid(2, 2)
        for tolerance in (-1, 256, True, 8.0):
            with self.subTest(refused=tolerance):
                with self.assertRaises(self.visual.VisualError) as ctx:
                    self.visual.diff_image(good, good, pixel_tolerance=tolerance)
                self.assertIn("pixel_tolerance", str(ctx.exception))
        for tolerance in (0, 8, 255):
            with self.subTest(accepted=tolerance):
                diff = self.visual.diff_image(good, good, pixel_tolerance=tolerance)
                self.assertEqual((diff.width, diff.height), (2, 2))

    def test_pixels_length_must_match_the_size(self):
        good = solid(2, 2)  # 16 bytes expected
        for wrong in (bytes(15), bytes(17), bytes(4), b""):
            bad = Image(2, 2, wrong)
            for baseline, capture in ((bad, good), (good, bad)):
                with self.subTest(length=len(wrong), bad_is_baseline=baseline is bad):
                    with self.assertRaises(self.visual.VisualError):
                        self.compare(baseline, capture)
            with self.subTest(diff_length=len(wrong)):
                with self.assertRaises(self.visual.VisualError):
                    self.visual.diff_image(bad, good)
        for size in ((1, 1), (2, 2), (3, 2)):
            with self.subTest(size=size):
                self.assertEqual(self.compare(solid(*size), solid(*size))["verdict"], "pass")

    def test_image_sides_must_be_ints_of_at_least_one(self):
        for bad in (Image(0, 0, b""), Image(-1, -1, b"\x00" * 4), Image(True, True, b"\x00" * 4)):
            for name in ("baseline", "capture"):
                pair = (bad, bad) if name == "baseline" else (solid(1, 1), bad)
                for call in (self.compare, self.visual.diff_image):
                    with self.subTest(sides=bad[:2], image=name, call=call.__name__):
                        with self.assertRaises(self.visual.VisualError) as ctx:
                            call(*pair)
                        self.assertIn(name, str(ctx.exception))
                        self.assertNotIn("-1", str(ctx.exception))
        near = Image(1, 1, b"\x00" * 4)
        self.assertEqual(self.compare(near, near)["verdict"], "pass")
        self.assertEqual(self.visual.diff_image(near, near), Image(1, 1, b"\x00\x00\x00\xff"))


class DiffImageTests(VisualCase):
    def setUp(self):
        self.baseline = from_pixels(4, 2, HAND_BASELINE)
        self.capture = from_pixels(4, 2, HAND_CAPTURE)

    def test_diff_pixels_worked_example(self):
        diff = self.visual.diff_image(self.baseline, self.capture)
        self.assertIsInstance(diff, Image)
        self.assertEqual((diff.width, diff.height), (4, 2))
        self.assertEqual(len(diff.pixels), 4 * 2 * 4)
        self.assertEqual(pixel_list(diff), HAND_DIFF)

    def test_diff_agrees_with_the_metric(self):
        diff = self.visual.diff_image(self.baseline, self.capture)
        self.assertEqual(self.changed_pixels(self.baseline, self.capture), 3)
        self.assertEqual(pixel_list(diff).count(RED), 3)

    def test_diff_respects_the_tolerance(self):
        base, capture = solid(1, 1, (100, 100, 100, 255)), solid(1, 1, (109, 100, 100, 255))
        # tolerance 9 and 0 leave grey: 102691 -> 102 -> 34 for the first, 100000 -> 100 -> 33 for the second
        cases = [(base, capture, 8, RED), (base, capture, 9, (34, 34, 34, 255)),
                 (base, base, 0, (33, 33, 33, 255))]
        for baseline, other, tolerance, expected in cases:
            with self.subTest(tolerance=tolerance):
                diff = self.visual.diff_image(baseline, other, pixel_tolerance=tolerance)
                self.assertEqual(pixel_list(diff), [expected])

    def test_diff_of_different_sizes_raises(self):
        for one, other in (((4, 2), (2, 4)), ((4, 2), (4, 3)), ((4, 2), (5, 2))):
            with self.subTest(one=one, other=other):
                with self.assertRaises(self.visual.VisualError):
                    self.visual.diff_image(solid(*one), solid(*other))


class DeterminismTests(VisualCase):
    def test_same_input_gives_same_verdict_metrics_and_diff_hash(self):
        baseline = from_pixels(4, 2, HAND_BASELINE)
        capture = from_pixels(4, 2, HAND_CAPTURE)
        runs = [(json.dumps(self.compare(baseline, capture), sort_keys=True),
                 png_module.pixels_sha256(self.visual.diff_image(baseline, capture)))
                for _ in range(2)]
        self.assertEqual(runs[0], runs[1])
        expected = hashlib.sha256(b"".join(bytes(pixel) for pixel in HAND_DIFF)).hexdigest()
        self.assertEqual(runs[0][1], expected)
        looser = png_module.pixels_sha256(self.visual.diff_image(baseline, capture, pixel_tolerance=9))
        self.assertNotEqual(looser, expected)  # the hash does follow the input


if __name__ == "__main__":
    unittest.main()
