# Coverage Tracker — dashboard UI redesign (Stripe-style)

Date: 2026-07-21
Status: approved, ready for implementation plan
Scope: front-end only (`web/`). No server, agent, or API changes.

## Problem

The current dashboard works but is not intuitive at a glance:

- **The Floor** (`web/src/pages/Overview.tsx`) stacks three vertical lanes
  ("Worth a check-in" / "On track" / "Not enough signal") of near-identical
  cards. Everything competes equally, so a manager can't answer "who do I look
  at right now" in one glance.
- **Jargon leaks into the UI**: "adherence", "distract_ratio", "engagement
  (context, not score)", "compound signal fired", "Not enough signal".
- **The Person page** (`web/src/pages/Person.tsx`) is a wall of numbers — a
  7-row metric card plus a second metrics card plus breakdown plus flags. It
  shows "all the stats" rather than "the story of the day".
- **No sense of _now_** — it polls every 20s but never shows who is active this
  second or when each person was last seen.
- Navigation (admin links) is crammed into the top masthead, competing with
  content.

## Goal

Rework the **information layout and language** into a calm, scannable,
Stripe-dashboard-style experience. Keep the Coverage brand (gold `#D4AF37`,
ink `#0D0D0D`, Playfair serif + Montserrat sans) and the existing data/API
contract. Glance-first Floor; the full coaching story one click deeper on the
Person page.

Reference studied live: the Stripe dashboard (left sidebar, "Today" hero +
sparkline, "Your overview" metric-tile grid, segmented status bars, clean list
rows with "Updated X ago", muted palette + one accent, everything links to
detail).

## Non-goals

- No backend/API changes. Every value rendered already exists in the
  `Overview` / `Card` / `Person` / `PersonInsight` types in `web/src/lib/api.ts`.
- No new data collection, no new endpoints, no schema changes.
- Not touching the agent, server, taxonomy, or insights engine.
- The `feat/smart-screenshots` branch (unmerged) is out of scope here; this
  work targets `main`.
- No new npm UI libraries — stay with React 18 + React Router + Tailwind +
  hand-rolled SVG, matching the current zero-dependency approach.

## Design decisions (locked with user)

1. **Primary user**: both accountability (Lester) and coaching (managers), but
   **glance-first** — the Floor optimizes for a 5-second read; depth lives on
   the Person page.
2. **Scope**: rethink the layout (arrangement + language), keep brand + API.
3. **Reference aesthetic**: Stripe dashboard.
4. **Roster density**: rich rows — per-person mini day-bar + a plain-language
   reason line (~5 people per screen). Coverage's team is small (~8).
5. **Person page**: full story-first redesign (headline day summary → timeline →
   where-the-time-went → collapsible raw details).

## Architecture

Same SPA, same routes, same `api` client. Introduce a shared **app shell** and a
small set of **presentational components**, then rebuild the two main pages on
top of them. Admin pages get the new shell for free (sidebar + header) but their
internals are otherwise unchanged this round.

### New / changed files

```
web/src/
  components/
    AppShell.tsx        NEW  — sidebar + top bar + <Outlet/> content area
    Sidebar.tsx         NEW  — vertical nav (Floor/People/Roles/Machines/Settings)
    TopBar.tsx          NEW  — page title, live pill, day nav, mode chip, account
    KpiTile.tsx         NEW  — Stripe "overview" tile: label, big number, delta line
    DayBar.tsx          NEW  — segmented productive/meeting/distracting/idle bar
    Sparkline.tsx       NEW  — tiny inline area chart (SVG); built now, wired
                                when an intraday series exists (hero omits it this round)
    Avatar.tsx          NEW  — initials circle, deterministic tint by name
    Delta.tsx           NEW  — "▲ 4 pts" / "▼ 19" trend chip, semantic color
    ScoreDonut.tsx      KEEP — unchanged; still used on the Person page header
    Masthead.tsx        REMOVE — replaced by Sidebar + TopBar
  pages/
    Overview.tsx        REWRITE — hero band + KPI tiles + sortable roster table
    Person.tsx          REWRITE — story-first layout
  lib/
    format.ts           NEW  — plain-language helpers (reason line, "seen" label,
                                hours/pct formatting moved out of page files)
  index.css             EDIT — add roster/tile utility classes; keep live-dot
  tailwind.config.js    KEEP — brand tokens already correct
```

