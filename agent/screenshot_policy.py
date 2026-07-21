"""Pure capture-decision engine (spec §1) — the "brain".

Answers one question per poll tick: *should we capture a screenshot right now,
and why?* — from already-available signals only.

PURE by design, matching the Segmenter's pure/tested pattern: no ``ctypes``, no
Win32, no file/network I/O, and no ``import time`` side effects (the caller passes
``now`` on the state). This makes it fully unit-testable off-Windows.

Guardrail: **fail closed.** The server marks distracting/social categories
``eligible`` (see ``server/taxonomy.py``); customer-data / unknown / sensitive
foregrounds resolve to ``never``. This engine keys off policy + duration, not a
re-judgement of distraction — so an unmatched foreground (policy ``never``) can
never trigger a capture.

Only T1 (sustained distraction) is wired here. T2 (workflow) and T3 (backstop)
are reserved reasons for later phases (spec §1, §3).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional

# cfg defaults (spec §Config keys, UNPREFIXED). A partial cfg still works because
# every read below goes through cfg.get(..., DEFAULT).
DEFAULT_COOLDOWN_S = 300
DEFAULT_MAX_PER_HOUR = 6
DEFAULT_DISTRACTION_TRIGGER_S = 90


class CaptureReason(str, Enum):
    DISTRACTION = "distraction"
    WORKFLOW = "workflow"      # reserved; not wired here (T2, deferred)
    BACKSTOP = "backstop"      # reserved; not wired here (T3, off by default)


@dataclass
class Decision:
    reason: CaptureReason
    blur: bool


@dataclass
class CaptureState:
    enabled: bool
    role_opt_out: bool
    foreground_policy: str          # "never" | "eligible" | "blur"
    category: Optional[str]
    seconds_in_category: float
    idle: bool
    screen_locked: bool
    is_meeting: bool
    paused: bool
    now: datetime                   # local wall-clock (caller-supplied; keeps this pure)
    work_hours: dict                # {"work_start": int, "work_end": int, "work_days": [0..6]}
    last_shot_ts: Optional[datetime]
    shots_this_hour: int
    cfg: dict                       # thresholds, UNPREFIXED: cooldown_s, max_per_hour,
                                    # distraction_trigger_s, capture_meetings


def _within_work_window(now: datetime, wh: dict) -> bool:
    """True when ``now`` is inside the configured tracking window.

    Hour window is [work_start, work_end) (end exclusive). ``work_days`` (Mon=0) is
    honored only when present — a work_hours dict without the key applies the hour
    window alone.
    """
    if now.hour < wh["work_start"] or now.hour >= wh["work_end"]:
        return False
    if "work_days" in wh and now.weekday() not in wh["work_days"]:
        return False
    return True


def decide(state: CaptureState) -> Optional[Decision]:
    """Return a ``Decision`` if we should capture now, else ``None``.

    Hard gates first (any one -> None); then the single wired trigger T1.
    """
    cfg = state.cfg

    # -- HARD GATES: any one of these forbids capture ---------------------- #
    if not state.enabled:
        return None
    if state.role_opt_out:
        return None
    if state.idle:
        return None
    if state.screen_locked:
        return None
    if state.paused:
        return None
    if not _within_work_window(state.now, state.work_hours):
        return None
    if state.foreground_policy == "never":
        return None
    if state.is_meeting and not cfg.get("capture_meetings", False):
        return None
    # cooldown: too soon since the last kept shot
    if state.last_shot_ts is not None:
        cooldown_s = cfg.get("cooldown_s", DEFAULT_COOLDOWN_S)
        if (state.now - state.last_shot_ts).total_seconds() < cooldown_s:
            return None
    # hourly rate cap
    if state.shots_this_hour >= cfg.get("max_per_hour", DEFAULT_MAX_PER_HOUR):
        return None

    # -- TRIGGER T1: sustained distraction (the only wired trigger) -------- #
    # Eligibility already encodes "capture-worthy", so the engine keys off
    # policy + duration, not a re-judgement of distraction.
    trigger_s = cfg.get("distraction_trigger_s", DEFAULT_DISTRACTION_TRIGGER_S)
    if state.foreground_policy in ("eligible", "blur") and \
            state.seconds_in_category >= trigger_s:
        return Decision(
            reason=CaptureReason.DISTRACTION,
            blur=(state.foreground_policy == "blur"),
        )

    return None
