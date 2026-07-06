"""Testable smart-screenshot capture orchestration (spec §2; plan Task 5).

Sits between the pure decision engine (``agent/screenshot_policy.decide``) and the
agent runtime loop. It carries the small mutable ``CaptureRuntime`` the loop threads
between ticks (foreground dwell, last-shot time, hourly count, last kept phash), and
on each tick decides + (if the engine says yes) grabs, downscales, redacts, phash-
dedups, and encodes one frame into a ``CaptureOutput`` (wire event + PNG blob) for
the loop to enqueue/ship.

Does **NO network I/O** — it only calls ``backend.grab()`` (inject ``MockScreenshot``
in tests). This keeps the whole "when + what" pipeline unit-testable off-Windows, and
lets the loop own buffering/shipping. Fail-closed: the engine returns ``None`` for a
``never``/unknown foreground; redaction independently drops anything sensitive; a
near-duplicate frame is dropped without spending the cooldown.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from shared import contracts as C
from agent.screenshot import (Screenshot, downscale, phash, is_duplicate, encode_png)
from agent.screenshot_policy import CaptureState, decide
from agent.redaction import redact_frame


@dataclass
class CaptureRuntime:
    """Mutable state the loop carries between ticks (one per agent process)."""
    last_shot_ts: Optional[datetime] = None
    shots_this_hour: int = 0
    hour_key: Optional[str] = None       # reset shots_this_hour when the clock hour changes
    last_phash: Optional[str] = None
    fg_key: Optional[str] = None         # identifies current foreground (app+domain)
    seconds_in_fg: float = 0.0


@dataclass
class CaptureOutput:
    event: dict          # wire ScreenshotEvent (to enqueue via Outbox)
    image_id: str
    blob: bytes          # PNG bytes (to send via Shipper.post_screenshot)


def _hour_key(now: datetime) -> str:
    return now.strftime("%Y-%m-%dT%H")


def maybe_capture(*, runtime: CaptureRuntime, sc_cfg: dict, app: Optional[str],
                  domain: Optional[str], url: Optional[str], idle: bool, is_meeting: bool,
                  screen_locked: bool, paused: bool, now: datetime, work_hours: dict,
                  interval_s: float, backend: Screenshot,
                  gen_id: Callable[[], str] = C.new_client_event_id) -> Optional[CaptureOutput]:
    """Decide + (if the engine says yes) capture one frame. Returns a ``CaptureOutput``
    to ship, or ``None`` (gated, dropped by redaction, or a near-duplicate frame).

    Mutates ``runtime`` in place (dwell accumulation, hourly reset always; last_shot_ts /
    shots_this_hour / last_phash only when a frame is actually kept).
    """
    # 1. Resolve the per-category capture policy for this foreground (fail-closed).
    policy = C.resolve_capture_policy(app, domain, url, sc_cfg.get("capture_rules", []))

    # 2. Accumulate time-in-foreground while the same (app, domain) stays capturable.
    fg_key = f"{app or ''}\x00{domain or ''}"
    if fg_key == runtime.fg_key and policy in ("eligible", "blur"):
        runtime.seconds_in_fg += interval_s
    else:
        runtime.fg_key = fg_key
        runtime.seconds_in_fg = interval_s

    # 3. Reset the hourly shot count when the wall-clock hour changes.
    hk = _hour_key(now)
    if hk != runtime.hour_key:
        runtime.hour_key = hk
        runtime.shots_this_hour = 0

    # 4. Ask the pure engine whether we should capture right now (and why).
    state = CaptureState(
        enabled=bool(sc_cfg.get("enabled")),
        role_opt_out=bool(sc_cfg.get("role_opt_out", False)),
        foreground_policy=policy,
        category=None,
        seconds_in_category=runtime.seconds_in_fg,
        idle=idle,
        screen_locked=screen_locked,
        is_meeting=is_meeting,
        paused=paused,
        now=now,
        work_hours=work_hours,
        last_shot_ts=runtime.last_shot_ts,
        shots_this_hour=runtime.shots_this_hour,
        cfg=sc_cfg,   # UNPREFIXED thresholds (cooldown_s/max_per_hour/... live directly here)
    )
    decision = decide(state)
    if decision is None:
        return None

    # 5. Grab -> downscale -> redact (second safety layer) -> phash dedup -> encode.
    frame = backend.grab()
    if frame is None:
        return None
    frame = downscale(frame, sc_cfg.get("downscale_px", 1280))
    frame = redact_frame(frame, policy, process=app, domain=domain, title=None)
    if frame is None:
        return None   # redaction dropped it (sensitive/unknown) — fail closed

    ph = phash(frame)
    if runtime.last_phash is not None and is_duplicate(ph, runtime.last_phash):
        # Near-duplicate of the last KEPT frame (idle/steady screen). Drop it WITHOUT
        # spending the cooldown or the hourly budget, so a real change later still fires.
        return None

    blob = encode_png(frame)
    image_id = gen_id()
    ev = C.ScreenshotEvent(
        ts=now.isoformat(),
        image_id=image_id,
        monitor=0,
        width=frame.width,
        height=frame.height,
        phash=ph,
        redacted=True,
        reason=decision.reason.value,   # why this shot exists (labels the viewer filmstrip)
    )

    # Commit runtime updates only now that a frame is actually kept.
    runtime.last_shot_ts = now
    runtime.shots_this_hour += 1
    runtime.last_phash = ph

    return CaptureOutput(event=C.to_wire(ev), image_id=image_id, blob=blob)
