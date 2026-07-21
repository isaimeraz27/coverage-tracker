# Smart Screenshot Capture — Implementation Plan

> **For agentic workers:** Implement this plan **task-by-task** (subagent-driven development).
> Each task is TDD: write the failing test → confirm it fails → implement → confirm it passes →
> run the full suite → commit. Steps use checkbox (`- [ ]`) syntax. Do **not** start a task
> before the previous one's full suite is green.

**Spec:** [`../specs/2026-07-06-smart-screenshot-capture-design.md`](../specs/2026-07-06-smart-screenshot-capture-design.md)

**Goal:** Capture screenshots only at review-worthy moments (sustained distraction), never of
customer data, gated + rate-limited + deduped, blurred-by-default with audited reveal — and
prove the *when* logic before any pixel is grabbed.

**Architecture:** Category-driven eligibility. The server derives a flat `capture_rules` list
(app/domain → `never|eligible|blur`) from the taxonomy × a new per-category `capture_policy`,
and ships it — plus thresholds — to the agent over the existing config channel
(`agent/shipper.py`). A **pure** decision engine on the agent (`agent/screenshot_policy.py`)
answers "capture now?" from already-available signals. Capture itself (GDI grab + WIC encode)
sits behind a `MockScreenshotCapture` so the whole pipeline is testable off-Windows; real
pixel capture is Windows-only (like the existing `WindowsCapture`). The server blob/metadata
ingest + retention purge already exist and are reused.

**Tech stack:** Python stdlib (`http.server` + `sqlite3`, `ctypes` on the agent), React + Vite
+ TypeScript + Tailwind. Tests: `python3 -m unittest discover -s tests` (125 green at baseline).

**Guardrail invariants (must hold after every task):**
- Fail closed: unknown/unmatched foreground → `never`.
- No pixel capture path runs unless `screenshots.enabled` AND host at-rest encryption is on.
- The pure engine imports no Win32 and does no I/O.
- Coaching/verdict gates untouched.

---

## Phase 1 — the brain (fully testable off-Windows)

## Task 1: Capture policy — config keys + per-category policy + server resolver

**Files:**
- Modify: `shared/contracts.py` (CONFIG_DEFAULTS additions; a `CapturePolicy` enum)
- Modify: `server/db.py` (add `capture_policy` column to `category`; default `'never'`)
- Modify: `server/migrations.py` (numbered migration adding the column)
- Modify: `server/taxonomy.py` (resolver: emit flat `capture_rules` from rules × policy)
- Test: `tests/test_screenshot_policy_server.py` (NEW)

- [ ] **Step 1 — failing test.** New `tests/test_screenshot_policy_server.py`: seed a taxonomy
  where `youtube.com`→`social` (policy `eligible`) and `app.ezlynx.com`→`carrier_portal`
  (policy `never`); assert the resolver returns a rule list marking `youtube.com` eligible,
  `app.ezlynx.com` never, and that an unmatched domain resolves to `never` (fail closed).
  Also assert the migration adds `capture_policy` with default `'never'`.
- [ ] **Step 2 — run, confirm fail** (`ModuleNotFoundError`/missing column/attr).
- [ ] **Step 3 — implement.**
  - `contracts.py`: `class CapturePolicy(str, Enum): NEVER/ELIGIBLE/BLUR`; add CONFIG_DEFAULTS
    keys from the spec (`screenshots.mode`, `.cooldown_s`=300, `.max_per_hour`=6,
    `.distraction_trigger_s`=90, `.backstop_interval_s`=1200, `.downscale_px`=1280,
    `.capture_meetings`=False, `.blur_default`=True).
  - `db.py` + `migrations.py`: numbered migration `ALTER TABLE category ADD COLUMN
    capture_policy TEXT NOT NULL DEFAULT 'never'`.
  - `taxonomy.py`: `capture_rules(conn) -> list[{match, kind, policy}]` joining taxonomy rules
    to their category's `capture_policy`; helper `resolve_capture_policy(foreground, rules)`
    that returns `never` when nothing matches.
