"""The screenshot self-test logic (agent.screenshot.run_selftest) — exercised with the
MockScreenshot backend so it has coverage on every OS. On a real Windows runner the same
function drives the actual WindowsScreenshot grab (see .github/workflows/test-windows.yml)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent import screenshot as ss  # noqa: E402


class TestSelftest(unittest.TestCase):
    def setUp(self):
        fd, self.png = tempfile.mkstemp(suffix=".png")
        os.close(fd)

    def tearDown(self):
        if os.path.exists(self.png):
            os.unlink(self.png)

    def test_selftest_with_mock_produces_valid_png(self):
        rep = ss.run_selftest(self.png, backend=ss.MockScreenshot(width=200, height=120))
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["backend"], "MockScreenshot")
        self.assertEqual(rep["grabbed"], "200x120")
        self.assertIn("grab_ms", rep)
        self.assertIn("process_ms", rep)
        self.assertGreater(rep["png_bytes"], 8)
        # a real PNG landed on disk with the signature
        with open(self.png, "rb") as fh:
            self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")

    def test_selftest_downscales_large_frame(self):
        rep = ss.run_selftest(self.png, max_edge=64,
                              backend=ss.MockScreenshot(width=640, height=400))
        self.assertTrue(rep["ok"], rep)
        w, h = (int(x) for x in rep["encoded"].split("x"))
        self.assertLessEqual(max(w, h), 64)

    def test_selftest_reports_none_grab_without_raising(self):
        class _NullBackend:
            def grab(self):
                return None
        rep = ss.run_selftest(self.png, backend=_NullBackend())
        self.assertFalse(rep["ok"])
        self.assertIn("None", rep["error"])


if __name__ == "__main__":
    unittest.main()
