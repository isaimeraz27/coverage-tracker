# Smart screenshot capture

**Date:** 2026-07-06
**Status:** draft — pending approval
**Owner:** Efra / Isa

## Goal

Give managers **visual evidence behind a flag** and a **training record of real work**, by
capturing screenshots *only at moments worth reviewing* — never on a fixed clock, and never
of customer data.

The product is a disclosed employee-monitoring tool for a Miami/Colombia insurance agency,
governed by Colombia's **Ley 1581** + US monitoring law. Screenshots are the single
highest-risk feature in the tool, because a raw frame captures whatever is on screen —
including **customer PII** (names, DOBs, SSNs, policy/health data). This design's central
premise is that the capture *policy*, not post-hoc redaction, is what keeps that data out of
storage in the first place.

The server half of this pipeline already exists but is **dormant** (`screenshots.enabled:
False`): the `screenshot` table (`server/db.py`), the ingest branch for
`EventKind.SCREENSHOT`, and the blob endpoint `POST /api/v1/screenshots` (`server/api.py`).
This spec re-enables and completes it with a smart capture policy and the guardrails that
make it defensible.

## Core principle — capture the distraction, not the customer data

Every window is already classified into a **taxonomy category**. We hang capture eligibility
off the category, so the frames we keep are low-PII *by construction*:

- **Distraction / general-web categories** (social, video, news) → `eligible`. Low PII risk;
  this is the evidence you actually want behind a distraction flag.
- **Customer-data tools** (`carrier_portal`, `ams`, `rating`, and any category holding client
  records) → `never`. These are the SSN/DOB/policy screens. Training signal for these comes
  from **workflow metrics** (duration, tool-switches, re-opens) and the title timeline — not
  pixels.
- **Unknown / unclassified foreground** → `never`. If the agent can't confidently name what's
  on screen, it does not shoot. **Fail closed.**
- **Sensitive apps** (banking/health/identity/password managers, per the existing
  `agent/redaction.py` set) → `never`, unconditionally, regardless of category.

Redaction becomes a *second* layer on top of this allow-list, not the thing we rely on.

## Scope

1. **Per-category capture policy** — `never | eligible | blur`, configured on the Taxonomy
   admin page and pushed to the agent.
2. **Pure capture-decision engine** — gates + triggers + cooldown, deterministic and
   unit-tested off-Windows.
3. **Agent capture module** — Windows GDI grab via `ctypes`, OS-codec (WIC) encode, phash,
   behind the decision engine; `MockCapture` backend for tests.
4. **On-device redaction pass** — reuse/extend `agent/redaction.py`.
5. **Server read surface** — authenticated screenshot fetch + **audit-on-view**.
6. **Viewer UI** — blurred-by-default filmstrip on the person page, click-to-reveal.
7. **Consent + visibility** — screenshot line in the install "I agree" gate, tray indicator
   on capture, employee self-view.
8. **Settings** — enable, per-role opt-out, mode, cooldown, trigger thresholds.

**Out of scope:** continuous/video capture; OCR/keyword extraction from images; cloud/object
storage (local disk + retention purge is sufficient at current scale); changing the scoring
engine; reviving the unwired workflow-detection UI (the workflow-step trigger below depends
on it and is therefore deferred — see §3).

---

## 1. Capture-decision engine (the brain)

A pure module — no Win32, no I/O — so it is fully unit-testable off-Windows, matching the
segmenter's pure/tested pattern. It answers one question per poll tick: *should we capture
right now, and why?*

```
decide(state) -> None | CaptureReason
```

`state` carries only already-available signals: foreground category + capture policy, idle
flag, lock flag, is_meeting, paused flag, local time, seconds-in-current-category, last-shot
timestamp, shots-this-hour.

### Hard gates — return None (never capture) if ANY:
- `idle` or `screen_locked` or `paused`
- outside `work_start`/`work_end` / `work_days`
- foreground policy is `never` (customer-data / unknown / sensitive app)
- `is_meeting` and not `screenshots.capture_meetings` (default off)
- cooldown active: `now - last_shot < screenshots.cooldown_s`
- rate cap hit: `shots_this_hour >= screenshots.max_per_hour`
- `screenshots.enabled` false, or the person's role is opted out

