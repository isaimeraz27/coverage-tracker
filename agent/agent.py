"""Agent core: the Segmenter (pure, testable) + the runtime loop.

Segmenter folds periodic samples into the canonical event stream (§3.2):
focus segments (state=active) and idle spans (state=idle with explicit idle_ms,
§3.4). is_meeting is set from the conferencing match (§3.5). It is pure — no I/O —
so it is unit-tested on any OS.
"""
from __future__ import annotations

import os
import sys
import time
import datetime as dt
from typing import Optional

import logging  # noqa: E402

if not getattr(sys, "frozen", False):   # frozen exe already has shared/agent bundled
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import contracts as C  # noqa: E402
from agent import capture as cap, redaction, buffer  # noqa: E402
from agent.paths import data_path, AGENT_VERSION  # noqa: E402

CFG = C.CONFIG_DEFAULTS
log = logging.getLogger("agent")


def _iso(epoch: float) -> str:
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).isoformat()


class Segmenter:
    def __init__(self, idle_gap_s: int | None = None, allow_full_url: bool = False):
        self.gap_ms = (idle_gap_s if idle_gap_s is not None else CFG["idle.input_gap_s"]) * 1000
        self.allow_full_url = allow_full_url
        self.mode: Optional[str] = None
        self._reset_acc()

    def _reset_acc(self):
        self.app = None
        self.sub = C.UNCATEGORIZED
        self.domain = None
        self.window_title = None
        self.is_meeting = False
        self.start_ts = None
        self.active_ms = 0
        self.idle_ms = 0
        self.key = 0
        self.mouse = 0
        self.dist = 0

    # -- public ------------------------------------------------------------ #
    def feed(self, sample: cap.Sample, interval_s: float,
             idle_interval_s: float | None = None) -> list[dict]:
        """`interval_s` is the (capped) time to attribute to an ACTIVE segment — clamped so a
        suspend/resume gap can't become phantom active hours (Root Cause: the 112h bug).
        `idle_interval_s` (defaults to interval_s) is the REAL elapsed time booked to an IDLE
        span, so a long away/asleep gap is faithfully recorded as idle rather than clamped to
        one poll (Root Cause E: idle under-counting)."""
        out: list[dict] = []
        inc = int(interval_s * 1000)
        idle_inc = int((idle_interval_s if idle_interval_s is not None else interval_s) * 1000)
        idle = sample.idle_ms >= self.gap_ms
        sub, is_meeting = C.categorize(sample.process, sample.domain)

        if idle:
            if self.mode == "active":
                out.append(self._close())
                self.mode = None
            if self.mode is None:
                self._open(sample, sub, is_meeting, "idle")
            self.idle_ms += idle_inc
        else:
            # Segment by (process, URL-or-domain, sub, meeting): different sites/URLs must
            # stay separate segments even when the agent can't categorize them (the server's
            # taxonomy resolves them later from domain/url). The full URL distinguishes
            # subdomain tools (dialer.x.com vs ams.x.com) that share a registrable domain —
            # without it, consecutive visits to different tools merge into one blob.
            site = getattr(sample, "url", None) or sample.domain
            key = (sample.process, site, sub, is_meeting)
            cur_site = getattr(self, "url", None) or getattr(self, "domain", None)
            cur = (self.app, cur_site, self.sub, self.is_meeting)
            if self.mode == "idle":
                out.append(self._close())
                self.mode = None
            if self.mode == "active" and key != cur:
                out.append(self._close())
                self.mode = None
            if self.mode is None:
                self._open(sample, sub, is_meeting, "active")
            self.active_ms += inc
            self.key += sample.key_count
            self.mouse += sample.mouse_count
            self.dist += sample.mouse_distance_px
        return out

    def flush(self) -> list[dict]:
        """Close the open segment (if any) and return it, leaving the segmenter in a
        clean state so it can be called repeatedly mid-stream (periodic checkpoint),
        not only once at exit."""
        if not self.mode:
            return []
        ev = self._close()
        self.mode = None
        self.url = None
        return [ev]

    # -- internal ---------------------------------------------------------- #
    def _open(self, sample, sub, is_meeting, mode):
        self.mode = mode
        self.app = sample.process or self.app
        self.sub = sub
        self.domain = sample.domain
        self.url = getattr(sample, "url", None)
        # Carry the foreground window title into the segment. For non-browser apps
        # (Outlook/Excel/PDF/RingCentral) this is the ONLY signal of what the user is doing —
        # without it the dashboard shows undifferentiated "excel"/"outlook" rows. Capture reads
        # it and redaction has already replaced any sensitive title with "[redacted]" by now.
        self.window_title = getattr(sample, "window_title", None)
        self.is_meeting = is_meeting
        self.start_ts = _iso(sample.ts)
        self.active_ms = self.idle_ms = self.key = self.mouse = self.dist = 0

    def _close(self) -> dict:
        if self.mode == "idle":
            ev = C.ActivityEvent(
                ts=self.start_ts, app=self.app or "", window_title=None, domain=None,
                sub_category=C.IDLE_CATEGORY, category_code=C.CoarseClass.IDLE.value,
                state=C.ActivityState.IDLE.value, active_ms=0, idle_ms=self.idle_ms,
                is_meeting=False)
        else:
            ev = C.ActivityEvent(
                ts=self.start_ts, app=self.app or "", window_title=self.window_title,
                domain=self.domain, url=getattr(self, "url", None),
                sub_category=self.sub, category_code=C.coarse_of(self.sub).value,
                state=C.ActivityState.ACTIVE.value, active_ms=self.active_ms, idle_ms=0,
                is_meeting=self.is_meeting, key_count=self.key, mouse_count=self.mouse,
                mouse_distance_px=self.dist)
        self._reset_acc()
        return C.to_wire(ev)


