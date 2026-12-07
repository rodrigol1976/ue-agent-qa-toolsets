"""L1 acceptance: PNG decode and encode, standard library only (zlib, struct, hashlib, typing).

Fixed contract (`ue_agent_qa.core.png`):
  - `PngError` subclasses `ValueError`. Its message is English and names the cause
    with one of: `palette`, `16-bit`, `grayscale`, `interlaced`, `CRC`, `too large`,
    `signature`, `truncated`, `filter`, `below 1`, `inflates past`, `critical` (the
    test checks the word, not the sentence);
  - `decode_png(data: bytes) -> Image`, `Image` a NamedTuple `(width, height, pixels)`;
    `pixels` is RGBA8, row by row, `width*height*4` bytes; RGB (colour type 2) comes
    out expanded with alpha 255; 8-bit depth, colour types 2 and 6, no interlace;
  - `encode_png(width, height, pixels) -> bytes`: RGBA8, filter 0 on every row, zlib
    level 6; `len(pixels) != width*height*4` raises `PngError`;
  - `check_dimensions(width, height) -> None`: raises `PngError` if a side is < 1 or
    > 16384, or if `width*height*4` is above 268,435,456 bytes (256 MiB); `decode_png`
    calls it right after the IHDR, before inflating, so the cap is proved here with a
    forged IHDR and a tiny IDAT, never with a big image;
  - `pixels_sha256(image) -> str`: hex sha256 of `pixels` (the PNG bytes are not hashed:
    zlib output changes between versions).

`pngfactory.py` builds the PNGs with the standard library and applies each filter for
real; `test_pngfactory.py` pins it to hand-computed literals, so a factory bug cannot
be mistaken for a decoder bug.
Positives and near-miss negatives in equal number.
"""
import hashlib
import os
import struct
import tracemalloc
import unittest
import zlib

import pngfactory
from pngfactory import make_png, raw_filter_bytes, raw_stream, read_chunks, rgb_to_rgba
from ue_agent_qa.core import png as png_module

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
CAPTURE = os.path.join(FIXTURES, "engine_capture.png")
CAPTURE_WIDTH, CAPTURE_HEIGHT = 2331, 947

# (width, height) that check_dimensions accepts / refuses. 268,435,456 = 8192*8192*4.
DIMENSIONS_OK = [(1, 1), (16384, 1), (1, 16384), (8192, 8192), (16384, 4096), (8193, 8191)]
DIMENSIONS_TOO_LARGE = [(16385, 1), (1, 16385), (8193, 8192), (16384, 4097)]
DIMENSIONS_NONPOSITIVE = [(0, 1), (1, 0)]


class PngCase(unittest.TestCase):
    png = png_module

    def assertDecodes(self, data, width, height, pixels):
        self.assertEqual(self.png.decode_png(data), (width, height, pixels))

    def assertRefused(self, data, word=None):
        with self.assertRaises(self.png.PngError) as ctx:
            self.png.decode_png(data)
        if word is not None:
            self.assertIn(word.lower(), str(ctx.exception).lower())


