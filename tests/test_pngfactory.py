"""The PNG test factory against hand-computed literals, and a real engine capture.

`pngfactory.py` builds the PNGs with the standard library and applies each filter for
real; `FactoryOracleTests` pins the factory to hand-computed literals, so a factory bug
cannot be mistaken for a decoder bug. `CaptureFixtureTests` checks that the fixture is
the engine's own PNG, byte for byte. Nothing here imports `ue_agent_qa.core.png`.
"""
import hashlib
import os
import struct
import unittest
import zlib

import pngfactory
from pngfactory import make_png, raw_filter_bytes, raw_stream, read_chunks

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
CAPTURE = os.path.join(FIXTURES, "engine_capture.png")
CAPTURE_SHA256 = "b558650e5573e46cb755eb8d551c4796c61e1b0cec9e83a326347a14724d08d5"
CAPTURE_WIDTH, CAPTURE_HEIGHT = 2331, 947

# Two RGBA pixels per row, two rows, and the same image as RGB. The filtered rows are
# worked out by hand from the PNG specification (x - predictor, modulo 256), not by code.
TINY_RGBA = bytes([10, 20, 30, 255, 13, 18, 35, 255, 11, 25, 29, 250, 20, 30, 33, 251])
TINY_RGBA_FILTERED = {
    0: ([10, 20, 30, 255, 13, 18, 35, 255], [11, 25, 29, 250, 20, 30, 33, 251]),
    1: ([10, 20, 30, 255, 3, 254, 5, 0], [11, 25, 29, 250, 9, 5, 4, 1]),
    2: ([10, 20, 30, 255, 13, 18, 35, 255], [1, 5, 255, 251, 7, 12, 254, 252]),
    3: ([10, 20, 30, 255, 8, 8, 20, 128], [6, 15, 14, 123, 8, 9, 1, 255]),
    4: ([10, 20, 30, 255, 3, 254, 5, 0], [1, 5, 255, 251, 7, 5, 254, 1]),
}
TINY_RGB = bytes([10, 20, 30, 13, 18, 35, 11, 25, 29, 20, 30, 33])
TINY_RGB_FILTERED = {
    0: ([10, 20, 30, 13, 18, 35], [11, 25, 29, 20, 30, 33]),
    1: ([10, 20, 30, 3, 254, 5], [11, 25, 29, 9, 5, 4]),
    2: ([10, 20, 30, 13, 18, 35], [1, 5, 255, 7, 12, 254]),
    3: ([10, 20, 30, 8, 8, 20], [6, 15, 14, 8, 9, 1]),
    4: ([10, 20, 30, 3, 254, 5], [1, 5, 255, 7, 5, 254]),
}


