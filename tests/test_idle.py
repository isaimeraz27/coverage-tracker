"""Root Cause E: idle/time accounting correctness — 32-bit tick rollover, failed idle read,
and idle spans booking real elapsed time (not the active-clamped value)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent import capture as cap  # noqa: E402
from agent.agent import Segmenter  # noqa: E402


class TestTickDelta(unittest.TestCase):
    def test_normal_delta(self):
        self.assertEqual(cap.tick_delta_ms(10_000, 4_000), 6_000)

    def test_rollover_stays_positive(self):
        # last input just before the 32-bit wrap, now just after → must be a small POSITIVE
        # delta, not a huge negative one (the bug that flipped idle→active every ~49.7 days).
        last = 0xFFFFFFFF - 1000     # 1000 ticks before the max value 0xFFFFFFFF
        now = 500                    # 500 ticks after wrap
        d = cap.tick_delta_ms(now, last)
        self.assertGreater(d, 0)
        # gap = (0x100000000 - last) + now = 1001 + 500
        self.assertEqual(d, 1001 + 500)
        self.assertLess(d, 5000)

    def test_never_negative(self):
        self.assertGreaterEqual(cap.tick_delta_ms(0, 0xFFFFFFFF), 0)


class TestIdleFailureSentinel(unittest.TestCase):
    def test_failure_constant_is_idle_not_active(self):
        # The failure default must exceed a typical idle threshold so a failed read reads as
        # IDLE, not active (active == 0ms idle).
        self.assertGreater(cap.WindowsCapture._IDLE_ON_FAILURE_MS, 180_000)


class TestIdleBooksRealElapsed(unittest.TestCase):
    def _idle_sample(self):
        return cap.Sample(ts=0.0, process="", window_title=None, domain=None,
                          idle_ms=999999, key_count=0, mouse_count=0, mouse_distance_px=0)

    def test_idle_span_uses_idle_interval_not_active_interval(self):
        # Active interval clamped to 15s, but the real idle gap is 1800s. The closed idle
        # span must reflect the REAL 1800s, not the clamped 15s (Root Cause E under-count).
        seg = Segmenter(idle_gap_s=180)
        seg.feed(self._idle_sample(), interval_s=15, idle_interval_s=1800)
        ev = seg.flush()[0]
        self.assertEqual(ev["state"], "idle")
        self.assertEqual(ev["idle_ms"], 1800 * 1000)

    def test_backward_compat_default(self):
        # When idle_interval_s is omitted, idle books the same interval (old behavior).
        seg = Segmenter(idle_gap_s=180)
        seg.feed(self._idle_sample(), interval_s=5)
        ev = seg.flush()[0]
        self.assertEqual(ev["idle_ms"], 5000)


if __name__ == "__main__":
    unittest.main()