# --------------------------------------------------------------------------- #
# Runtime loop (best-effort; not part of the unit-tested surface)
# --------------------------------------------------------------------------- #


DEFAULT_WH = {"work_start": 8, "work_end": 18, "work_days": [0, 1, 2, 3, 4], "poll_ms": CFG["poll_ms"]}

# Force-close the open segment into the outbox at least this often. Without it, a long
# single-app focus never emits (a segment only closes on an app/URL change or idle flip),
# and an abrupt process kill (logoff/shutdown send an UNCATCHABLE terminate on Windows —
# no graceful flush) loses the whole open segment. Checkpointing bounds that loss and makes
# data land during steady work. The server's rollup sums the chunks, so granularity is fine.
SEGMENT_CHECKPOINT_S = 60

# Liveness heartbeat: the run loop touches this file every iteration. The watchdog treats a
# stale heartbeat (older than its threshold) as a hung agent and force-restarts it, even
# though the process is technically alive (Root Cause C). Kept next to the exe/config.
HEARTBEAT_FILE = "agent_heartbeat"


HEALTH_EMIT_S = 300   # emit a server-visible AgentHealthEvent + drain the outbox this often


def touch_heartbeat() -> None:
    """Update the heartbeat file's mtime. Best-effort — a failure here must never break the
    loop, so it swallows everything."""
    try:
        with open(data_path(HEARTBEAT_FILE), "w") as f:
            f.write(str(int(time.time())))
    except Exception:
        pass


def within_work_hours(now: dt.datetime, wh: dict) -> bool:
    """Honor the dashboard-set tracking window — day-of-week + start/end hour."""
    return now.weekday() in wh["work_days"] and wh["work_start"] <= now.hour < wh["work_end"]


def capped_interval(elapsed_s: float, poll_s: float) -> float:
    """Clamp the time attributed to one sample. `interval = now - last` normally equals the
    poll period, but if the process was SUSPENDED (laptop sleep/hibernate, the outside-hours
    sleep loop, machine wake) the wall clock jumps forward by minutes/hours. Counting that gap
    as active work produced absurd 100+ hour segments. A real sample covers at most a few poll
    periods; anything larger is a resume gap → attribute only one poll period (the person was
    away, not working)."""
    if elapsed_s <= 0:
        return poll_s
    return min(elapsed_s, poll_s * 3)