class RoundTripTests(PngCase):
    def test_png_error_is_a_value_error(self):
        self.assertTrue(issubclass(self.png.PngError, ValueError))

    def test_round_trip_of_a_single_pixel(self):
        pixels = bytes([1, 2, 3, 4])
        self.assertDecodes(self.png.encode_png(1, 1, pixels), 1, 1, pixels)

    def test_round_trip_of_13x7_with_varying_alpha(self):
        pixels = pngfactory.default_pixels(13, 7, 4)
        self.assertDecodes(self.png.encode_png(13, 7, pixels), 13, 7, pixels)

    def test_image_is_a_named_tuple_of_width_height_pixels(self):
        image = self.png.decode_png(make_png(3, 2))
        self.assertEqual(image._fields, ("width", "height", "pixels"))
        self.assertEqual((image.width, image.height), (3, 2))
        self.assertEqual(image.pixels, pngfactory.default_pixels(3, 2, 4))

    def test_encoded_file_is_filter_0_zlib_level_6_and_well_formed(self):
        pixels = pngfactory.default_pixels(13, 7, 4)
        data = self.png.encode_png(13, 7, pixels)
        try:
            chunks = read_chunks(data)
        except ValueError as exc:
            self.fail("encoder output is not a well-formed PNG: %s" % exc)
        types = [t for t, _ in chunks]
        self.assertEqual(types[0], b"IHDR")
        self.assertEqual(types[-1], b"IEND")
        self.assertTrue(len(types) > 2 and set(types[1:-1]) == {b"IDAT"})
        self.assertEqual(struct.unpack(">IIBBBBB", chunks[0][1]), (13, 7, 8, 6, 0, 0, 0))
        self.assertEqual(raw_filter_bytes(data), bytes(7))
        stride = 13 * 4
        rows = [b"\x00" + pixels[y * stride:(y + 1) * stride] for y in range(7)]
        self.assertEqual(raw_stream(data), b"".join(rows))
        # zlib header of level 6 (the default) is 78 9C; levels 1 and 9 differ
        self.assertEqual(b"".join(d for t, d in chunks if t == b"IDAT")[:2], b"\x78\x9c")

    def test_encode_checks_the_size_of_pixels(self):
        self.assertTrue(self.png.encode_png(2, 2, bytes(16)).startswith(pngfactory.SIGNATURE))
        self.assertTrue(self.png.encode_png(3, 1, bytes(12)).startswith(pngfactory.SIGNATURE))
        with self.assertRaises(self.png.PngError):
            self.png.encode_png(2, 2, bytes(15))
        with self.assertRaises(self.png.PngError):
            self.png.encode_png(2, 2, bytes(17))

    def test_encode_checks_the_sides(self):
        # pixels has the size the sides ask for, so only the side check can refuse
        with self.assertRaises(self.png.PngError) as ctx:
            self.png.encode_png(16385, 1, bytes(16385 * 4))
        self.assertIn("too large", str(ctx.exception))
        for width, height in ((0, 0), (0, 5), (5, 0)):
            with self.subTest(size=(width, height)):
                with self.assertRaises(self.png.PngError) as ctx:
                    self.png.encode_png(width, height, b"")
                self.assertIn("below 1", str(ctx.exception))


class FilterTests(PngCase):
    def test_each_filter_in_rgba_decodes_to_the_source_pixels(self):
        source = pngfactory.default_pixels(9, 6, 4)
        for ftype in range(5):
            with self.subTest(filter=ftype):
                data = make_png(9, 6, 6, ftype)
                self.assertEqual(raw_filter_bytes(data), bytes([ftype]) * 6)
                self.assertDecodes(data, 9, 6, source)

    def test_each_filter_in_rgb_decodes_with_alpha_255_inserted(self):
        source = pngfactory.default_pixels(9, 6, 3)
        for ftype in range(5):
            with self.subTest(filter=ftype):
                data = make_png(9, 6, 2, ftype)
                self.assertEqual(raw_filter_bytes(data), bytes([ftype]) * 6)
                self.assertDecodes(data, 9, 6, rgb_to_rgba(source))

    def test_filters_changing_from_row_to_row(self):
        data = make_png(11, 10, 6, [0, 1, 2, 3, 4])
        self.assertEqual(raw_filter_bytes(data), bytes([0, 1, 2, 3, 4] * 2))
        self.assertDecodes(data, 11, 10, pngfactory.default_pixels(11, 10, 4))
        data = make_png(11, 10, 2, [4, 3, 2, 1, 0])
        self.assertEqual(raw_filter_bytes(data), bytes([4, 3, 2, 1, 0] * 2))
        self.assertDecodes(data, 11, 10, rgb_to_rgba(pngfactory.default_pixels(11, 10, 3)))

    def test_seven_idat_chunks_decode_like_one(self):
        source = pngfactory.default_pixels(40, 30, 4)
        one = make_png(40, 30, 6, 4, idat_chunks=1)
        seven = make_png(40, 30, 6, 4, idat_chunks=7)
        self.assertEqual(len([t for t, _ in read_chunks(seven) if t == b"IDAT"]), 7)
        self.assertDecodes(one, 40, 30, source)
        self.assertDecodes(seven, 40, 30, source)

    def test_paeth_ties_go_to_a_then_b(self):
        # by hand, row 1 pixel 1 (a left, b above, c upper left; p = a + b - c):
        # channel 0: c=1, b=0, a=3, p=2, pa=1, pb=2, pc=1, the tie pa=pc gives a: 10+3=13;
        # channel 1: c=1, b=3, a=0, p=2, pa=2, pb=1, pc=1, the tie pb=pc gives b: 20+3=23;
        # channel 2 is all zeros: 30+0=30. Row 1 pixel 0 uses b only: 2+1=3, 255+1=0, 0+0=0
        raw = bytes([0, 1, 1, 0, 0, 3, 0, 4, 2, 255, 0, 10, 20, 30])
        data = pngfactory.png_with_idat(2, 2, zlib.compress(raw, 6), color_type=2)
        self.assertDecodes(data, 2, 2, bytes([1, 1, 0, 255, 0, 3, 0, 255,
                                              3, 0, 0, 255, 13, 23, 30, 255]))


