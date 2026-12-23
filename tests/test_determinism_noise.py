"""L1 acceptance: capture noise below the pixel tolerance keeps two runs of an unchanged scene equal.

Driven through the public seams only: `visual.compare` gives the verdict of each capture against the baseline,
`manifest.result_digest` the digest of that verdict and `manifest.determinism_entry` the `equal` flag between two runs.

The images are synthetic, 64x64, built here from `random.Random` with a fixed seed: no clock, no editor, no network.
The noise copies what an editor capture does between two shots of a still scene: one level up or down on the three
colour channels of roughly 30% of the pixels, below the default tolerance of 8, so the fine metric (`mean_abs_error`)
moves from run to run while no pixel counts as changed. The default thresholds apply: tolerance 8, limit 0.001, so a
`pass` admits up to 4 changed pixels in 4096.
"""
import random
import unittest

from ue_agent_qa.core import manifest
from ue_agent_qa.core import png as png_module
from ue_agent_qa.core import visual

Image = png_module.Image
SIDE = 64
TOTAL = SIDE * SIDE
PREVIOUS_RUN = "20261223T120000Z"


def baseline_image():
    """Colour channels drawn from 10..245, so a shift of one level or of 128 never saturates."""
    rng = random.Random(2026)
    data = bytearray()
    for _ in range(TOTAL):
        data += bytes((rng.randint(10, 245), rng.randint(10, 245), rng.randint(10, 245), 255))
    return Image(SIDE, SIDE, bytes(data))


def with_noise(image, count, seed):
    """Copy of `image` with one level more or less on R, G and B of `count` pixels drawn by `seed`."""
    rng = random.Random(seed)
    data = bytearray(image.pixels)
    for index in rng.sample(range(TOTAL), count):
        for channel in range(3):
            data[index * 4 + channel] += rng.choice((-1, 1))
    return Image(SIDE, SIDE, bytes(data))


def shifted(image, indices):
    """Copy of `image` where R, G and B of the listed pixels become (v + 128) % 256: far above any tolerance."""
    data = bytearray(image.pixels)
    for index in indices:
        for channel in range(3):
            data[index * 4 + channel] = (data[index * 4 + channel] + 128) % 256
    return Image(SIDE, SIDE, bytes(data))


def block(left, top, size):
    """Pixel indices (row by row) of a square block."""
    return [y * SIDE + x for y in range(top, top + size) for x in range(left, left + size)]


def differing(first, second):
    """How many pixels differ in any channel, however little."""
    return sum(first.pixels[i:i + 4] != second.pixels[i:i + 4] for i in range(0, len(first.pixels), 4))


class DeterminismNoiseTest(unittest.TestCase):
    def setUp(self):
        self.baseline = baseline_image()
        self.noisy_30 = with_noise(self.baseline, round(0.30 * TOTAL), seed=1)
        self.noisy_31 = with_noise(self.baseline, round(0.31 * TOTAL), seed=2)

    def verdict(self, capture):
        return visual.compare(self.baseline, capture)

    def digest(self, capture):
        return manifest.result_digest(self.verdict(capture))

    def equal(self, previous_capture, capture):
        return manifest.determinism_entry(PREVIOUS_RUN, self.digest(previous_capture), self.digest(capture))["equal"]

    def test_one_level_noise_on_30_percent_keeps_equal_true(self):
        first, second = self.verdict(self.noisy_30), self.verdict(self.noisy_31)
        # The defect is reproduced first: 30% and 31% of the pixels moved by one level, so the fine metric of the
        # two captures differs although no pixel is above the tolerance.
        self.assertEqual((differing(self.baseline, self.noisy_30), differing(self.baseline, self.noisy_31)), (1229, 1270))
        self.assertNotEqual(first["metrics"]["mean_abs_error"], second["metrics"]["mean_abs_error"])
        for result in (first, second):
            self.assertEqual((result["verdict"], result["reason"], result["metrics"]["changed_pixels"],
                              result["metrics"]["max_channel_delta"]), ("pass", "", 0, 1))
        self.assertEqual(manifest.result_digest(first), manifest.result_digest(second))
        self.assertIs(self.equal(self.noisy_30, self.noisy_31), True)

    def test_real_scene_change_gives_equal_false(self):
        moved = shifted(self.noisy_30, block(24, 24, 16))
        still, changed = self.verdict(self.noisy_30), self.verdict(moved)
        self.assertEqual((still["verdict"], still["metrics"]["changed_pixels"]), ("pass", 0))
        self.assertEqual((changed["verdict"], changed["metrics"]["changed_pixels"]), ("fail", 256))
        self.assertIs(self.equal(self.noisy_30, moved), False)

    def test_small_change_that_still_passes_gives_equal_false(self):
        # Known limit: two pixels of 4096 (below 0.1%) keep the verdict at `pass`, yet the count moves from 0 to 2.
        small = shifted(self.noisy_30, [100, 2000])
        before, after = self.verdict(self.noisy_30), self.verdict(small)
        self.assertEqual((before["verdict"], before["metrics"]["changed_pixels"]), ("pass", 0))
        self.assertEqual((after["verdict"], after["metrics"]["changed_pixels"]), ("pass", 2))
        self.assertIs(self.equal(self.noisy_30, small), False)

    def test_pixel_crossing_the_tolerance_flips_equal(self):
        # Known limit: the same pixel at a delta of 8 in one capture and 9 in the other is on the two sides of the cut.
        def capture(delta):
            data = bytearray(self.baseline.pixels)
            data[777 * 4] += delta
            return Image(SIDE, SIDE, bytes(data))
        at_tolerance, above = capture(8), capture(9)
        low, high = self.verdict(at_tolerance), self.verdict(above)
        self.assertEqual((low["verdict"], low["metrics"]["changed_pixels"], low["metrics"]["max_channel_delta"]),
                         ("pass", 0, 8))
        self.assertEqual((high["verdict"], high["metrics"]["changed_pixels"], high["metrics"]["max_channel_delta"]),
                         ("pass", 1, 9))
        self.assertIs(self.equal(at_tolerance, above), False)


if __name__ == "__main__":
    unittest.main()