- [ ] **Step 4 — run, confirm pass.**
- [ ] **Step 5 — full suite** `python3 -m unittest discover -s tests` (125 + new, all green).
- [ ] **Step 6 — commit** `feat(server): per-category capture policy + capture_rules resolver`.

## Task 2: Pure capture-decision engine + exhaustive tests

**Files:**
- Create: `agent/screenshot_policy.py` (pure; no Win32, no I/O)
- Test: `tests/test_screenshot_decision.py` (NEW)

- [ ] **Step 1 — failing test.** `tests/test_screenshot_decision.py` — table-driven cases:
  - GATES → `None`: idle; screen_locked; paused; outside work hours/days; foreground policy
    `never`; unknown/unmatched foreground; `is_meeting` w/ `capture_meetings=False`; cooldown
    active; hourly cap reached; `enabled=False`; role opted out.
  - TRIGGER T1 fires exactly once: eligible/off-role category held ≥ `distraction_trigger_s`
    returns `CaptureReason.DISTRACTION`; at threshold−1s returns `None`; a second call within
    the same episode/cooldown returns `None`.
  - BLUR policy foreground still captures (reason set, `blur=True` carried on result).
- [ ] **Step 2 — run, confirm fail** (`ModuleNotFoundError`).
- [ ] **Step 3 — implement `agent/screenshot_policy.py`:**
  - `@dataclass CaptureState` (foreground_policy, category, seconds_in_category, idle,
    screen_locked, is_meeting, paused, now (dt), last_shot_ts, shots_this_hour, enabled,
    role_opt_out, work_hours, cfg).
  - `class CaptureReason(str, Enum): DISTRACTION/WORKFLOW/BACKSTOP`.
  - `decide(state) -> Optional[Decision]` implementing gates → triggers per spec §1; return a
    small `Decision(reason, blur)` or `None`. Cooldown/cap read from `state.cfg`.
- [ ] **Step 4 — run, confirm pass.**
- [ ] **Step 5 — full suite** all green.
- [ ] **Step 6 — commit** `feat(agent): pure screenshot capture-decision engine + tests`.

---

## Phase 2 — capture pipeline (MockCapture-testable; real grab Windows-only)

## Task 3: Screenshot capture backend (grab + encode + phash) behind a mock

**Files:**
- Create: `agent/screenshot.py` — `WindowsScreenshot` (ctypes GDI + WIC encode) |
  `MockScreenshot` (returns a synthetic frame); `phash(img_bytes)`; `downscale`.
- Test: `tests/test_screenshot_capture.py` (NEW) — uses `MockScreenshot` only.

- [ ] **Step 1 — failing test.** Mock backend produces bytes + dims + phash; two identical
  synthetic frames yield the same phash (dedup hook); a shifted frame yields a different one.
- [ ] **Step 2/3 — implement** with a `Capture` protocol; real `WindowsScreenshot` guarded by
  `sys.platform` and documented "untested off-Windows"; `MockScreenshot` for tests. Encode via
  WIC through `ctypes` (no third-party dep); phash on an 8×8 grayscale downscale (stdlib only).
- [ ] **Step 4/5 — pass + full suite.**
- [ ] **Step 6 — commit** `feat(agent): screenshot capture backend (GDI/WIC) + Mock + phash`.

## Task 4: On-device redaction pass for frames

**Files:** Modify `agent/redaction.py` (+ its test) — `redact_frame(frame, policy)`; `blur`
policy blurs full frame; sensitive-app foreground → drop; uncertainty → drop.

- [ ] TDD: blur policy returns a blurred (changed) frame; `never`/sensitive returns `None`
  (dropped); pass-through for eligible. Full suite green. Commit
  `feat(agent): on-device screenshot redaction`.

## Task 5: Wire capture into the agent loop (gated) + outbox/ship