class RefusalTests(PngCase):
    """Each refusal pairs a near miss that decodes with the file that must not."""

    def good(self, width=4, height=4, color_type=6, **kwargs):
        return make_png(width, height, color_type, **kwargs)

    def test_palette_is_refused(self):
        self.assertDecodes(self.good(color_type=2), 4, 4,
                           rgb_to_rgba(pngfactory.default_pixels(4, 4, 3)))
        self.assertRefused(make_png(4, 4, 3), "palette")

    def test_sixteen_bit_is_refused(self):
        for color_type in (2, 6):
            with self.subTest(color_type=color_type):
                self.assertRefused(make_png(4, 4, color_type, ihdr_overrides={"bit_depth": 16}),
                                   "16-bit")
        self.assertEqual(self.png.decode_png(self.good()).width, 4)

    def test_grayscale_is_refused(self):
        for color_type in (0, 4):
            with self.subTest(color_type=color_type):
                self.assertRefused(make_png(4, 4, color_type), "grayscale")
        self.assertEqual(self.png.decode_png(self.good(color_type=2)).height, 4)

    def test_interlaced_is_refused(self):
        for color_type in (2, 6):
            with self.subTest(color_type=color_type):
                self.assertRefused(make_png(4, 4, color_type, ihdr_overrides={"interlace": 1}),
                                   "interlaced")
        self.assertEqual(self.png.decode_png(self.good()).width, 4)

    def test_wrong_crc_is_refused_in_any_chunk(self):
        self.assertEqual(self.png.decode_png(make_png(8, 8, 6, idat_chunks=3)).width, 8)
        for corrupted in (True, "IHDR", "IDAT-last"):
            with self.subTest(corrupted=corrupted):
                self.assertRefused(make_png(8, 8, 6, idat_chunks=3, corrupt_crc=corrupted), "CRC")

    def test_wrong_signature_is_refused(self):
        data = self.good()
        self.assertEqual(self.png.decode_png(data).width, 4)
        self.assertRefused(bytes([data[0] ^ 0xFF]) + data[1:], "signature")
        self.assertRefused(data[:7] + b"\x0b" + data[8:], "signature")

    def test_empty_input_is_refused(self):
        self.assertRefused(b"", "signature")

    def test_truncated_file_is_refused(self):
        data = make_png(8, 8, 6)
        self.assertEqual(self.png.decode_png(data).width, 8)
        # 8 signature + 25 IHDR bytes, then the first IDAT starts at 33 (data at 41)
        for label, cut in (("inside the IDAT data", data[:44]),
                           ("near the end of the IDAT", data[:-20]),
                           ("inside a chunk header", data[:36])):
            with self.subTest(cut=label):
                self.assertRefused(cut, "truncated")

    def test_filter_byte_above_4_is_refused(self):
        self.assertDecodes(self.good(filter_type=4), 4, 4, pngfactory.default_pixels(4, 4, 4))
        for ftype in (5, 6, 255):
            with self.subTest(filter=ftype):
                self.assertRefused(make_png(4, 4, 6, ftype), "filter")

    def test_side_above_16384_is_refused_before_inflating(self):
        # the IDAT holds one pixel: only the IHDR can say that the image is too large
        self.assertEqual(self.png.decode_png(make_png(16384, 1)).width, 16384)
        for overrides in ({"width": 16385}, {"height": 16385}):
            with self.subTest(overrides=overrides):
                self.assertRefused(make_png(1, 1, ihdr_overrides=overrides), "too large")

    def test_raw_image_above_256_mib_is_refused_with_a_tiny_idat(self):
        # 8193x8192 RGBA is 268,435,456 + 32,768 bytes; nothing that big is allocated here
        for overrides in ({"width": 8193, "height": 8192}, {"width": 16384, "height": 4097}):
            with self.subTest(overrides=overrides):
                data = make_png(1, 1, ihdr_overrides=overrides)
                self.assertTrue(len(data) < 100)
                self.assertRefused(data, "too large")

    def test_stream_that_inflates_past_the_expected_size_is_refused(self):
        exact = png_with_stream(4, 4, bytes(4 * (1 + 4 * 4)))
        self.assertDecodes(exact, 4, 4, bytes(4 * 4 * 4))
        self.assertRefused(png_with_stream(4, 4, bytes(4 * (1 + 4 * 4) + 1)), "inflates past")
        bomb = zlib.compressobj(6)
        parts = [bomb.compress(bytes(1 << 20)) for _ in range(16)] + [bomb.flush()]
        data = pngfactory.png_with_idat(4, 4, b"".join(parts))
        # 16 MiB once inflated: the inflate limit keeps the decoder far below 1 MiB
        tracemalloc.start()
        try:
            self.assertRefused(data, "inflates past")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 1 << 20)

    def test_zlib_stream_that_ends_short_or_never_ends_is_refused(self):
        raw = bytes(4 * (1 + 4 * 4))
        self.assertDecodes(png_with_stream(4, 4, raw), 4, 4, bytes(4 * 4 * 4))
        # a whole stream one byte short; the stream end cut off; a stored stream cut midway
        self.assertRefused(png_with_stream(4, 4, raw[:-1]), "truncated")
        self.assertRefused(pngfactory.png_with_idat(4, 4, zlib.compress(raw, 6)[:-4]), "truncated")
        self.assertRefused(pngfactory.png_with_idat(4, 4, zlib.compress(raw, 0)[:40]), "truncated")

    def test_unknown_critical_chunk_is_refused(self):
        # the first letter of the type marks a chunk ancillary (lower case) or critical
        pixels = pngfactory.default_pixels(4, 4, 4)
        self.assertDecodes(with_chunk(self.good(), b"abCD"), 4, 4, pixels)
        self.assertRefused(with_chunk(self.good(), b"ABCD"), "critical")

    def test_repeated_ihdr_is_refused(self):
        data, pixels = self.good(), pngfactory.default_pixels(4, 4, 4)
        ihdr = data[16:29]  # the 13 data bytes of the first IHDR
        self.assertDecodes(with_chunk(data, b"iHDR", ihdr), 4, 4, pixels)
        self.assertRefused(with_chunk(data, b"IHDR", ihdr), "critical")


