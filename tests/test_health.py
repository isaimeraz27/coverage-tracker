"""Root Cause B: the agent must emit an AgentHealthEvent (with buffer_depth + clock_skew)
so the server can tell a live agent from a dead/hung one and flag wrong-clock machines."""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent import shipper  # noqa: E402
from shared import contracts as C  # noqa: E402


class TestHttpDateSkew(unittest.TestCase):
    def test_parse_http_date(self):
        # a fixed GMT date parses to the right epoch
        e = shipper._parse_http_date("Sun, 21 Jul 2024 14:00:00 GMT")
        self.assertIsNotNone(e)
        # round-trips within the same second
        import email.utils, datetime as dt
        self.assertAlmostEqual(e, dt.datetime(2024, 7, 21, 14, 0, 0, tzinfo=dt.timezone.utc).timestamp(), places=0)

    def test_bad_date_returns_none(self):
        self.assertIsNone(shipper._parse_http_date(None))
        self.assertIsNone(shipper._parse_http_date("not a date"))

    def test_shipper_starts_with_zero_skew(self):
        s = shipper.Shipper("http://x", "eat_t", "u")
        self.assertEqual(s.clock_skew_s, 0.0)


class TestHealthEventShape(unittest.TestCase):
    def test_health_event_carries_depth_and_skew(self):
        ev = C.AgentHealthEvent(ts="2026-07-21T14:00:00+00:00", agent_version="0.4.0",
                                buffer_depth=7, clock_skew_s=123.5)
        w = C.to_wire(ev)
        self.assertEqual(w["kind"], C.EventKind.AGENT_HEALTH.value)
        self.assertEqual(w["buffer_depth"], 7)
        self.assertEqual(w["clock_skew_s"], 123.5)
        self.assertTrue(w["client_event_id"])          # idempotency id present


if __name__ == "__main__":
    unittest.main()
