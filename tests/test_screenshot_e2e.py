"""End-to-end (no Windows): the smart-capture orchestration -> ingest -> DB + blob.

Exercises the full agent-side pipeline off-Windows with ``MockScreenshot`` as the
grab backend (spec §5 "Pipeline (no Windows)"): ``maybe_capture`` resolves the
per-category policy, grabs/downscales/redacts a frame, phash-dedups, and emits a
``CaptureOutput`` (wire event + PNG blob). We then ship the event over the real
ingest API and POST the blob to the blob endpoint on a live server, asserting a
single ``screenshot`` row + a stored blob file land. Also covers the dedup drop
(same frame twice -> second ``maybe_capture`` returns None) and the enable gate.

Screenshots are DORMANT by default (``screenshots.enabled`` False); this test enables
them via the setting (the live gate the server now reads per request) for the duration.
"""
import os
import sys
import threading
import tempfile
import unittest
import datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import api, db, auth  # noqa: E402
from agent import shipper  # noqa: E402
from agent.screenshot import MockScreenshot  # noqa: E402
from agent.screenshot_capture import CaptureRuntime, maybe_capture  # noqa: E402


# A generous, always-open tracking window so the work-window gate never trips the test.
ALWAYS_ON_WH = {"work_start": 0, "work_end": 24, "work_days": list(range(7))}


def _sc_cfg(enabled=True, rules=None, **over):
    """Build the nested `screenshots` block the agent consumes (mirrors
    db.screenshot_config), with an eligible youtube.com rule by default."""
    cfg = {
        "enabled": enabled,
        "mode": "triggered",
        "cooldown_s": 300,
        "max_per_hour": 6,
        "distraction_trigger_s": 90,
        "backstop_interval_s": 1200,
        "downscale_px": 1280,
        "capture_meetings": False,
        "blur_default": True,
        "capture_rules": rules if rules is not None else [
            {"match_type": "domain", "pattern": "youtube.com", "policy": "eligible"},
        ],
    }
    cfg.update(over)
    return cfg


class TestScreenshotE2E(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        pre = db.connect(self.path)
        db.init_db(pre)
        # Enable capture ingest via the LIVE setting the server reads per request (the module
        # constant api.SCREENSHOTS_ENABLED is no longer the gate — see db.screenshots_enabled).
        db.set_setting(pre, "screenshots.enabled", "1")
        self.code = auth.issue_enrollment_code(pre, "ws-shot-01")
        pre.close()

        # The effective capture/store gate is (screenshots.enabled AND host-encryption
        # attested). This end-to-end persist test needs capture to actually run, so attest the
        # host here and restore in tearDown (try/finally-style) so the env never leaks.
        self._prev_host_env = os.environ.get("TRACKER_SCREENSHOTS_HOST_ENCRYPTED")
        os.environ["TRACKER_SCREENSHOTS_HOST_ENCRYPTED"] = "1"

        self.srv = api.make_server(0, self.path)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.port}"
        self.token = shipper.enroll(self.url, self.code, "WS-SHOT-01")
        self.assertTrue(self.token and self.token.startswith("eat_"))
        self.shipper = shipper.Shipper(self.url, self.token, "sam")

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        os.unlink(self.path)
        # restore the host-encryption env exactly as it was (never leak to other tests)
        if self._prev_host_env is None:
            os.environ.pop("TRACKER_SCREENSHOTS_HOST_ENCRYPTED", None)
        else:
            os.environ["TRACKER_SCREENSHOTS_HOST_ENCRYPTED"] = self._prev_host_env

    def _count_shots(self):
        with self.srv.lock:
            return self.srv.conn.execute("SELECT COUNT(*) FROM screenshot").fetchone()[0]

    def _row(self, image_id):
        with self.srv.lock:
            return self.srv.conn.execute(
                "SELECT image_id, phash, stored_path, width, height "
                "FROM screenshot WHERE image_id=?", (image_id,)).fetchone()

    def test_capture_ingest_and_blob_persist(self):
        runtime = CaptureRuntime()
        backend = MockScreenshot(width=200, height=120, seed=7, pattern="gradient")
        now = dt.datetime(2026, 7, 6, 10, 0, 0)

        out = maybe_capture(
            runtime=runtime, sc_cfg=_sc_cfg(),
            app="chrome", domain="youtube.com", url="https://youtube.com/watch?v=1",
            idle=False, is_meeting=False, screen_locked=False, paused=False,
            now=now, work_hours=ALWAYS_ON_WH, interval_s=120, backend=backend)

        # eligible policy + seconds_in_fg (120) past the 90s threshold -> a capture.
        self.assertIsNotNone(out)
        self.assertEqual(out.event["kind"], "screenshot")
        self.assertEqual(out.event["image_id"], out.image_id)
        self.assertTrue(out.event["redacted"])
        self.assertTrue(out.blob.startswith(b"\x89PNG\r\n\x1a\n"))  # valid PNG
        self.assertEqual(runtime.shots_this_hour, 1)
        self.assertIsNotNone(runtime.last_phash)

        # ship the metadata event, then POST the blob (the two-part §3.7 surface)
        resp = self.shipper.post([out.event])
        self.assertEqual(resp["accepted"], 1)
        self.shipper.post_screenshot(out.image_id, out.blob)

        # (a) exactly one screenshot row, with the right image_id + phash
        self.assertEqual(self._count_shots(), 1)
        row = self._row(out.image_id)
        self.assertIsNotNone(row)
        self.assertEqual(row["image_id"], out.image_id)
        self.assertEqual(row["phash"], out.event["phash"])
        self.assertEqual(row["width"], out.event["width"])
        # (b) the blob file was written and its path recorded
        self.assertTrue(row["stored_path"])
        self.assertTrue(os.path.exists(row["stored_path"]))
        with open(row["stored_path"], "rb") as fh:
            self.assertEqual(fh.read(), out.blob)

        # dedup: feeding the SAME frame again yields None (no second capture)
        again = maybe_capture(
            runtime=runtime, sc_cfg=_sc_cfg(),
            app="chrome", domain="youtube.com", url="https://youtube.com/watch?v=1",
            idle=False, is_meeting=False, screen_locked=False, paused=False,
            now=now + dt.timedelta(seconds=600), work_hours=ALWAYS_ON_WH,
            interval_s=120, backend=MockScreenshot(width=200, height=120, seed=7,
                                                   pattern="gradient"))
        self.assertIsNone(again)
        self.assertEqual(runtime.shots_this_hour, 1)   # unchanged — dedup dropped it

    def test_disabled_returns_none(self):
        runtime = CaptureRuntime()
        out = maybe_capture(
            runtime=runtime, sc_cfg=_sc_cfg(enabled=False),
            app="chrome", domain="youtube.com", url="https://youtube.com/watch?v=1",
            idle=False, is_meeting=False, screen_locked=False, paused=False,
            now=dt.datetime(2026, 7, 6, 10, 0, 0), work_hours=ALWAYS_ON_WH,
            interval_s=120, backend=MockScreenshot(width=64, height=48))
        self.assertIsNone(out)
        self.assertEqual(self._count_shots(), 0)


if __name__ == "__main__":
    unittest.main()
