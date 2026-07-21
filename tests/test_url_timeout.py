"""Root Cause C: the UIA URL read is a synchronous cross-process COM call with no timeout.
A wedged browser tab froze the entire single-threaded agent loop indefinitely. read() must
now run on a worker thread with a hard timeout and give up (return None) rather than block."""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent import browser_url  # noqa: E402


class TestReadWithTimeout(unittest.TestCase):
    def test_fast_read_returns_value(self):
        got = browser_url.read_with_timeout(lambda: "https://example.com/x", timeout_s=0.4)
        self.assertEqual(got, "https://example.com/x")

    def test_slow_read_times_out_to_none(self):
        # A read that would block far longer than the timeout must NOT block the caller.
        def wedged():
            time.sleep(5)          # simulates a hung tab / COM call
            return "never"
        start = time.time()
        got = browser_url.read_with_timeout(wedged, timeout_s=0.3)
        elapsed = time.time() - start
        self.assertIsNone(got)                      # gave up
        self.assertLess(elapsed, 1.5)               # returned promptly, did not wait 5s

    def test_raising_read_returns_none(self):
        def boom():
            raise RuntimeError("COM error")
        self.assertIsNone(browser_url.read_with_timeout(boom, timeout_s=0.4))


if __name__ == "__main__":
    unittest.main()