class FactoryOracleTests(unittest.TestCase):
    """The factory against literals: independent of the code under test."""

    def test_factory_applies_each_filter_to_rgba_rows(self):
        for ftype, (row0, row1) in TINY_RGBA_FILTERED.items():
            with self.subTest(filter=ftype):
                data = make_png(2, 2, 6, ftype, TINY_RGBA)
                expected = bytes([ftype] + row0 + [ftype] + row1)
                self.assertEqual(raw_stream(data), expected)
                self.assertEqual(raw_filter_bytes(data), bytes([ftype, ftype]))

    def test_factory_applies_each_filter_to_rgb_rows(self):
        for ftype, (row0, row1) in TINY_RGB_FILTERED.items():
            with self.subTest(filter=ftype):
                data = make_png(2, 2, 2, ftype, TINY_RGB)
                expected = bytes([ftype] + row0 + [ftype] + row1)
                self.assertEqual(raw_stream(data), expected)

    def test_factory_cycles_a_filter_sequence_by_row(self):
        data = make_png(5, 7, 6, [0, 1, 2, 3, 4])
        self.assertEqual(raw_filter_bytes(data), bytes([0, 1, 2, 3, 4, 0, 1]))

    def test_factory_splits_the_zlib_stream_in_exactly_n_idat_chunks(self):
        one = [d for t, d in read_chunks(make_png(40, 30, 6, 4)) if t == b"IDAT"]
        seven = [d for t, d in read_chunks(make_png(40, 30, 6, 4, idat_chunks=7)) if t == b"IDAT"]
        self.assertEqual(len(one), 1)
        self.assertEqual(len(seven), 7)
        self.assertEqual(b"".join(seven), one[0])


    def test_factory_forges_ihdr_palette_filter_byte_and_crc(self):
        def ihdr(data):
            return struct.unpack(">IIBBBBB", read_chunks(data)[0][1])

        sixteen = make_png(4, 4, 6, ihdr_overrides={"bit_depth": 16})
        self.assertEqual(ihdr(sixteen), (4, 4, 16, 6, 0, 0, 0))
        self.assertEqual(len(raw_stream(sixteen)), 4 * (1 + 4 * 4 * 2))
        self.assertEqual(ihdr(make_png(4, 4, 6, ihdr_overrides={"interlace": 1}))[6], 1)
        forged = make_png(1, 1, ihdr_overrides={"width": 8193, "height": 8192})
        self.assertEqual(ihdr(forged)[:2], (8193, 8192))
        self.assertTrue(len(forged) < 100)
        for color_type in (0, 2, 3, 4, 6):
            self.assertEqual(ihdr(make_png(4, 4, color_type))[3], color_type)
        self.assertIn(b"PLTE", [t for t, _ in read_chunks(make_png(4, 4, 3))])
        self.assertEqual(raw_filter_bytes(make_png(4, 4, 6, 5)), bytes([5]) * 4)
        self.assertEqual(len(read_chunks(make_png(8, 8, 6, idat_chunks=3))), 5)
        for corrupted, chunk_name in ((True, "IDAT"), ("IHDR", "IHDR"), ("IDAT-last", "IDAT")):
            with self.assertRaises(ValueError) as ctx:
                read_chunks(make_png(8, 8, 6, idat_chunks=3, corrupt_crc=corrupted))
            self.assertIn("bad CRC", str(ctx.exception))
            self.assertIn(chunk_name, str(ctx.exception))
        stream_png = pngfactory.png_with_idat(4, 4, zlib.compress(bytes(68), 6))
        self.assertEqual([t for t, _ in read_chunks(stream_png)], [b"IHDR", b"IDAT", b"IEND"])
        self.assertEqual(len(raw_stream(stream_png)), 68)

    def test_factory_layout_matches_the_truncation_cuts(self):
        data = make_png(8, 8, 6)
        (idat_length,) = struct.unpack(">I", data[33:37])
        self.assertEqual(data[8:12], struct.pack(">I", 13))
        self.assertEqual(data[37:41], b"IDAT")
        self.assertTrue(idat_length > 12)
        self.assertEqual(len(data), 33 + 12 + idat_length + 12)


class CaptureFixtureTests(unittest.TestCase):
    """The fixture is the engine's own capture, byte for byte, and fits the premise."""

    def read_fixture(self):
        with open(CAPTURE, "rb") as handle:
            return handle.read()

    def test_fixture_is_the_engine_capture_by_sha256(self):
        self.assertEqual(hashlib.sha256(self.read_fixture()).hexdigest(), CAPTURE_SHA256)

    def test_fixture_header_is_2331x947_rgba8_without_interlace(self):
        ihdr = read_chunks(self.read_fixture())[0]
        self.assertEqual(ihdr[0], b"IHDR")
        self.assertEqual(struct.unpack(">IIBBBBB", ihdr[1]),
                         (CAPTURE_WIDTH, CAPTURE_HEIGHT, 8, 6, 0, 0, 0))

    def test_fixture_rows_use_only_the_five_png_filters(self):
        filters = raw_filter_bytes(self.read_fixture())
        self.assertEqual(len(filters), CAPTURE_HEIGHT)
        self.assertEqual(set(filters) - {0, 1, 2, 3, 4}, set())


if __name__ == "__main__":
    unittest.main()
