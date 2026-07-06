import os
import struct
import sys
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent.screenshot import (  # noqa: E402
    Frame,
    MockScreenshot,
    downscale,
    encode_png,
    hamming,
    is_duplicate,
    phash,
)


PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _walk_png_chunks(data):
    """Yield (type, payload) for each PNG chunk after the signature. Verifies the
    per-chunk CRC32 while walking so a corrupt encode is caught."""
    assert data[:8] == PNG_SIG, "missing PNG signature"
    i = 8
    while i < len(data):
        (length,) = struct.unpack(">I", data[i:i + 4])
        ctype = data[i + 4:i + 8]
        payload = data[i + 8:i + 8 + length]
        (crc,) = struct.unpack(">I", data[i + 8 + length:i + 12 + length])
        assert crc == zlib.crc32(ctype + payload) & 0xFFFFFFFF, "bad CRC for %r" % ctype
        yield ctype, payload
        i += 12 + length


class TestMockScreenshot(unittest.TestCase):
    def test_grab_returns_frame_with_correct_pixel_length(self):
        f = MockScreenshot().grab()
        self.assertIsInstance(f, Frame)
        self.assertGreater(f.width, 0)
        self.assertGreater(f.height, 0)
        self.assertEqual(len(f.pixels), f.width * f.height * 3)

    def test_default_frame_is_small_for_fast_tests(self):
        f = MockScreenshot().grab()
        self.assertLessEqual(f.width, 128)
        self.assertLessEqual(f.height, 128)

    def test_custom_dimensions_respected(self):
        f = MockScreenshot(width=40, height=30).grab()
        self.assertEqual((f.width, f.height), (40, 30))
        self.assertEqual(len(f.pixels), 40 * 30 * 3)


class TestPhashDedup(unittest.TestCase):
    def test_phash_is_16_hex_chars(self):
        h = phash(MockScreenshot().grab())
        self.assertEqual(len(h), 16)
        int(h, 16)  # raises if not valid hex

    def test_identical_frames_same_phash_and_duplicate(self):
        a = MockScreenshot(seed=1).grab()
        b = MockScreenshot(seed=1).grab()
        self.assertEqual(phash(a), phash(b))
        self.assertEqual(hamming(phash(a), phash(b)), 0)
        self.assertTrue(is_duplicate(phash(a), phash(b)))

    def test_different_frames_differ_and_not_duplicate(self):
        a = MockScreenshot(seed=1, pattern="gradient").grab()
        b = MockScreenshot(seed=999, pattern="checker").grab()
        ha, hb = phash(a), phash(b)
        self.assertNotEqual(ha, hb)
        self.assertGreater(hamming(ha, hb), 5)
        self.assertFalse(is_duplicate(ha, hb))

    def test_hamming_known_values(self):
        self.assertEqual(hamming("0000000000000000", "0000000000000000"), 0)
        self.assertEqual(hamming("0000000000000000", "000000000000000f"), 4)
        self.assertEqual(hamming("0000000000000000", "ffffffffffffffff"), 64)

    def test_is_duplicate_threshold(self):
        base = "0000000000000000"
        # 5 bits set -> at threshold (<=5) -> duplicate
        self.assertTrue(is_duplicate(base, "000000000000001f"))
        # 6 bits set -> over default threshold -> not duplicate
        self.assertFalse(is_duplicate(base, "000000000000003f"))
        # explicit max_hamming honored
        self.assertTrue(is_duplicate(base, "000000000000003f", max_hamming=6))


class TestDownscale(unittest.TestCase):
    def test_reduces_max_edge_to_max_edge(self):
        f = MockScreenshot(width=100, height=50).grab()
        out = downscale(f, 20)
        self.assertEqual(max(out.width, out.height), 20)
        self.assertEqual(len(out.pixels), out.width * out.height * 3)

    def test_preserves_aspect_within_rounding(self):
        f = MockScreenshot(width=100, height=50).grab()  # 2:1
        out = downscale(f, 20)
        # 100->20 (scale 0.2), 50->10; aspect preserved
        self.assertEqual((out.width, out.height), (20, 10))

    def test_never_upscales_smaller_frame(self):
        f = MockScreenshot(width=16, height=12).grab()
        out = downscale(f, 100)
        self.assertEqual((out.width, out.height), (16, 12))
        self.assertEqual(out.pixels, f.pixels)

    def test_portrait_orientation(self):
        f = MockScreenshot(width=50, height=100).grab()  # taller than wide
        out = downscale(f, 20)
        self.assertEqual(max(out.width, out.height), 20)
        self.assertEqual((out.width, out.height), (10, 20))

    def test_pixel_length_always_consistent(self):
        for w, h, edge in [(64, 48, 32), (33, 17, 10), (7, 9, 4), (200, 200, 64)]:
            out = downscale(MockScreenshot(width=w, height=h).grab(), edge)
            self.assertEqual(len(out.pixels), out.width * out.height * 3,
                             msg="mismatch for %dx%d edge %d" % (w, h, edge))


class TestEncodePng(unittest.TestCase):
    def test_starts_with_png_signature(self):
        png = encode_png(MockScreenshot(width=8, height=6).grab())
        self.assertTrue(png.startswith(PNG_SIG))

    def test_contains_ihdr_idat_iend(self):
        png = encode_png(MockScreenshot(width=8, height=6).grab())
        types = [ctype for ctype, _ in _walk_png_chunks(png)]
        self.assertIn(b"IHDR", types)
        self.assertIn(b"IDAT", types)
        self.assertIn(b"IEND", types)
        # order: IHDR first, IEND last
        self.assertEqual(types[0], b"IHDR")
        self.assertEqual(types[-1], b"IEND")

    def test_ihdr_encodes_dimensions_and_format(self):
        f = MockScreenshot(width=8, height=6).grab()
        png = encode_png(f)
        ihdr = dict(_walk_png_chunks(png))[b"IHDR"]
        width, height, bit_depth, color_type = struct.unpack(">IIBB", ihdr[:10])
        self.assertEqual(width, 8)
        self.assertEqual(height, 6)
        self.assertEqual(bit_depth, 8)
        self.assertEqual(color_type, 2)  # truecolor RGB

    def test_idat_decompresses_to_filtered_scanlines(self):
        f = MockScreenshot(width=8, height=6).grab()
        png = encode_png(f)
        chunks = list(_walk_png_chunks(png))
        idat = b"".join(p for t, p in chunks if t == b"IDAT")
        raw = zlib.decompress(idat)
        # each scanline: 1 filter byte + width*3 pixel bytes; filter byte is 0
        stride = 1 + f.width * 3
        self.assertEqual(len(raw), stride * f.height)
        for row in range(f.height):
            self.assertEqual(raw[row * stride], 0, "filter byte must be 0")

    def test_roundtrip_pixels_recoverable(self):
        # Decode IDAT back (filter 0 = no filter) and confirm pixels match the frame.
        f = MockScreenshot(width=5, height=4, seed=7).grab()
        png = encode_png(f)
        idat = b"".join(p for t, p in _walk_png_chunks(png) if t == b"IDAT")
        raw = zlib.decompress(idat)
        stride = 1 + f.width * 3
        recovered = bytearray()
        for row in range(f.height):
            start = row * stride + 1  # skip filter byte
            recovered += raw[start:start + f.width * 3]
        self.assertEqual(bytes(recovered), f.pixels)


if __name__ == "__main__":
    unittest.main()