def png_with_stream(width, height, stream):
    return pngfactory.png_with_idat(width, height, zlib.compress(stream, 6))


def with_chunk(data, chunk_type, payload=b""):
    """``data`` with one more chunk, CRC valid, right after the IHDR (it ends at byte 33)."""
    chunk = struct.pack(">I", len(payload)) + chunk_type + payload
    return data[:33] + chunk + struct.pack(">I", zlib.crc32(chunk_type + payload)) + data[33:]


class DimensionTests(PngCase):
    def test_sizes_within_the_limits_pass(self):
        for width, height in DIMENSIONS_OK:
            with self.subTest(size=(width, height)):
                self.assertIsNone(self.png.check_dimensions(width, height))

    def test_sizes_beyond_the_limits_are_too_large(self):
        for width, height in DIMENSIONS_TOO_LARGE:
            with self.subTest(size=(width, height)):
                with self.assertRaises(self.png.PngError) as ctx:
                    self.png.check_dimensions(width, height)
                self.assertIn("too large", str(ctx.exception).lower())

    def test_sides_below_one_are_refused(self):
        for width, height in DIMENSIONS_NONPOSITIVE:
            with self.subTest(size=(width, height)):
                with self.assertRaises(self.png.PngError) as ctx:
                    self.png.check_dimensions(width, height)
                self.assertIn("below 1", str(ctx.exception).lower())
        self.assertIsNone(self.png.check_dimensions(1, 1))

    def test_a_real_png_with_a_side_at_the_limit_decodes(self):
        wide = self.png.decode_png(make_png(16384, 1))
        self.assertEqual((wide.width, wide.height), (16384, 1))
        self.assertEqual(wide.pixels, pngfactory.default_pixels(16384, 1, 4))
        tall = self.png.decode_png(make_png(1, 16384))
        self.assertEqual((tall.width, tall.height), (1, 16384))
        self.assertEqual(tall.pixels, pngfactory.default_pixels(1, 16384, 4))


