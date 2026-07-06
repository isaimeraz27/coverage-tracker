import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent import redaction  # noqa: E402
from agent.capture import Sample  # noqa: E402
from agent.screenshot import MockScreenshot  # noqa: E402


def s(proc, title=None, dom=None, url=None):
    return Sample(ts=0.0, process=proc, window_title=title, domain=dom, idle_ms=0, url=url)


class TestRedaction(unittest.TestCase):
    def test_sensitive_app_dropped(self):
        self.assertIsNone(redaction.redact_sample(s("keepass")))
        self.assertIsNone(redaction.redact_sample(s("1password")))

    def test_password_title_redacted(self):
        out = redaction.redact_sample(s("chrome", title="Sign in to your bank"))
        self.assertEqual(out.window_title, "[redacted]")

    def test_url_stripped_to_domain(self):
        out = redaction.redact_sample(s("chrome", dom="sub.github.com/secret/path"), allow_full_url=False)
        self.assertEqual(out.domain, "github.com")

    def test_full_url_allowed_when_enabled(self):
        # full URL goes in the dedicated `url` field; domain stays registrable
        out = redaction.redact_sample(
            s("chrome", dom="app.github.com", url="https://app.github.com/quotes/5/rating"),
            allow_full_url=True)
        self.assertEqual(out.domain, "github.com")
        self.assertEqual(out.url, "https://app.github.com/quotes/5/rating")

    def test_full_url_dropped_when_disabled(self):
        out = redaction.redact_sample(
            s("chrome", dom="app.github.com", url="https://app.github.com/quotes/5/rating"),
            allow_full_url=False)
        self.assertEqual(out.domain, "github.com")
        self.assertIsNone(out.url)

    def test_sensitive_domain_url_dropped_even_when_full_url_enabled(self):
        # banking/health/identity: keep the domain, never the path
        out = redaction.redact_sample(
            s("chrome", dom="secure.chase.com", url="https://secure.chase.com/accounts/12345"),
            allow_full_url=True)
        self.assertEqual(out.domain, "chase.com")
        self.assertIsNone(out.url)

    def test_engagement_counters_survive_redaction(self):
        sample = Sample(ts=0.0, process="code", window_title="x", domain=None, idle_ms=0,
                        key_count=42, mouse_count=7, mouse_distance_px=900)
        out = redaction.redact_sample(sample)
        self.assertIsNotNone(out)
        self.assertEqual((out.key_count, out.mouse_count, out.mouse_distance_px), (42, 7, 900))

    def test_sensitive_app_drops_even_with_counts(self):
        sample = Sample(ts=0.0, process="keepass", window_title="x", domain=None, idle_ms=0,
                        key_count=42, mouse_count=7, mouse_distance_px=900)
        self.assertIsNone(redaction.redact_sample(sample))


def _block_variance(frame, bx, by, size):
    """Sum of per-channel variances of the size x size block at (bx, by)."""
    w = frame.width
    px = frame.pixels
    total = 0.0
    for ch in range(3):
        vals = []
        for y in range(by, by + size):
            row = y * w * 3
            for x in range(bx, bx + size):
                vals.append(px[row + x * 3 + ch])
        mean = sum(vals) / len(vals)
        total += sum((v - mean) ** 2 for v in vals) / len(vals)
    return total


class TestFrameRedaction(unittest.TestCase):
    def test_eligible_non_sensitive_returns_same_frame(self):
        frame = MockScreenshot(width=64, height=48, seed=3, pattern="gradient").grab()
        out = redaction.redact_frame(frame, "eligible", process="chrome",
                                     domain="youtube.com", title="Some Video")
        self.assertIsNotNone(out)
        self.assertIs(out, frame)  # identity — unchanged pass-through
        self.assertEqual((out.width, out.height), (frame.width, frame.height))
        self.assertEqual(out.pixels, frame.pixels)

    def test_never_policy_drops(self):
        frame = MockScreenshot(width=64, height=48, seed=1).grab()
        self.assertIsNone(redaction.redact_frame(frame, "never", process="chrome"))

    def test_unknown_policy_fails_closed(self):
        frame = MockScreenshot(width=64, height=48, seed=1).grab()
        self.assertIsNone(redaction.redact_frame(frame, "bogus", process="chrome"))
        self.assertIsNone(redaction.redact_frame(frame, "", process="chrome"))

    def test_blur_changes_pixels_but_keeps_dims(self):
        # High-contrast checker so per-block variance is large before blurring.
        frame = MockScreenshot(width=64, height=48, seed=5, pattern="checker").grab()
        out = redaction.redact_frame(frame, "blur", process="chrome", domain="youtube.com")
        self.assertIsNotNone(out)
        self.assertEqual((out.width, out.height), (frame.width, frame.height))
        self.assertEqual(len(out.pixels), len(frame.pixels))
        self.assertNotEqual(out.pixels, frame.pixels)  # actually obscured

    def test_blur_reduces_block_variance(self):
        # A high-contrast checker (8px cells) has large intra-region variance once the
        # window spans >=1 light/dark period; pixelation averages each block, driving that
        # region's variance sharply down. Measure a 16x16 window so there is real contrast
        # to collapse regardless of the exact blur block size.
        frame = MockScreenshot(width=64, height=48, seed=9, pattern="checker").grab()
        out = redaction.blur_frame(frame)
        self.assertEqual((out.width, out.height), (frame.width, frame.height))
        self.assertEqual(len(out.pixels), len(frame.pixels))
        before = _block_variance(frame, 0, 0, 16)
        after = _block_variance(out, 0, 0, 16)
        self.assertGreater(before, 0.0)
        self.assertLess(after, before)  # uniformity increased within the region

    def test_sensitive_app_overrides_eligible(self):
        frame = MockScreenshot(width=64, height=48, seed=2).grab()
        self.assertIsNone(
            redaction.redact_frame(frame, "eligible", process="keepass"))
        # blur policy must also fail closed on a sensitive app
        self.assertIsNone(
            redaction.redact_frame(frame, "blur", process="1password"))

    def test_sensitive_domain_overrides_eligible(self):
        frame = MockScreenshot(width=64, height=48, seed=2).grab()
        self.assertIsNone(
            redaction.redact_frame(frame, "eligible", process="chrome",
                                   domain="secure.chase.com"))

    def test_sensitive_title_overrides_eligible(self):
        frame = MockScreenshot(width=64, height=48, seed=2).grab()
        self.assertIsNone(
            redaction.redact_frame(frame, "eligible", process="chrome",
                                   domain="example.com", title="Acme Bank Login"))


if __name__ == "__main__":
    unittest.main()