def run_agent(server_url: str, token: str, username: str,
              poll_s: float | None = None, ship_every: int = 12):  # pragma: no cover
    from agent.shipper import Shipper, get_config
    wh = get_config(server_url, token) or dict(DEFAULT_WH)
    poll_s = poll_s or wh.get("poll_ms", CFG["poll_ms"]) / 1000.0
    full_url = bool(wh.get("full_url", False))
    capture = cap.make_capture(allow_full_url=full_url)
    outbox = buffer.Outbox(data_path("agent_outbox.db"))  # absolute — logon task CWD is unwritable
    shipper = Shipper(server_url, token, username)
    seg = Segmenter(allow_full_url=full_url)
    outbox.enqueue(C.to_wire(C.AttendanceEvent(ts=_iso(time.time()),
                                               subtype=C.AttendanceSubtype.LOGON.value)))
    last = time.time()
    last_cfg = time.time()
    last_checkpoint = time.time()
    last_health = 0.0     # force a health emit on the first ship
    ticks = 0
    print(f"agent running for {username} -> {server_url}  (hours {wh['work_start']}:00–{wh['work_end']}:00)")
    try:
        while True:
            # Liveness heartbeat FIRST, every iteration (incl. outside work hours) — proves the
            # loop is actually turning. The watchdog restarts the agent if this file goes stale
            # even though the process is alive, catching a HUNG agent (Root Cause C).
            touch_heartbeat()
            now = dt.datetime.now()
            if time.time() - last_cfg > 600:           # refresh work-hours every 10 min
                try:
                    nc = get_config(server_url, token)
                    if nc:
                        wh = {**DEFAULT_WH, **nc}       # guard: partial config can't KeyError the loop
                        full_url = bool(wh.get("full_url", False))
                except Exception as e:
                    log.warning("config refresh failed: %s", e)
                last_cfg = time.time()
            # Heartbeat-to-SERVER + drain, on a time cadence REGARDLESS of work hours (Root
            # Cause B + D): emit an AgentHealthEvent so "agent alive" and clock-skew are
            # observable server-side, and flush the outbox so buffered events don't sit
            # undelivered until the agent is simultaneously in-hours AND online.
            if time.time() - last_health > HEALTH_EMIT_S:
                try:
                    outbox.enqueue(C.to_wire(C.AgentHealthEvent(
                        ts=_iso(time.time()), agent_version=AGENT_VERSION,
                        buffer_depth=outbox.depth(), clock_skew_s=shipper.clock_skew_s)))
                    _flush(outbox, shipper)
                except Exception as e:
                    log.warning("health/flush failed: %s", e)
                last_health = time.time()
            if not within_work_hours(now, wh):          # outside business hours -> don't track
                time.sleep(30)
                continue
            try:
                s = capture.sample()
                if s is not None:
                    s = redaction.redact_sample(s, allow_full_url=full_url)
                if s is not None:
                    elapsed = time.time() - last
                    interval = capped_interval(elapsed, poll_s)   # capped: for active time
                    last = time.time()
                    # idle span books the REAL elapsed (bounded to a sane ceiling), so a long
                    # away/asleep gap is recorded as idle, not clamped to one poll (Root Cause E).
                    idle_interval = min(elapsed, 30 * 60)
                    for ev in seg.feed(s, interval, idle_interval_s=idle_interval):
                        outbox.enqueue(ev)
            except Exception as e:           # one bad tick must never kill the agent
                log.warning("capture tick failed: %s", e)
            ticks += 1
            # Periodically checkpoint the open segment so its data lands even during a
            # long single-app focus and survives an abrupt kill (see SEGMENT_CHECKPOINT_S).
            if time.time() - last_checkpoint > SEGMENT_CHECKPOINT_S:
                for ev in seg.flush():
                    outbox.enqueue(ev)
                last_checkpoint = time.time()
            if ticks % ship_every == 0:
                try:
                    _flush(outbox, shipper)
                except Exception as e:
                    log.warning("flush failed (will retry): %s", e)
            time.sleep(poll_s)
    except KeyboardInterrupt:
        for ev in seg.flush():
            outbox.enqueue(ev)
        _flush(outbox, shipper)


def _flush(outbox, shipper):  # pragma: no cover
    batch = outbox.pull(200)
    if not batch:
        return
    try:
        shipper.post([ev for _, ev in batch])
        outbox.ack([i for i, _ in batch])
    except Exception as e:
        print("ship failed, will retry:", e)  # buffered, survives offline
