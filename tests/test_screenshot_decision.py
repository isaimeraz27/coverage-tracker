import os
import sys
import unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent.screenshot_policy import (  # noqa: E402
    CaptureReason,
    CaptureState,
    Decision,
    decide,
)


# A Monday inside the default work window (08:00-18:00, Mon-Fri).
# 2026-07-06 is a Monday; 10:00 is comfortably mid-window.
NOW = datetime(2026, 7, 6, 10, 0, 0)

CFG = {
    "cooldown_s": 300,
    "max_per_hour": 6,
    "distraction_trigger_s": 90,
    "capture_meetings": False,
}

WORK_HOURS = {"work_start": 8, "work_end": 18, "work_days": [0, 1, 2, 3, 4]}


def _base_state(**overrides):
    """A capture-eligible, would-fire state. Every gate is open and T1's duration
    threshold is met, so decide() returns a DISTRACTION Decision unless an override
    closes a gate or drops the duration below threshold."""
    kwargs = dict(
        enabled=True,
        role_opt_out=False,
        foreground_policy="eligible",
        category="social",
        seconds_in_category=120.0,       # >= distraction_trigger_s (90)
        idle=False,
        screen_locked=False,
        is_meeting=False,
        paused=False,
        now=NOW,
        work_hours=dict(WORK_HOURS),
        last_shot_ts=None,
        shots_this_hour=0,
        cfg=dict(CFG),
    )
    kwargs.update(overrides)
    return CaptureState(**kwargs)


class TestBaseFires(unittest.TestCase):
    def test_base_state_fires_distraction(self):
        d = decide(_base_state())
        self.assertIsNotNone(d)
        self.assertEqual(d.reason, CaptureReason.DISTRACTION)
        self.assertFalse(d.blur)


class TestHardGates(unittest.TestCase):
    """Each gate, flipped independently on an otherwise-firing state, returns None."""

    def test_disabled(self):
        self.assertIsNone(decide(_base_state(enabled=False)))

    def test_role_opt_out(self):
        self.assertIsNone(decide(_base_state(role_opt_out=True)))

    def test_idle(self):
        self.assertIsNone(decide(_base_state(idle=True)))

    def test_screen_locked(self):
        self.assertIsNone(decide(_base_state(screen_locked=True)))

    def test_paused(self):
        self.assertIsNone(decide(_base_state(paused=True)))

    def test_policy_never(self):
        self.assertIsNone(decide(_base_state(foreground_policy="never")))

    def test_meeting_without_capture_meetings(self):
        self.assertIsNone(decide(_base_state(is_meeting=True)))

    def test_outside_hours_by_hour_before_start(self):
        early = NOW.replace(hour=7)
        self.assertIsNone(decide(_base_state(now=early)))

    def test_outside_hours_by_hour_after_end(self):
        late = NOW.replace(hour=18)  # work_end is exclusive
        self.assertIsNone(decide(_base_state(now=late)))

    def test_outside_hours_by_weekday(self):
        # 2026-07-11 is a Saturday (weekday 5), not in work_days.
        saturday = datetime(2026, 7, 11, 10, 0, 0)
        self.assertIsNone(decide(_base_state(now=saturday)))

    def test_cooldown_active(self):
        # last shot 100s ago, cooldown 300s -> gated
        recent = NOW - timedelta(seconds=100)
        self.assertIsNone(decide(_base_state(last_shot_ts=recent)))

    def test_rate_cap_reached(self):
        self.assertIsNone(decide(_base_state(shots_this_hour=6)))

    def test_rate_cap_exceeded(self):
        self.assertIsNone(decide(_base_state(shots_this_hour=7)))


class TestMeetingWithCapture(unittest.TestCase):
    def test_meeting_with_capture_meetings_fires(self):
        cfg = dict(CFG, capture_meetings=True)
        d = decide(_base_state(is_meeting=True, cfg=cfg))
        self.assertIsNotNone(d)
        self.assertEqual(d.reason, CaptureReason.DISTRACTION)


class TestWeekdayGateAbsent(unittest.TestCase):
    def test_missing_work_days_key_does_not_gate(self):
        # When work_days is absent, the weekday check is skipped (only hour window applies).
        wh = {"work_start": 8, "work_end": 18}
        saturday = datetime(2026, 7, 11, 10, 0, 0)  # would be gated if work_days present
        d = decide(_base_state(now=saturday, work_hours=wh))
        self.assertIsNotNone(d)


class TestT1Boundary(unittest.TestCase):
    def test_exactly_at_threshold_fires(self):
        d = decide(_base_state(seconds_in_category=90.0))
        self.assertIsNotNone(d)
        self.assertEqual(d.reason, CaptureReason.DISTRACTION)

    def test_one_below_threshold_none(self):
        self.assertIsNone(decide(_base_state(seconds_in_category=89.0)))

    def test_well_below_threshold_none(self):
        self.assertIsNone(decide(_base_state(seconds_in_category=0.0)))


class TestPolicyBlur(unittest.TestCase):
    def test_eligible_blur_false(self):
        d = decide(_base_state(foreground_policy="eligible"))
        self.assertIsNotNone(d)
        self.assertFalse(d.blur)

    def test_blur_policy_blur_true(self):
        d = decide(_base_state(foreground_policy="blur"))
        self.assertIsNotNone(d)
        self.assertEqual(d.reason, CaptureReason.DISTRACTION)
        self.assertTrue(d.blur)


class TestCooldownBoundary(unittest.TestCase):
    def test_just_outside_cooldown_fires(self):
        # last shot 301s ago, cooldown 300s -> not gated
        old = NOW - timedelta(seconds=301)
        d = decide(_base_state(last_shot_ts=old))
        self.assertIsNotNone(d)
        self.assertEqual(d.reason, CaptureReason.DISTRACTION)

    def test_exactly_at_cooldown_edge_fires(self):
        # (now - last).total_seconds() == cooldown_s -> not < cooldown_s -> fires
        edge = NOW - timedelta(seconds=300)
        d = decide(_base_state(last_shot_ts=edge))
        self.assertIsNotNone(d)

    def test_just_inside_cooldown_none(self):
        inside = NOW - timedelta(seconds=299)
        self.assertIsNone(decide(_base_state(last_shot_ts=inside)))


class TestCfgDefaults(unittest.TestCase):
    """A partial cfg still works via cfg.get(...) defaults in the engine."""

    def test_empty_cfg_uses_defaults(self):
        # Empty cfg: defaults cooldown_s=300, max_per_hour=6, distraction_trigger_s=90,
        # capture_meetings=False. seconds_in_category=120 >= 90 -> fires.
        d = decide(_base_state(cfg={}))
        self.assertIsNotNone(d)
        self.assertEqual(d.reason, CaptureReason.DISTRACTION)

    def test_empty_cfg_meeting_gated_by_default(self):
        self.assertIsNone(decide(_base_state(is_meeting=True, cfg={})))

    def test_empty_cfg_threshold_default_90(self):
        # 89s < default 90s threshold -> None even with empty cfg
        self.assertIsNone(decide(_base_state(seconds_in_category=89.0, cfg={})))


if __name__ == "__main__":
    unittest.main()