class PixelsDigestTests(PngCase):
    def test_pixels_sha256_is_the_hex_sha256_of_the_pixels(self):
        image = self.png.decode_png(make_png(5, 3))
        expected = hashlib.sha256(pngfactory.default_pixels(5, 3, 4)).hexdigest()
        self.assertEqual(self.png.pixels_sha256(image), expected)

    def test_one_changed_pixel_byte_changes_the_digest(self):
        source = pngfactory.default_pixels(5, 3, 4)
        changed = bytes([source[0] ^ 1]) + source[1:]
        before = self.png.pixels_sha256(self.png.decode_png(make_png(5, 3, pixels=source)))
        after = self.png.pixels_sha256(self.png.decode_png(make_png(5, 3, pixels=changed)))
        self.assertNotEqual(before, after)


class RealCaptureTests(PngCase):
    """The engine's own PNG: premise "png.py decodes what the engine writes"."""

    def read_fixture(self):
        with open(CAPTURE, "rb") as handle:
            return handle.read()

    def test_real_capture_decodes_to_opaque_rgba8(self):
        image = self.png.decode_png(self.read_fixture())
        self.assertEqual((image.width, image.height), (CAPTURE_WIDTH, CAPTURE_HEIGHT))
        self.assertEqual(len(image.pixels), CAPTURE_WIDTH * CAPTURE_HEIGHT * 4)
        # the native tool forces alpha to opaque: all 2331*947 alpha bytes are 255
        self.assertEqual(image.pixels[3::4].count(255), CAPTURE_WIDTH * CAPTURE_HEIGHT)

    def test_pixels_sha256_of_the_real_capture_is_the_same_in_two_decodes(self):
        data = self.read_fixture()
        first = self.png.decode_png(data)
        second = self.png.decode_png(data)
        digest = self.png.pixels_sha256(first)
        self.assertEqual(digest, self.png.pixels_sha256(second))
        self.assertEqual(digest, hashlib.sha256(first.pixels).hexdigest())
        self.assertEqual(len(digest), 64)


if __name__ == "__main__":
    unittest.main()