Routing (`main.tsx`) changes so the authed routes render inside `AppShell`
(nested routes with a layout element + `<Outlet/>`), instead of each page
rendering its own `<Masthead/>`.

### Component responsibilities (isolation)

Each is small, pure, and independently testable — given props, renders; no data
fetching inside presentational components.

- **AppShell** — owns the two-column layout (fixed sidebar + scrolling content),
  renders `<Sidebar/>`, `<TopBar/>` (via props/context for title + right slot),
  and `<Outlet/>`. Knows nothing about tracker data.
- **Sidebar** — static nav list; highlights the active route (`useLocation`).
  Admin-only links hidden for managers (reuse `useAuth().me.role`, same rule as
  today's Masthead).
- **TopBar** — accepts `title`, optional `right` slot (day nav / live pill),
  `mode`; renders account + sign-out (logic lifted from Masthead).
- **KpiTile** — `{ label, value, sub? }`. Pure.
- **DayBar** — `{ buckets: {on_task, meeting, distract, idle}, width? }`.
  Renders the 4-segment bar from a bucket object. Pure. Used in each roster row
  and (larger) on the Person page.
- **Sparkline** — `{ points: number[] }` → SVG area line. Pure.
- **Avatar** — `{ name }` → initials + deterministic background tint.
- **Delta** — `{ value, unit?, invert? }` → colored up/down chip; hides itself
  when value is ~0 (renders a neutral "•").

### Data → UI mapping (proof it needs no API change)

Floor hero + tiles, from `Overview.team` (`TeamRollup`):
- "Team on-task now" = `on_task_pct`; delta vs a computed baseline —
  **note**: `TeamRollup` has no baseline field, so the hero delta uses the
  per-person `coaching.baseline` averaged client-side, or is omitted if
  unavailable (no API change — degrade gracefully).
- "Active now" = `n_active` / `n_total`.
- "Worth a check-in" = `n_needs`.
- "Avg confidence" = `conf`.
- Hero sparkline: **the API does not currently return an intraday on-task
  series** (`buckets` are day totals, not time-resolved). Decision for this
  round: **omit the hero sparkline** and render the hero as the headline number
  + `Delta` only. The `Sparkline` component is still built (it's cheap and used
  nowhere else critical), so wiring a real intraday series later is drop-in. A
  server-side intraday series is explicitly a future addition, out of scope.

Roster rows, from `Overview.lanes.*` (`Card[]`), merged into one sorted list:
- Name + `Avatar`, `role`, live dot from `active`.
- Score + `Delta` from `score` and `coaching.trend`.
- `DayBar` from `buckets`.
- On-task % from `adherence`.
- "Seen" label: **`Card` has `active` but no `last_seen` timestamp.** Decision:
  show "now" when `active`, otherwise "—" (or a coarse "idle" from
  `low_conf`/flags). A precise "14m ago" needs a `last_seen` field — noted as a
  future API nicety, out of scope; the UI is built so adding it later is a
  one-line change.
- Reason line: derived client-side by `format.reasonLine(card)` from existing
  `flags` (highest-severity message), `coaching.attention_framing`, `low_conf`,
  and `buckets` (e.g. dominant distracting share). No new data.
- Sort key: `persist` / `attention` / low score → top; `low_conf` → bottom
  (dimmed). Purely client-side over the three existing lanes.

Person page, from `Person`:
- Headline day summary line: `format.daySummary(person)` from `insight` +
  `breakdown[0]` (all present).
- Timeline: existing `timeline.hours` → reuse current stacked-bar logic (moved
  into a component).
- "Where the time went": existing `breakdown` (expandable), largely as-is but
  restyled; the raw metric rows (`adherence`, `distract_ratio`, `focus_quality`,
  `engagement`, `present_s`, `meeting_s`, `idle_long_s`) move into a collapsible
  "Details" disclosure so the page leads with the story, not the stats.
- Flags: existing `insight.flags`, restyled as chips.

### Plain-language layer (`format.ts`)

Central place that turns metric names into manager-readable copy, so wording is
consistent and testable:
- `pct`, `hours` formatting (currently duplicated in the page files).
- `reasonLine(card)` → e.g. "34% distracting · reddit, youtube",
  "long idle gap 11:20–12:10", "steady · agency mgmt, email".
- `seenLabel(card)` → "now" / "—".
- `daySummary(person)` → one sentence describing the day.
- Label constants: "On-task" (not adherence), "Distracting" (not distract_ratio),
  "Focus", "Active input" (not engagement), "Worth a check-in" (not needs),
  "Not enough signal yet" (not lowconf).

### Visual system (ported from the approved mockup)

- **Sidebar**: ink `#0D0D0D` bg, gold active pill (`rgba(212,175,55,.14)` fill /
  `#F4D77A` text), muted `#c9c9c9` inactive. Coverage mark top-left.
- **Content**: `bg` `#F5F5F5` page, white `surface` cards, hairline `#e6e6e6`
  borders, 12px card radius.
- **Hero number**: Playfair 34px. Tile numbers 22px. Deltas: green `#1d7a3a` up,
  danger `#b00020` down, muted neutral.
- **DayBar palette** (already the Person page's timeline colors): productive
  `#D4AF37`, meeting `#F4D77A`, distracting `rgba(176,0,32,.55)`, idle `#cdcdcd`.
- **Attention rows**: 3px `#b00020` left border. **Low-confidence rows**:
  `opacity .62`, sorted last.
- One legend + "Coaching view — compared to each person's own baseline" footer,
  preserving the current coaching/evaluative framing (still driven by
  `team.mode`).

## Error handling

- Preserve the current model: `api` throws `ApiError`; `401` routes to `/login`
  (unchanged in `auth.tsx`). Page-level `err` state renders an inline danger
  message inside the shell (same as today), not a blank screen.
- Loading: the shell renders immediately; content area shows a lightweight
  skeleton/"Loading…" while the first fetch resolves (today it renders nothing).
- Empty day / no people: roster shows a friendly empty state ("No activity for
  this day yet.") instead of three "— none —" lanes.
- Graceful degradation for missing-but-desired fields (hero delta, precise
  "seen", intraday sparkline): render the reduced form, never error.

## Testing

- The repo tests are Python (`tests/`, pytest) against the server/agent — the
  web app currently has no JS test runner, and adding one is out of scope.
- Verification is **behavioral, via the running app** (per the repo's own "run
  it" flow + the `tools/live_agent.py` simulator):
  1. `cd web && npm install && npm run build` — must compile clean (tsc + vite).
  2. `python3 server/run.py`, complete first-run admin, issue an enrollment code.
  3. `python3 tools/live_agent.py --user sim_sam --code <CODE>` to stream a
     realistic day.
  4. Load the dashboard in the browser and confirm with the preview tools:
     Floor hero + tiles populate; roster sorts sim_sam appropriately; day-bar
     segments match; Person page tells the day's story; no console errors;
     responsive down to a narrow width; both coaching and evaluative modes read
     correctly.
- Pure helpers in `format.ts` are written to be trivially unit-testable if a JS
  runner is added later, but that is not required to land this.

## Rollout

- Single feature branch off `main` (e.g. `feat/dashboard-redesign`).
- `web/dist` is git-ignored and the CI builds the agent, not the web bundle, so
  no build artifacts are committed; the server serves whatever `web/dist` is
  built on deploy (see `docs/SERVER_DEPLOY.md`).
- Ship behind no flag — it's a straight visual replacement of the same routes.

## Open questions / future (explicitly out of scope now)

- `last_seen` timestamp per person → real "14m ago" (small server addition).
- Intraday on-task series → real hero sparkline.
- Team-trends-over-time page, search/filter (were offered under "full redesign +
  new views"; user chose layout-only).