### Triggers — if not gated, capture when ONE fires:
| # | Trigger | Condition | Why | Cap |
|---|---------|-----------|-----|-----|
| T1 | **Sustained distraction** *(primary)* | eligible/off-role category held ≥ `screenshots.distraction_trigger_s` (default 90s) | evidence behind the distraction flag | 1 / episode |
| T2 | **Workflow step** *(deferred, §3)* | a detected quote-workflow crosses a defined step, step category policy ≠ `never` | training record of the process | few / quote |
| T3 | **Active backstop** *(off by default)* | active, no shot in `screenshots.backstop_interval_s` (default 1200s) | coverage so it isn't only bad moments | 1 / interval |

`decide` returns the winning `CaptureReason` (`distraction | workflow | backstop`), stored on
the event so the viewer can label *why* each shot exists.

## 2. Agent capture + ship

Runs only when `decide` says yes.

1. **Grab** the focused monitor via GDI `BitBlt` (`ctypes`) — not all monitors. (`agent/capture.py`, alongside `WindowsCapture`/`MockCapture`.)
2. **Redact on-device** (`agent/redaction.py`): if policy is `blur`, blur the frame (or the
   sensitive region); on any uncertainty, **drop the shot**.
3. **Downscale** to `screenshots.downscale_px` (default 1280w) and **encode JPEG via WIC**
   (the OS codec, through `ctypes` — no third-party dep on the agent; avoids the pure-Python
   encode trap).
4. **phash** the thumbnail; if within a small Hamming distance of the last *kept* frame,
   discard (idle/steady screen → nothing shipped).
5. **Buffer** into the offline SQLite outbox (`agent/buffer.py`) → **ship** gzipped with the
   agent token (`agent/shipper.py`): metadata event (`EventKind.SCREENSHOT`) + blob to
   `POST /api/v1/screenshots`.

Capture rules (per-category policy, thresholds, mode) are pulled from the dashboard over the
**same config channel `agent/shipper.py` already uses** for work-hours + poll interval.

## 3. Workflow-step trigger (deferred)

T2 depends on workflow/task detection, which was **unwired from the UI** in the 2026-06-09
person-page spec (engine retained at `insights/workflows.py::detect_tasks`, but not surfaced).
Because live capture needs a *real-time* step signal on the agent — and detection currently
runs server-side, retroactively — T2 is **deferred to a later phase**. Ship T1 (distraction)
first; it has no such dependency. Revisit T2 only if/when workflow detection is revived and a
lightweight real-time step signal can be pushed to the agent.

## 4. Server storage + read surface

- **Metadata + blob**: already implemented (`screenshot` table; `POST /api/v1/screenshots`
  saves to `SCREENSHOT_DIR`). Add columns if needed: `reason` (trigger), `category_fk`.
- **At-rest encryption**: the blob store currently writes plaintext (`encrypted=0`) — the AES
  step is a documented stub (no stdlib AES). Per the project's stance (README: at-rest
  encryption is **host-level**, like TLS), the requirement is: **screenshots do not enable
  until the dashboard host is on an OS-encrypted volume.** This gates the feature.
- **Read endpoint** *(new)*: `GET /api/v1/screenshots/<image_id>` — manager-scoped
  (RBAC: only managers who can see that person), streams the blob, and **writes an
  `audit_log` row on every view** (who viewed whose screenshot, when).
- **Retention**: already enforced — `RETENTION_DAYS["screenshots"] = 7` (hard cap 14),
  purged nightly by `purge_expired` (`server/db.py`) via the 24h daemon. No change needed;
  surface it in Settings (see §6).

## 5. Viewer UI (person page)

- A **filmstrip** row: thumbnails in time order, aligned under the existing "Activity by
  hour" timeline, each tagged with its `reason` (distraction / workflow / backstop).
- **Blurred by default** (`screenshots.blur_default: true`); click to reveal → calls the read
  endpoint → server records the audit view.
- Empty state when screenshots are disabled or none captured.
- **Employee self-view**: a person authenticated as themselves sees only their own strip.

## 6. Settings + consent