**Files:** Modify `agent/agent.py` (poll loop calls `screenshot_policy.decide`, then
capture→redact→dedup→buffer), `agent/buffer.py`/`agent/shipper.py` if needed. Test: extend the
wire/e2e test to run a `MockScreenshot` through decide→buffer→ship→ingest and assert a
`screenshot` row + blob land, and a duplicate frame is dropped.

- [ ] TDD via simulator/mock (no Windows). Full suite green. Commit
  `feat(agent): gated screenshot capture wired into the poll loop`.

---

## Phase 3 — server read surface

## Task 6: Authenticated screenshot read endpoint + audit-on-view

**Files:** Modify `server/api.py` — `GET /api/v1/screenshots/<image_id>`: RBAC (manager must be
scoped to that person), stream the blob, **write an `audit_log` row per view**; add `reason`
(+ optional `category_fk`) to the metadata insert + a migration. Modify `server/db.py`/
`migrations.py`. Test: `tests/test_screenshot_api.py` (NEW) using the live-server test pattern.

- [ ] TDD: out-of-scope manager → 403 (no audit leak); in-scope manager → 200 + bytes + exactly
  one new `audit_log` row; unknown id → 404. Full suite green. Commit
  `feat(server): audited, RBAC-scoped screenshot read endpoint`.

---

## Phase 4 — dashboard (typecheck/build-testable; visual smoke)

## Task 7: Person-page screenshot filmstrip (blurred, click-to-reveal)

**Files:** Modify `web/src/lib/api.ts` (types + `screenshots` fetch), `web/src/pages/Person.tsx`
(a `<ScreenshotStrip>`: thumbnails under the hourly timeline, blurred until reveal; reveal
calls the read endpoint). Employee self-view respected by the server scope.

- [ ] `npx tsc --noEmit && npm run build` clean. Manual smoke via `preview_start` + seeded demo
  (enable screenshots, inject a couple of mock rows). Commit
  `feat(web): person-page screenshot filmstrip with audited reveal`.

## Task 8: Settings + consent + visibility

**Files:** `web/src/pages/Settings.tsx` (screenshot controls: enable, mode, cooldown,
thresholds, per-role opt-out, retention view + purge-now), `web/src/pages/admin/TaxonomyRules.tsx`
(per-category `capture_policy` control), install `install.ps1` consent line + agent tray
indicator (Windows-only, documented). 

- [ ] Typecheck/build clean; server settings round-trip test. Commit
  `feat: screenshot settings, per-category policy UI, consent + tray indicator`.

---

## Phase 5 — verification

## Task 9: Full verification + docs

- [ ] Full suite green (`python3 -m unittest discover -s tests`).
- [ ] `grep` guardrail check: pure engine imports no `ctypes`; no capture path callable when
  `enabled=False`; fail-closed default confirmed.
- [ ] Update `README.md` M6 screenshot row + `docs/WINDOWS_TEST.md` with the real-capture manual
  test (encode time, memory, focused-monitor correctness).
- [ ] Local smoke: seeded demo, screenshots enabled, filmstrip renders blurred, reveal writes an
  audit row. Commit `docs: screenshot feature status + Windows capture test notes`.

---

## Self-review notes

- **Spec coverage:** §Core-principle → Task 1 (policy) + Task 2 (fail-closed gate). §1 engine →
  Task 2. §2 pipeline → Tasks 3–5. §4 server read/audit → Task 6. §5 viewer → Task 7. §6
  settings/consent → Task 8. Concern→mitigation map enforced by the guardrail invariants.
- **Off-Windows testability:** every task except real GDI/WIC grab and the tray indicator is
  unit/integration tested here via `Mock*` backends; those two are marked Windows-only and
  covered by `docs/WINDOWS_TEST.md` manual steps.
- **Deferred:** T2 workflow trigger and T3 backstop (spec §3) are out of this plan's critical
  path; the engine leaves reasons/hooks in place but only T1 is wired.
- **Encryption gate:** Task 6 stores blobs as today (host-level at-rest per project stance);
  enabling capture in production requires the host encryption precondition (Task 9 docs).