- **Settings → Screenshots**: `enabled`, `mode` (`off | triggered | triggered+backstop`),
  `cooldown_s`, `max_per_hour`, `distraction_trigger_s`, `backstop_interval_s`,
  `capture_meetings`, per-role opt-out, and a read-only view of the retention window with a
  **"purge now"** action.
- **Consent**: add an explicit screenshot line to the install `install.ps1` "I agree" gate;
  the agent passes the ack (existing consent/ack data layer). **Tray indicator** flashes on
  each capture — capture is visible, never covert.

## Config keys (extend `shared/contracts.py`)

```python
# CONFIG_DEFAULTS additions (existing: screenshots.enabled=False, screenshots.interval_s=600)
"screenshots.mode": "off",              # off | triggered | triggered+backstop
"screenshots.cooldown_s": 300,          # min gap between shots (rate limit)
"screenshots.max_per_hour": 6,          # hard hourly cap
"screenshots.distraction_trigger_s": 90,# T1 sustained-distraction threshold
"screenshots.backstop_interval_s": 1200,# T3 (replaces bare interval_s semantics)
"screenshots.downscale_px": 1280,       # longest edge before encode
"screenshots.capture_meetings": False,  # never shoot during conferencing by default
"screenshots.blur_default": True,       # viewer blurs until an audited reveal
# per-category: capture_policy in {never, eligible, blur}  (taxonomy/category model + Taxonomy page)
# per-role:     screenshots_opt_out boolean               (role settings)
# RETENTION_DAYS["screenshots"] = 7 (cap 14) already present — unchanged.
```

## Concern → mitigation map

| Concern (raised in design) | Mitigation in this spec |
|---|---|
| Customer PII / regulated data in frames | Category allow-list (§Core principle): customer-data & unknown = `never`; only low-PII moments eligible; 7-day retention caps exposure |
| Redaction is best-effort | Redaction is a *second* layer; primary safety is "only capture known-safe categories"; uncertainty = drop |
| Trust / "camera" feeling | Tray indicator on capture, blur-by-default + **audited** reveal, employee self-view, per-role opt-out, no ranking/discipline endpoint |
| At-rest encryption stub (plaintext blobs) | Feature gated on host-level OS-disk encryption (project's documented stance); encryption precedes capture in build order |
| Pure-Python encode / Windows-only testability | WIC OS codec (zero agent deps); decision engine is pure + tested off-Windows; `MockCapture` + `tools/live_agent.py` exercise the pipeline without Windows |

## Build order (guardrails before capture goes live)

1. Confirm host-level at-rest encryption requirement (deploy runbook + startup check).
2. Per-category capture policy + push over the `shipper.py` config channel.  ← **start here**
3. Pure capture-decision engine + unit tests (gates, T1, cooldown, rate cap).  ← **start here**
4. Agent capture module (GDI + WIC + phash) behind the engine; `MockCapture` tests.
5. On-device redaction pass.
6. Server read endpoint + RBAC scope + audit-on-view.
7. Viewer filmstrip UI + reveal.
8. Settings + consent (install gate line, tray indicator, per-role opt-out).

Phase 1 = steps 2–3 (no pixels captured; proves the "when" logic). T2 (workflow) and T3
(backstop) are follow-ons.

## Testing

- **Decision engine**: table-driven `unittest` cases for every gate and trigger — idle/locked/
  paused/off-hours skip; `never`-policy skip; unknown-category skip; cooldown & hourly cap;
  T1 fires exactly once per episode; boundary at `distraction_trigger_s`.
- **Pipeline (no Windows)**: `MockCapture` frame → redaction → phash dedup → outbox → shipper
  → ingest, asserting a metadata row + blob land and a duplicate frame is dropped.
- **Server**: read endpoint RBAC (out-of-scope manager gets 403) and that a successful view
  writes an `audit_log` row.
- **Real capture**: manual, on a Windows host per `docs/WINDOWS_TEST.md` (encode time, memory,
  file size, correct focused-monitor grab).

## Open decisions

1. **Blur implementation** for `blur` categories — full-frame blur vs. region blur (needs the
   window rect). Start full-frame; region is a later refinement.
2. **T2 revival** — only if workflow detection returns to the UI and a real-time step signal
   is feasible on the agent.
3. **Backstop default** — recommend shipping T3 **off**; enable per-agency after a coaching-
   culture conversation.
