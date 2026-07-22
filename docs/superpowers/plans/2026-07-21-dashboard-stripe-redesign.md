# Coverage Tracker Dashboard Redesign — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the Coverage tracker's Floor and Person pages into a calm, scannable, glance-first dashboard modeled on Stripe, keeping the Coverage brand and the existing API — front-end only.

**Architecture:** Introduce a shared app shell (ink sidebar + top bar) and a set of small presentational components (KpiTile, DayBar, Sparkline, Avatar, Delta), plus a plain-language `format.ts` helper module. Convert routing from per-page `<Masthead/>` to a single layout route with `<Outlet/>`. Then rewrite `Overview.tsx` (hero + KPI tiles + one sortable roster) and `Person.tsx` (story-first) on top of those primitives.

**Tech Stack:** React 18, React Router v6, Tailwind CSS 3, hand-rolled SVG. Vite build, TypeScript. No new dependencies.

## Global Constraints

- **No new npm dependencies.** React 18 + react-router-dom v6 + Tailwind only. No chart/UI libraries.
- **No backend/API/agent changes.** Only files under `web/` change. Every rendered value must come from the existing `web/src/lib/api.ts` types.
- **Brand tokens are fixed** (already in `tailwind.config.js`): gold `#D4AF37`, gold-l `#F4D77A`, ink `#0D0D0D`, dark `#1F1F1F`, bg `#F5F5F5`, surface `#FFFFFF`, muted `#5a5a5a`, border `#e6e6e6`, danger `#b00020`, good `#1d7a3a`. Fonts: `font-serif` (Playfair Display), `font-sans` (Montserrat).
- **DayBar segment palette (must match the existing Person timeline):** productive `#D4AF37`, meeting `#F4D77A`, distracting `rgba(176,0,32,.55)`, idle `#cdcdcd`.
- **Plain language, sentence case.** UI copy: "On-task" not adherence, "Distracting" not distract_ratio, "Focus" not focus_quality, "Active input" not engagement, "Worth a check-in" not needs, "Not enough signal yet" not lowconf/lowconf lane. No "compound signal fired".
- **Local date, never UTC** for "today": use the existing `localDay` / `shiftLocalDay` from `lib/api.ts`. Do NOT introduce `new Date().toISOString()` for day math.
- **Preserve coaching/evaluative semantics** driven by `team.mode` / `insight.mode` — the redesign changes layout and wording, not the meaning.
- **Verification model (this repo has no JS test runner, and adding one is out of scope):** the compile gate is the test — every task must pass `cd web && npm run build` (which runs `tsc -b && vite build`) with zero errors. Pure logic in `format.ts` is additionally checked by a standalone Node assertion script (`web/src/lib/format.test.mjs`) run with `node`. Full behavioral verification (running server + `tools/live_agent.py` simulator + browser preview) happens once at the end (Task 12).

---

## File structure

```
web/src/
  components/
    AppShell.tsx        NEW  — two-column layout: <Sidebar/> + content w/ <Outlet/>
    Sidebar.tsx         NEW  — ink vertical nav, active-route highlight, admin-gated links
    TopBar.tsx          NEW  — title, live pill, right slot (day nav), mode chip, account/sign-out
    KpiTile.tsx         NEW  — {label, value, sub?} metric tile
    DayBar.tsx          NEW  — 4-segment bucket bar {buckets, width?}
    Sparkline.tsx       NEW  — SVG area line {points}; built now, wired later
    Avatar.tsx          NEW  — initials circle, deterministic tint {name}
    Delta.tsx           NEW  — trend chip {value, unit?, invert?}
    ScoreDonut.tsx      KEEP — unchanged, still used on Person header
    Masthead.tsx        DELETE — replaced by Sidebar + TopBar
  pages/
    Overview.tsx        REWRITE — hero band + KPI tiles + sortable roster
    Person.tsx          REWRITE — story-first
  lib/
    format.ts           NEW  — pct/hours + reasonLine/seenLabel/daySummary + LABELS
    format.test.mjs     NEW  — standalone node assertions for format.ts pure logic
  index.css             EDIT — add roster/tile component classes; keep live-dot/card
  main.tsx              EDIT — layout route with <Outlet/>
```

---

### Task 1: Plain-language format helpers (`format.ts`)

The one piece of pure, framework-free logic — built and checked first so every page can rely on consistent wording.

**Files:**
- Create: `web/src/lib/format.ts`
- Create: `web/src/lib/format.test.mjs`

**Interfaces:**
- Consumes: types `Card`, `Person` from `web/src/lib/api.ts` (import type only).
- Produces:
  - `pct(x: number): string` — `0.83` → `"83%"` (rounds).
  - `hours(secs: number): string` — `5400` → `"1.5h"`.
  - `LABELS` — a `Record<string,string>` const with the plain-language names.
  - `reasonLine(c: Card): string` — one plain-language phrase for a roster row.
  - `seenLabel(c: Card): string` — `"now"` when `c.active`, else `"—"`.
  - `daySummary(p: Person): string` — one sentence describing the day.
  - `rosterSortKey(c: Card): number` — lower = show higher (attention first, low-conf last).

- [ ] **Step 1: Write the pure helpers**

Create `web/src/lib/format.ts`:

```ts
// Plain-language + formatting layer for the dashboard. All pure functions —
// they turn API metric fields into manager-readable copy so wording is
// consistent across the Floor and Person pages (and unit-testable).
import type { Card, Person } from "./api";

export const pct = (x: number): string => `${Math.round(x * 100)}%`;
export const hours = (secs: number): string => `${(secs / 3600).toFixed(1)}h`;

// Manager-facing names. Never surface the raw metric identifiers.
export const LABELS = {
  adherence: "On-task",
  distract: "Distracting",
  focus: "Focus",
  engagement: "Active input",
  present: "Present",
  meeting: "Meeting",
  idle: "Idle",
  needs: "Worth a check-in",
  ontrack: "On track",
  lowconf: "Not enough signal yet",
} as const;

// Dominant non-productive bucket as a share of observed time, for the reason line.
function buckets(c: Card) {
  const b = c.buckets;
  const total = b.on_task + b.meeting + b.neutral + b.distract + b.idle || 1;
  return {
    distractPct: b.distract / total,
    idlePct: b.idle / total,
    onTaskPct: b.on_task / total,
  };
}

// One short, plain-language phrase explaining why a row looks the way it does.
export function reasonLine(c: Card): string {
  if (c.low_conf) return `${LABELS.lowconf} · ${pct(c.data_completeness)} observed`;
  if (c.coaching?.attention_framing) return c.coaching.attention_framing;
  const neg = c.flags.find((f) => !f.positive && (f.severity === "high" || f.severity === "med"));
  if (neg) return neg.message;
  const pos = c.flags.find((f) => f.positive);
  if (pos) return pos.message;
  const b = buckets(c);
  if (b.distractPct >= 0.25) return `${pct(b.distractPct)} distracting`;
  if (b.idlePct >= 0.3) return `${pct(b.idlePct)} idle`;
  const top = c.top?.[0];
  return top ? `steady · ${top.sub}` : "on task";
}

export const seenLabel = (c: Card): string => (c.active ? "now" : "—");

// One sentence describing the person's day, leading with the story not the stats.
export function daySummary(p: Person): string {
  const ins = p.insight;
  if (ins.low_confidence)
    return `Only ${pct(ins.data_completeness)} of the work window was observed — not enough to evaluate.`;
  const top = p.breakdown[0];
  const where = top ? top.category.replace(/_/g, " ") : "work";
  const dist = ins.distract_ratio >= 0.25 ? ` ${pct(ins.distract_ratio)} of the day was distracting.` : "";
  return `Mostly ${where} at ${pct(ins.adherence)} on-task.${dist}`;
}

// Sort key for the single roster: attention/persistence first, low-confidence last.
export function rosterSortKey(c: Card): number {
  if (c.low_conf) return 1000; // always bottom
  let k = c.score; // lower score → nearer the top
  if (c.persist) k -= 500; // persistent problem floats up hard
  if (c.attention) k -= 200;
  return k;
}
```

- [ ] **Step 2: Write standalone assertions**

Create `web/src/lib/format.test.mjs`. It imports the REAL functions from `format.ts` (transformed to plain JS by a one-time esbuild pass in Step 3 — no logic is duplicated) and asserts their behavior against hand-built `Card`-shaped fixtures. This is the only unit-level check in the plan; everything else is the compile gate + the Task 12 behavioral pass.

```js
// Minimal logic checks for format.ts. Run: node web/src/lib/format.test.mjs
// (requires the TS to be transformed first; see the run command below).
import assert from "node:assert";
import { pct, hours, reasonLine, seenLabel, rosterSortKey } from "./format.compiled.mjs";

assert.equal(pct(0.83), "83%");
assert.equal(pct(0.666), "67%");
assert.equal(hours(5400), "1.5h");
assert.equal(hours(0), "0.0h");

const base = {
  uid: 1, day: "2026-07-21", name: "X", role: "CSR", score: 80, mode: "coaching",
  calibrated: false, target: null, verdict: null, coaching: null, adherence: 0.8,
  confidence: 0.9, engagement: 0.5, needs_context: false, attention: false,
  data_completeness: 0.9, low_conf: false, persist: false, active: true,
  flags: [], buckets: { on_task: 100, meeting: 0, neutral: 0, distract: 0, idle: 0 }, top: [],
};

assert.equal(seenLabel({ ...base, active: true }), "now");
assert.equal(seenLabel({ ...base, active: false }), "—");

// low-confidence rows sort to the bottom
assert.ok(rosterSortKey({ ...base, low_conf: true }) > rosterSortKey({ ...base, score: 10 }));
// persistent problems float above a merely-low score
assert.ok(rosterSortKey({ ...base, score: 60, persist: true }) < rosterSortKey({ ...base, score: 40 }));
// a heavy-distracting day produces a distracting reason line
assert.equal(
  reasonLine({ ...base, flags: [], coaching: null, buckets: { on_task: 40, meeting: 0, neutral: 0, distract: 40, idle: 20 } }),
  "40% distracting"
);

console.log("format.ts logic OK");
```

- [ ] **Step 3: Run the logic check**

Run (from `employee-tracker/`; `npm install` first if `web/node_modules` is absent — esbuild ships as a Vite dependency, no separate install):
```bash
cd web
[ -d node_modules ] || npm install
npx esbuild src/lib/format.ts --format=esm --outfile=src/lib/format.compiled.mjs --log-level=error
node src/lib/format.test.mjs
rm -f src/lib/format.compiled.mjs
```
Expected: prints `format.ts logic OK` and exits 0. The `.compiled.mjs` is a throwaway removed by the same command; Step 4 also adds it to `.gitignore` as a belt-and-suspenders guard.

- [ ] **Step 4: Ensure the throwaway artifact is ignored**

Confirm `web/.gitignore` will not track `src/lib/format.compiled.mjs`. If it is not already covered, append:
```
src/lib/format.compiled.mjs
```
to `web/.gitignore`.

- [ ] **Step 5: Commit**

```bash
git add web/src/lib/format.ts web/src/lib/format.test.mjs web/.gitignore
git commit -m "feat(web): plain-language format + roster-sort helpers"
```

---

### Task 2: Presentational primitives — Avatar, Delta, DayBar

Three tiny pure components with no data dependencies. Grouped: a reviewer would accept/reject them together, and they share the same trivial test surface (they render from props).

**Files:**
- Create: `web/src/components/Avatar.tsx`
- Create: `web/src/components/Delta.tsx`
- Create: `web/src/components/DayBar.tsx`

**Interfaces:**
- Consumes: nothing (self-contained). `DayBar` accepts the bucket shape used by `Card.buckets`.
- Produces:
  - `Avatar({ name, size? }: { name: string; size?: number })`.
  - `Delta({ value, unit?, invert? }: { value: number; unit?: string; invert?: boolean })` — colors: positive→good, negative→danger (swap when `invert`), ~0→muted "•".
  - `DayBar({ buckets, width }: { buckets: { on_task: number; meeting: number; neutral: number; distract: number; idle: number }; width?: string })`.

- [ ] **Step 1: Avatar**

Create `web/src/components/Avatar.tsx`:

```tsx
// Initials circle with a deterministic brand-tinted background (by name hash).
const TINTS = [
  ["#f4e4c4", "#7a5a00"],
  ["#e4eee4", "#2a5a2a"],
  ["#e6eef6", "#274b6d"],
  ["#f6e6ea", "#7a2a3d"],
] as const;

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  const a = parts[0]?.[0] ?? "";
  const b = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (a + b).toUpperCase() || "?";
}

export function Avatar({ name, size = 28 }: { name: string; size?: number }) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  const [bg, fg] = TINTS[h % TINTS.length];
  return (
    <span
      style={{ width: size, height: size, background: bg, color: fg, fontSize: size * 0.4 }}
      className="inline-flex items-center justify-center rounded-full font-sans font-medium shrink-0"
    >
      {initials(name)}
    </span>
  );
}
```

- [ ] **Step 2: Delta**

Create `web/src/components/Delta.tsx`:

```tsx
// Trend chip: "▲ 4 pts" up / "▼ 19" down, colored by direction. Near-zero → muted dot.
export function Delta({ value, unit, invert }: { value: number; unit?: string; invert?: boolean }) {
  const r = Math.round(value);
  if (r === 0) return <span className="text-muted text-[11px]">•</span>;
  const up = invert ? r < 0 : r > 0;
  const color = up ? "text-good" : "text-danger";
  const glyph = r > 0 ? "▲" : "▼";
  return (
    <span className={`text-[11px] font-medium ${color}`}>
      {glyph} {Math.abs(r)}{unit ? ` ${unit}` : ""}
    </span>
  );
}
```

- [ ] **Step 3: DayBar**

Create `web/src/components/DayBar.tsx`:

```tsx
// Horizontal 4-segment bar showing how a day split across categories.
// Palette matches the Person hourly timeline (do not change without updating both).
const COLORS = {
  productive: "#D4AF37",
  meeting: "#F4D77A",
  distracting: "rgba(176,0,32,.55)",
  idle: "#cdcdcd",
};

export function DayBar({
  buckets,
  width = "100%",
}: {
  buckets: { on_task: number; meeting: number; neutral: number; distract: number; idle: number };
  width?: string;
}) {
  const total = buckets.on_task + buckets.meeting + buckets.neutral + buckets.distract + buckets.idle || 1;
  const w = (n: number) => `${(n / total) * 100}%`;
  return (
    <div className="flex h-2 rounded overflow-hidden" style={{ width }}>
      <span style={{ width: w(buckets.on_task), background: COLORS.productive }} />
      <span style={{ width: w(buckets.meeting), background: COLORS.meeting }} />
      <span style={{ width: w(buckets.distract), background: COLORS.distracting }} />
      <span style={{ width: w(buckets.neutral + buckets.idle), background: COLORS.idle }} />
    </div>
  );
}
```

- [ ] **Step 4: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: `tsc -b && vite build` completes with no errors (new components compile even though nothing imports them yet — TS allows unused modules).

- [ ] **Step 5: Commit**

```bash
git add web/src/components/Avatar.tsx web/src/components/Delta.tsx web/src/components/DayBar.tsx
git commit -m "feat(web): Avatar, Delta, DayBar presentational primitives"
```

---

### Task 3: KpiTile and Sparkline

Two more pure presentational components. Grouped with each other (both are display-only chrome for the hero/tile row).

**Files:**
- Create: `web/src/components/KpiTile.tsx`
- Create: `web/src/components/Sparkline.tsx`

**Interfaces:**
- Produces:
  - `KpiTile({ label, value, sub?, tone? }: { label: string; value: string; sub?: string; tone?: "danger" })`.
  - `Sparkline({ points, className? }: { points: number[]; className?: string })` — normalizes points to a 0–1 area path.

- [ ] **Step 1: KpiTile**

Create `web/src/components/KpiTile.tsx`:

```tsx
// Stripe-"overview"-style metric tile: small label, big number, muted sub-line.
export function KpiTile({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: "danger";
}) {
  return (
    <div className="bg-bg rounded p-3.5">
      <div className="text-[12px] text-muted">{label}</div>
      <div className={`text-[22px] font-serif font-bold mt-0.5 ${tone === "danger" ? "text-danger" : ""}`}>
        {value}
      </div>
      {sub && <div className="text-[11px] text-muted mt-0.5">{sub}</div>}
    </div>
  );
}
```

- [ ] **Step 2: Sparkline**

Create `web/src/components/Sparkline.tsx`:

```tsx
// Tiny SVG area line. Built now; wired to a real intraday series later (hero
// omits it this round per the spec). Renders nothing for <2 points.
export function Sparkline({ points, className }: { points: number[]; className?: string }) {
  if (points.length < 2) return null;
  const max = Math.max(...points, 1);
  const min = Math.min(...points, 0);
  const span = max - min || 1;
  const W = 520;
  const H = 90;
  const step = W / (points.length - 1);
  const xy = points.map((p, i) => [i * step, H - ((p - min) / span) * H] as const);
  const line = xy.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const area = `${line} ${W},${H} 0,${H}`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className={className} style={{ width: "100%", height: 90 }}>
      <polygon points={area} fill="rgba(212,175,55,.10)" />
      <polyline points={line} fill="none" stroke="#D4AF37" strokeWidth={2.5} />
    </svg>
  );
}
```

- [ ] **Step 3: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add web/src/components/KpiTile.tsx web/src/components/Sparkline.tsx
git commit -m "feat(web): KpiTile and Sparkline components"
```

---

### Task 4: Sidebar

The ink vertical nav. Depends on nothing new; reads auth for the admin gate and route for the active highlight.

**Files:**
- Create: `web/src/components/Sidebar.tsx`

**Interfaces:**
- Consumes: `useAuth()` (`me`, `orgName`) from `../auth`; `useLocation`/`Link` from react-router-dom.
- Produces: `Sidebar()` — no props.

- [ ] **Step 1: Write Sidebar**

Create `web/src/components/Sidebar.tsx`:

```tsx
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../auth";

type Item = { to: string; label: string; icon: string; admin?: boolean };

// Inline SVG icons keep us dependency-free (no icon lib). 18px stroke glyphs.
const ICONS: Record<string, JSX.Element> = {
  floor: <path d="M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z" />,
  people: <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" />,
  roles: <path d="M12 2l3 7h7l-5.5 4 2 7L12 17l-6.5 5 2-7L2 9h7z" />,
  machines: <path d="M2 3h20v14H2zM8 21h8M12 17v4" />,
  settings: <path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 8 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H2a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 3.6 8a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H8a1.65 1.65 0 0 0 1-1.51V2a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V8a1.65 1.65 0 0 0 1.51 1H22a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />,
};

const ITEMS: Item[] = [
  { to: "/", label: "The floor", icon: "floor" },
  { to: "/admin/users", label: "People", icon: "people", admin: true },
  { to: "/admin/roles", label: "Roles", icon: "roles", admin: true },
  { to: "/admin/machines", label: "Machines", icon: "machines", admin: true },
  { to: "/settings", label: "Settings", icon: "settings", admin: true },
];

export function Sidebar() {
  const { me, orgName } = useAuth();
  const loc = useLocation();
  const items = ITEMS.filter((it) => !it.admin || me?.role === "admin");
  return (
    <aside className="w-[172px] shrink-0 bg-ink py-3.5 flex flex-col min-h-screen">
      <Link to="/" className="flex items-center gap-2 px-3.5 pb-4 no-underline">
        <img src="/brand/coverage-mark.png" alt="" className="h-[22px] w-[22px] rounded-[5px]" />
        <span className="text-white font-medium text-[15px] tracking-wide">{orgName}</span>
      </Link>
      <nav className="px-2 flex flex-col gap-0.5">
        {items.map((it) => {
          const active = it.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(it.to);
          return (
            <Link
              key={it.to}
              to={it.to}
              className={`flex items-center gap-2.5 px-2.5 py-2 rounded-[7px] text-[13.5px] no-underline ${
                active ? "bg-gold/[.14] text-gold-l" : "text-[#c9c9c9] hover:text-white"
              }`}
            >
              <svg viewBox="0 0 24 24" width={17} height={17} fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
                {ICONS[it.icon]}
              </svg>
              {it.label}
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
```

- [ ] **Step 2: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add web/src/components/Sidebar.tsx
git commit -m "feat(web): ink sidebar nav with active-route + admin gate"
```

---

### Task 5: TopBar

Header row for the content area. Lifts the account/sign-out + mode chip logic out of the old Masthead.

**Files:**
- Create: `web/src/components/TopBar.tsx`

**Interfaces:**
- Consumes: `useAuth()` (`me`, `setMe`), `api.logout` from `../lib/api`, `Mode` type; `useNavigate`.
- Produces: `TopBar({ title, right, mode }: { title: string; right?: React.ReactNode; mode?: Mode })`.

- [ ] **Step 1: Write TopBar**

Create `web/src/components/TopBar.tsx`:

```tsx
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { api, Mode } from "../lib/api";

export function TopBar({ title, right, mode }: { title: string; right?: React.ReactNode; mode?: Mode }) {
  const { me, setMe } = useAuth();
  const nav = useNavigate();
  async function logout() {
    await api.logout();
    setMe(null);
    nav("/login");
  }
  return (
    <header className="flex items-center gap-2.5 px-5 py-3 border-b border-border bg-surface">
      <span className="text-[19px] font-serif font-medium text-ink">{title}</span>
      {mode && (
        <span
          className={`text-[11px] px-2 py-0.5 rounded ${
            mode === "coaching" ? "bg-gold/15 text-ink" : "bg-ink/10 text-ink"
          }`}
          title={
            mode === "coaching"
              ? "Coaching: compared to each person's own baseline. No pass/fail."
              : "Evaluative: compared to calibrated role targets."
          }
        >
          {mode}
        </span>
      )}
      <div className="ml-auto flex items-center gap-4 text-[13px]">
        {right}
        {me && (
          <button onClick={logout} className="text-muted hover:text-ink">
            {me.display_name} · sign out
          </button>
        )}
      </div>
    </header>
  );
}
```

- [ ] **Step 2: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add web/src/components/TopBar.tsx
git commit -m "feat(web): TopBar with title, mode chip, account menu"
```

---

### Task 6: AppShell + routing conversion

Wire the shell into a layout route so every authed page renders inside sidebar + content, and each page supplies its own TopBar via a slot. This is the task where the old `Masthead` stops being used.

**Files:**
- Create: `web/src/components/AppShell.tsx`
- Modify: `web/src/main.tsx`

**Interfaces:**
- Consumes: `Sidebar`, `Outlet` from react-router-dom.
- Produces: `AppShell()` — renders `<Sidebar/>` + a scrolling `<main>` with `<Outlet/>`. Pages render their own `<TopBar/>` as their first element (so title/day-nav stay page-owned).

- [ ] **Step 1: Write AppShell**

Create `web/src/components/AppShell.tsx`:

```tsx
import { Outlet } from "react-router-dom";
import { Sidebar } from "./Sidebar";

// Two-column app frame: fixed ink sidebar + scrolling content. Pages render
// their own <TopBar/> as the first child of the content area.
export function AppShell() {
  return (
    <div className="flex min-h-screen bg-bg">
      <Sidebar />
      <main className="flex-1 min-w-0 flex flex-col">
        <Outlet />
      </main>
    </div>
  );
}
```

- [ ] **Step 2: Convert routing to a layout route**

Replace the authed routes in `web/src/main.tsx`. The public routes (`/login`, `/setup-admin`, `/setup`) stay top-level; the rest nest under one `AppShell` element guarded by `RequireAuth`. Import `AppShell` and drop nothing else yet.

New `<Routes>` block (replace lines 23–37):

```tsx
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/setup-admin" element={<SetupAdmin />} />
          <Route path="/setup" element={<EmployeeSetup />} />
          <Route element={<RequireAuth><AppShell /></RequireAuth>}>
            <Route path="/" element={<Overview />} />
            <Route path="/person/:uid" element={<PersonPage />} />
            <Route element={<RequireAuth admin><AppShell /></RequireAuth>}>
              <Route path="/settings" element={<Settings />} />
              <Route path="/admin/roles" element={<Roles />} />
              <Route path="/admin/users" element={<Users />} />
              <Route path="/admin/managers" element={<Managers />} />
              <Route path="/admin/machines" element={<Machines />} />
              <Route path="/admin/taxonomy-rules" element={<TaxonomyRules />} />
              <Route path="/admin/workflow-templates" element={<WorkflowTemplates />} />
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
```

Note: nesting a second `RequireAuth admin` + `AppShell` for admin routes double-renders the shell. To avoid that, instead keep admin routes as siblings using a single admin layout. Use this corrected block:

```tsx
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/setup-admin" element={<SetupAdmin />} />
          <Route path="/setup" element={<EmployeeSetup />} />
          <Route element={<RequireAuth><AppShell /></RequireAuth>}>
            <Route path="/" element={<Overview />} />
            <Route path="/person/:uid" element={<PersonPage />} />
          </Route>
          <Route element={<RequireAuth admin><AppShell /></RequireAuth>}>
            <Route path="/settings" element={<Settings />} />
            <Route path="/admin/roles" element={<Roles />} />
            <Route path="/admin/users" element={<Users />} />
            <Route path="/admin/managers" element={<Managers />} />
            <Route path="/admin/machines" element={<Machines />} />
            <Route path="/admin/taxonomy-rules" element={<TaxonomyRules />} />
            <Route path="/admin/workflow-templates" element={<WorkflowTemplates />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
```

Add the import near the other component imports:
```tsx
import { AppShell } from "./components/AppShell";
```

- [ ] **Step 3: Make admin pages render inside the shell**

The admin pages currently render their own `<Masthead/>` and a full-page wrapper. Since they now sit inside `AppShell` (which provides the sidebar), they will still compile and work, but they'll show the OLD masthead stacked under the new sidebar. For this round, remove the `<Masthead .../>` line and its outer `min-h-screen` wrapper from each admin page so they render as plain content. Do this minimally — each admin page (`Roles.tsx`, `Users.tsx`, `Managers.tsx`, `Machines.tsx`, `TaxonomyRules.tsx`, `WorkflowTemplates.tsx`) and `Settings.tsx`:
  - Delete the `import { Masthead } ...` line.
  - Replace the outer `<div className="min-h-screen">...<Masthead/>...<div className="max-w-... mx-auto px-6 py-5">CONTENT</div></div>` with a single `<div className="max-w-[1000px] mx-auto px-6 py-5">CONTENT</div>`.
  - Add a `<TopBar title="Roles" />` (respective title) as the first child of that content wrapper. Import `TopBar` from `../../components/TopBar` (admin) or `../components/TopBar` (Settings). Titles: Roles→"Roles", Users→"People", Managers→"Managers", Machines→"Machines", TaxonomyRules→"Taxonomy", WorkflowTemplates→"Workflows", Settings→"Settings".

Wrap the TopBar full-bleed and the body padded, e.g. for `Settings.tsx`:
```tsx
  return (
    <>
      <TopBar title="Settings" />
      <div className="max-w-[1000px] mx-auto px-6 py-5">
        {/* existing settings body unchanged */}
      </div>
    </>
  );
```

- [ ] **Step 4: Delete Masthead**

```bash
git rm web/src/components/Masthead.tsx
```

- [ ] **Step 5: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: no errors. If any file still imports `Masthead`, the build fails with a clear module-not-found — fix that file (it was missed in Step 3) and rebuild.

- [ ] **Step 6: Commit**

```bash
git add -A web/src
git commit -m "feat(web): AppShell layout route; port admin pages off Masthead"
```

---

### Task 7: Overview — hero band + KPI tiles

Rewrite the top half of the Floor: TopBar with day-nav, the team hero, and the four KPI tiles. Roster comes in Task 8 (kept separate so the hero can be reviewed on its own — it's the glance-first centerpiece).

**Files:**
- Modify: `web/src/pages/Overview.tsx` (full rewrite across Tasks 7–8)

**Interfaces:**
- Consumes: `api.overview`, types `Overview`, `Card`, `localDay`, `shiftLocalDay` from `../lib/api`; `TopBar`, `KpiTile`, `Delta` (and Task-8: `Avatar`, `DayBar`, `format`).
- Produces: the `Overview()` page component (default export shape unchanged — still `export function Overview()`).

- [ ] **Step 1: Write the hero + tiles (roster stubbed)**

Replace the entire contents of `web/src/pages/Overview.tsx`:

```tsx
import { useCallback, useEffect, useState } from "react";
import { api, Overview as OverviewData, localDay, shiftLocalDay } from "../lib/api";
import { TopBar } from "../components/TopBar";
import { KpiTile } from "../components/KpiTile";
import { Delta } from "../components/Delta";

const today = () => localDay();

export function Overview() {
  const [day, setDay] = useState(today());
  const [data, setData] = useState<OverviewData | null>(null);
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    try {
      setData(await api.overview(day));
      setErr("");
    } catch (e) {
      setErr((e as Error).message);
    }
  }, [day]);

  useEffect(() => {
    load();
    const t = setInterval(load, 20000);
    return () => clearInterval(t);
  }, [load]);

  const mode = data?.team.mode;

  const dayNav = (
    <div className="flex items-center gap-1.5 text-[13px] text-muted">
      <button className="hover:text-ink" onClick={() => setDay(shiftLocalDay(day, -1))} aria-label="previous day">‹</button>
      <span className="text-ink font-medium">{day}</span>
      <button
        className="hover:text-ink disabled:opacity-30"
        onClick={() => setDay(shiftLocalDay(day, 1))}
        disabled={day >= today()}
        aria-label="next day"
      >›</button>
    </div>
  );

  return (
    <>
      <TopBar title="The floor" mode={mode} right={<span className="live-dot" title="live" />} />
      <div className="px-5 py-4 max-w-[1040px]">
        {err && <div className="text-danger mb-4">{err}</div>}
        {!data && !err && <div className="text-muted">Loading…</div>}
        {data && <Hero data={data} />}
        {data && <Tiles data={data} />}
        {/* Roster: added in Task 8 */}
      </div>
    </>
  );
}

function Hero({ data }: { data: OverviewData }) {
  const t = data.team;
  // Hero delta uses averaged per-person baseline if available (no API change);
  // omitted when no baseline exists yet.
  return (
    <div className="mb-4">
      <div className="text-[12px] text-muted mb-0.5">Team on-task now</div>
      <div className="flex items-baseline gap-2">
        <span className="text-[34px] font-serif font-bold text-ink leading-none">{Math.round(t.on_task_pct)}%</span>
      </div>
      <div className="text-[12px] text-muted mt-1">
        {t.n_active} of {t.n_total} people active
      </div>
    </div>
  );
}

function Tiles({ data }: { data: OverviewData }) {
  const t = data.team;
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-5">
      <KpiTile label="On-task avg" value={`${Math.round(t.on_task_pct)}%`} sub="team average" />
      <KpiTile label="Active now" value={String(t.n_active)} sub={`of ${t.n_total} enrolled`} />
      <KpiTile label="Worth a check-in" value={String(t.n_needs)} sub="see top of list" tone={t.n_needs > 0 ? "danger" : undefined} />
      <KpiTile label="Avg confidence" value={`${Math.round(t.conf * 100)}%`} sub={t.conf >= 0.7 ? "good coverage" : "thin coverage"} />
    </div>
  );
}
```

Note: `Delta` is imported for Task 8 usage; if the compile warns on the unused import in strict mode, leave it — `noUnusedLocals` is not enabled by default in the project's `tsconfig` (verify: if the build errors on unused `Delta`, remove the import here and re-add it in Task 8).

- [ ] **Step 2: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: no errors. If it errors specifically on an unused `Delta` import, delete that one import line and rebuild.

- [ ] **Step 3: Commit**

```bash
git add web/src/pages/Overview.tsx
git commit -m "feat(web): Floor hero band + KPI tiles (Stripe overview style)"
```

---

### Task 8: Overview — the single sortable roster

Merge the three lanes into one attention-sorted roster of rich rows. This replaces the core of the old three-lane layout.

**Files:**
- Modify: `web/src/pages/Overview.tsx`

**Interfaces:**
- Consumes: `Avatar`, `DayBar`, `Delta`, and `format` (`reasonLine`, `seenLabel`, `rosterSortKey`, `pct`); `Link` from react-router-dom; `Card` type.
- Produces: internal `Roster` + `Row` components inside `Overview.tsx`; no new exports.

- [ ] **Step 1: Add roster imports**

At the top of `web/src/pages/Overview.tsx`, extend imports:

```tsx
import { Link } from "react-router-dom";
import { api, Overview as OverviewData, Card, localDay, shiftLocalDay } from "../lib/api";
import { Avatar } from "../components/Avatar";
import { DayBar } from "../components/DayBar";
import { Delta } from "../components/Delta";
import { reasonLine, seenLabel, rosterSortKey, pct } from "../lib/format";
```

(Keep the existing `TopBar`, `KpiTile` imports.)

- [ ] **Step 2: Render the roster**

Replace the `{/* Roster: added in Task 8 */}` line with `{data && <Roster data={data} />}` and add these components at the bottom of the file:

```tsx
function Roster({ data }: { data: OverviewData }) {
  const all: Card[] = [...data.lanes.needs, ...data.lanes.ontrack, ...data.lanes.lowconf].sort(
    (a, b) => rosterSortKey(a) - rosterSortKey(b)
  );
  const coaching = data.team.mode === "coaching";
  return (
    <section>
      <div className="flex items-center gap-2 mb-2">
        <span className="text-[15px] font-medium">People</span>
        <span className="text-[12px] text-muted">sorted by who to look at first</span>
      </div>

      {all.length === 0 ? (
        <div className="border border-border rounded-[10px] bg-surface px-4 py-10 text-center text-muted text-[13px]">
          No activity for this day yet.
        </div>
      ) : (
        <div className="border border-border rounded-[10px] overflow-hidden bg-surface">
          <div className="grid grid-cols-[2fr_1.3fr_1.6fr_0.9fr_0.7fr] px-3.5 py-2 text-[11px] text-muted bg-bg border-b border-border">
            <span>Person</span><span>Score</span><span>Where the time went</span><span>On-task</span><span className="text-right">Seen</span>
          </div>
          {all.map((c) => <Row key={c.uid} c={c} />)}
        </div>
      )}

      <div className="flex flex-wrap gap-4 mt-2.5 text-[11px] text-muted items-center">
        <Legend c="#D4AF37" t="productive" />
        <Legend c="#F4D77A" t="meeting" />
        <Legend c="rgba(176,0,32,.55)" t="distracting" />
        <Legend c="#cdcdcd" t="idle" />
        <span className="ml-auto">
          {coaching ? "Coaching view · compared to each person's own baseline" : "Evaluative view · calibrated roles vs target"}
        </span>
      </div>
    </section>
  );
}

function Row({ c }: { c: Card }) {
  const attention = c.persist || c.attention;
  const trend = c.coaching?.trend ?? 0;
  return (
    <Link
      to={`/person/${c.uid}?day=${encodeURIComponent(c.day)}`}
      className={`grid grid-cols-[2fr_1.3fr_1.6fr_0.9fr_0.7fr] items-center px-3.5 py-2.5 border-b border-border last:border-0 no-underline text-ink hover:bg-bg ${
        attention ? "border-l-[3px] border-l-danger" : ""
      } ${c.low_conf ? "opacity-60" : ""}`}
    >
      <div className="flex items-center gap-2.5">
        <Avatar name={c.name} />
        <div className="min-w-0">
          <div className="text-[13.5px] font-medium flex items-center gap-1.5">
            {c.name}
            {c.active && <span className="h-1.5 w-1.5 rounded-full bg-good inline-block" title="active" />}
          </div>
          <div className="text-[11px] text-muted">{c.role || "no role"}</div>
        </div>
      </div>
      <div className="flex items-center gap-1.5">
        {c.low_conf ? (
          <span className="text-[14px] font-medium text-muted">—</span>
        ) : (
          <>
            <span className={`text-[14px] font-medium ${c.verdict === "fail" ? "text-danger" : ""}`}>{Math.round(c.score)}</span>
            <Delta value={trend} />
          </>
        )}
      </div>
      <div className="pr-2">
        {c.low_conf ? (
          <span className="text-[11px] text-muted">{reasonLine(c)}</span>
        ) : (
          <>
            <DayBar buckets={c.buckets} width="96%" />
            <div className="text-[10.5px] text-muted mt-1 truncate">{reasonLine(c)}</div>
          </>
        )}
      </div>
      <div className="text-[13px]">{c.low_conf ? "—" : pct(c.adherence)}</div>
      <div className={`text-right text-[11.5px] ${c.active ? "text-good" : "text-muted"}`}>{seenLabel(c)}</div>
    </Link>
  );
}

function Legend({ c, t }: { c: string; t: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="h-2 w-2 rounded-[2px]" style={{ background: c }} /> {t}
    </span>
  );
}
```

- [ ] **Step 3: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: no errors. `Delta` is now used, resolving any earlier unused-import concern.

- [ ] **Step 4: Commit**

```bash
git add web/src/pages/Overview.tsx
git commit -m "feat(web): single attention-sorted roster replaces three lanes"
```

---

### Task 9: Person — shell, header, day summary

Rewrite the top of the Person page: TopBar, back link, score donut header, and the one-line day summary. The timeline, breakdown, and details follow in Tasks 10–11.

**Files:**
- Modify: `web/src/pages/Person.tsx` (full rewrite across Tasks 9–11)

**Interfaces:**
- Consumes: `api.person`, types `Person`, `localDay`; `ScoreDonut` (kept); `TopBar`; `format` (`daySummary`, `pct`, `hours`).
- Produces: `PersonPage()` (export unchanged).

- [ ] **Step 1: Write the header half (rest stubbed)**

Replace the entire contents of `web/src/pages/Person.tsx`:

```tsx
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, Person, localDay } from "../lib/api";
import { TopBar } from "../components/TopBar";
import { ScoreDonut } from "../components/ScoreDonut";
import { Avatar } from "../components/Avatar";
import { daySummary, pct, hours } from "../lib/format";

export function PersonPage() {
  const { uid } = useParams();
  const [sp] = useSearchParams();
  const day = sp.get("day") || localDay();
  const [data, setData] = useState<Person | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    api.person(Number(uid), day).then(setData).catch((e) => setErr((e as Error).message));
  }, [uid, day]);

  if (err) return <Frame><div className="text-danger">{err}</div></Frame>;
  if (!data) return <Frame><div className="text-muted">Loading…</div></Frame>;

  const ins = data.insight;
  const coaching = ins.mode === "coaching" || !ins.calibrated;

  return (
    <Frame mode={ins.mode}>
      <Link to="/" className="text-[13px] text-muted hover:text-ink no-underline">‹ back to the floor</Link>

      <div className="flex items-center gap-4 mt-3 mb-3">
        <ScoreDonut
          score={ins.score}
          target={ins.target}
          verdict={ins.verdict}
          trend={ins.coaching?.trend ?? null}
          dim={ins.low_confidence}
          size={96}
        />
        <div className="min-w-0">
          <div className="flex items-center gap-2.5">
            <Avatar name={data.person.name} size={26} />
            <span className="font-serif text-2xl font-bold">{data.person.name}</span>
          </div>
          <div className="text-muted text-[13px] mt-0.5">
            {data.person.role || "no role"} · {day} · confidence {pct(ins.confidence)}
          </div>
          <div className="text-[13.5px] mt-1 text-ink">{daySummary(data)}</div>
        </div>
      </div>

      {ins.low_confidence && (
        <Warn>
          <b>Not enough signal to evaluate.</b> Only {pct(ins.data_completeness)} of the work window was observed.
        </Warn>
      )}
      {!ins.low_confidence && ins.needs_context && (
        <Warn>This day <b>needs human context</b> — e.g. an offsite or phone meeting can read as idle. Ask before concluding.</Warn>
      )}

      {/* Timeline: Task 10. Breakdown + details: Task 11. */}
      {!coaching && (
        <div className="text-[13px] mb-2">
          Target {Math.round(ins.target ?? 0)} ·{" "}
          <b className={ins.verdict === "pass" ? "text-good" : "text-danger"}>
            {ins.verdict === "pass" ? "meets target" : "below target"}
          </b>
        </div>
      )}
    </Frame>
  );
}

function Frame({ children, mode }: { children: React.ReactNode; mode?: Person["insight"]["mode"] }) {
  return (
    <>
      <TopBar title="Person" mode={mode} />
      <div className="px-5 py-5 max-w-[1000px]">{children}</div>
    </>
  );
}

function Warn({ children }: { children: React.ReactNode }) {
  return <div className="bg-gold-l/20 border border-gold rounded px-4 py-2 my-3 text-[13px]">{children}</div>;
}
```

- [ ] **Step 2: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: no errors. (`hours` imported for Task 11; remove-and-readd only if the build errors on it.)

- [ ] **Step 3: Commit**

```bash
git add web/src/pages/Person.tsx
git commit -m "feat(web): Person page shell + day-summary header"
```

---

### Task 10: Person — hourly timeline component

Extract the existing hourly-timeline logic into a component and place it high on the page (story before stats).

**Files:**
- Modify: `web/src/pages/Person.tsx`

**Interfaces:**
- Consumes: `Person["timeline"]` shape.
- Produces: internal `HourlyTimeline` + `Legend` in `Person.tsx`.

- [ ] **Step 1: Add the timeline component**

Add to `web/src/pages/Person.tsx` (bottom of file), and render it: replace `{/* Timeline: Task 10. Breakdown + details: Task 11. */}` with `{data.timeline.hours.length > 0 && <HourlyTimeline tl={data.timeline} />}`.

```tsx
const TL_COLORS = {
  productive: "#D4AF37",
  meeting: "#F4D77A",
  distracting: "rgba(176,0,32,.55)",
  idle: "#cdcdcd",
} as const;

function HourlyTimeline({ tl }: { tl: Person["timeline"] }) {
  const ampm = (n: number) => (n === 0 ? "12a" : n < 12 ? `${n}a` : n === 12 ? "12p" : `${n - 12}p`);
  const max = 3600;
  const seg = (s: number, c: string, key: string) =>
    s > 0 ? <div key={key} style={{ height: `${(s / max) * 100}%`, background: c }} /> : null;
  return (
    <div className="card mt-4">
      <h3 className="font-serif font-semibold mb-2">Activity by hour</h3>
      <div className="flex items-end gap-1 h-28">
        {tl.hours.map((hr) => {
          const total = hr.productive_s + hr.meeting_s + hr.distracting_s + hr.idle_s;
          return (
            <div key={hr.hour} className="flex-1 flex flex-col items-center justify-end h-full">
              <div className="w-full flex flex-col-reverse rounded-sm overflow-hidden bg-[#f4f4f4] h-full" title={`${ampm(hr.hour)} — ${Math.round(total / 60)}m active`}>
                {seg(hr.productive_s, TL_COLORS.productive, "p")}
                {seg(hr.meeting_s, TL_COLORS.meeting, "m")}
                {seg(hr.distracting_s, TL_COLORS.distracting, "d")}
                {seg(hr.idle_s, TL_COLORS.idle, "i")}
              </div>
              <span className="text-[10px] text-muted mt-1">{ampm(hr.hour)}</span>
            </div>
          );
        })}
      </div>
      <div className="flex gap-3 mt-2 text-[11px] text-muted">
        <TLegend c={TL_COLORS.productive} t="productive" />
        <TLegend c={TL_COLORS.meeting} t="meeting" />
        <TLegend c={TL_COLORS.distracting} t="distracting" />
        <TLegend c={TL_COLORS.idle} t="idle" />
      </div>
    </div>
  );
}

function TLegend({ c, t }: { c: string; t: string }) {
  return (
    <span className="flex items-center gap-1">
      <span className="h-2 w-2 rounded-full" style={{ background: c }} /> {t}
    </span>
  );
}
```

- [ ] **Step 2: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add web/src/pages/Person.tsx
git commit -m "feat(web): Person hourly timeline, placed story-first"
```

---

### Task 11: Person — where-the-time-went + collapsible details

Add the category breakdown (restyled, expanded by default — preserving the fix from commit `7023ff8`) and tuck the raw metric rows + flags into a collapsible "Details" disclosure so the page leads with the story.

**Files:**
- Modify: `web/src/pages/Person.tsx`

**Interfaces:**
- Consumes: `Person["breakdown"]`, `Person["insight"]`, `format.hours`, `format.pct`.
- Produces: internal `WhereTime`, `Details` components.

- [ ] **Step 1: Render breakdown + details**

In `web/src/pages/Person.tsx`, after the timeline render line, add:
```tsx
      {data.breakdown.length > 0 && <WhereTime breakdown={data.breakdown} onTask={data.on_task_set} />}
      <Details ins={ins} />
```

Then add the components at the bottom of the file:

```tsx
function WhereTime({ breakdown, onTask }: { breakdown: Person["breakdown"]; onTask: string[] }) {
  // Expanded by default so "where the time actually went" is visible on load
  // (preserves commit 7023ff8 — previously everything was collapsed and the
  // page looked empty until each category was clicked open).
  const [open, setOpen] = useState<Set<string>>(() => new Set(breakdown.map((c) => c.category)));
  useEffect(() => { setOpen(new Set(breakdown.map((c) => c.category))); }, [breakdown]);
  const pretty = (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (m) => m.toUpperCase());
  const maxSecs = breakdown[0]?.secs || 1;
  return (
    <div className="card mt-4">
      <h3 className="font-serif font-semibold mb-2">Where the time went</h3>
      {breakdown.map((c) => {
        const on = onTask.includes(c.category);
        const isOpen = open.has(c.category);
        return (
          <div key={c.category} className="mb-1.5">
            <button
              className="w-full flex items-center gap-2 text-[13px] text-left"
              onClick={() => setOpen((p) => { const n = new Set(p); n.has(c.category) ? n.delete(c.category) : n.add(c.category); return n; })}
            >
              <span className="text-muted w-3">{isOpen ? "▾" : "▸"}</span>
              <span className="h-2 w-2 rounded-full" style={{ background: on ? "#D4AF37" : "#cfcfcf" }} />
              <span className="flex-1">
                {pretty(c.category)} <span className="text-muted">{on ? "· expected" : "· not in role"}</span>
              </span>
              <span className="w-[120px]">
                <span className="inline-block h-2 rounded" style={{ width: `${Math.min(100, (c.secs / maxSecs) * 100)}%`, background: on ? "#D4AF37" : "#cfcfcf" }} />
              </span>
              <b className="w-[46px] text-right">{hours(c.secs)}</b>
            </button>
            {isOpen && (
              <div className="ml-7 mt-1 mb-2">
                {c.children.map((ch) => (
                  <div key={ch.label} className="flex items-center gap-2 text-[12px] text-muted py-0.5">
                    <span className="flex-1 truncate" title={ch.label}>{ch.label}</span>
                    <span className="text-[10px] px-1 rounded bg-[#eee]">{ch.kind}</span>
                    <b className="w-[46px] text-right text-ink">{hours(ch.secs)}</b>
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function Details({ ins }: { ins: Person["insight"] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="card mt-4">
      <button className="w-full flex items-center justify-between text-left" onClick={() => setOpen((o) => !o)}>
        <h3 className="font-serif font-semibold">Details &amp; flags</h3>
        <span className="text-muted text-[13px]">{open ? "▾ hide" : "▸ show"}</span>
      </button>
      {open && (
        <div className="mt-3">
          <div className="grid md:grid-cols-2 gap-x-6 gap-y-1 text-[13px]">
            <Row label="On-task" value={pct(ins.adherence)} />
            <Row label="Distracting" value={pct(ins.distract_ratio)} />
            <Row label="Focus" value={pct(ins.focus_quality)} />
            <Row label="Active input" value={pct(ins.engagement)} note="context, not score" />
            <Row label="Present" value={hours(ins.present_s)} />
            <Row label="Meeting" value={hours(ins.meeting_s)} />
            <Row label="Idle (long)" value={hours(ins.idle_long_s)} />
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            {ins.flags.length === 0 && <span className="text-muted text-[13px]">no flags</span>}
            {ins.flags.map((f, i) => (
              <span
                key={i}
                className={`text-[12px] px-2 py-1 rounded ${
                  f.positive ? "bg-good/10 text-good"
                  : f.severity === "high" ? "bg-danger/10 text-danger"
                  : f.severity === "info" ? "bg-[#eee] text-muted"
                  : "bg-gold/15 text-ink"
                }`}
              >
                {f.message}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function Row({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="flex justify-between py-1">
      <span>{label}</span>
      <b>{value} {note && <span className="text-muted text-[11px] font-normal">{note}</span>}</b>
    </div>
  );
}
```

- [ ] **Step 2: Verify compile**

Run:
```bash
cd web && npm run build
```
Expected: no errors. All of `hours`, `pct` now used.

- [ ] **Step 3: Commit**

```bash
git add web/src/pages/Person.tsx
git commit -m "feat(web): Person where-the-time-went + collapsible details"
```

---

### Task 12: End-to-end behavioral verification + polish

The full running-app pass the spec's Testing section requires — the real proof the redesign works with live data.

**Files:**
- Modify (only if issues found): any of the above.

- [ ] **Step 1: Build the bundle**

Run:
```bash
cd web && npm install && npm run build
```
Expected: clean build; `web/dist` produced.

- [ ] **Step 2: Start the server and enroll a simulated day**

Run (from `employee-tracker/`):
```bash
python3 server/run.py    # serves the freshly built SPA at http://127.0.0.1:8765
```
In the browser, complete first-run admin, name the org, add a role, and issue an enrollment code on the Machines page. Then in a second shell:
```bash
python3 tools/live_agent.py --user sim_sam --code <CODE>
```
Expected: `sim_sam` begins reporting (zoom→meeting, reddit/youtube→distracting, a long idle gap).

- [ ] **Step 2b: Add a second simulated user for a fuller roster**

Run:
```bash
python3 tools/live_agent.py --user sim_ana --code <CODE>
```
so the roster has more than one row to sort.

- [ ] **Step 3: Verify the Floor with the preview tools**

Using the preview/browser tools, load `http://127.0.0.1:8765` and confirm:
  - Sidebar renders (ink, gold active "The floor"); admin links present as admin.
  - Hero shows a team on-task % and "N of M active".
  - Four KPI tiles populate; "Worth a check-in" is red only when > 0.
  - Roster is ONE table; the sim user with heavy distraction/idle sorts toward the top with a red left border; a low-signal user (if any) is dimmed at the bottom.
  - Each row's DayBar segments visibly reflect that person's split; reason line reads in plain language; "Seen" shows "now" for the active sim user.
  - No console errors (check console logs).

- [ ] **Step 4: Verify the Person page**

Click a roster row. Confirm:
  - TopBar title "Person", back link returns to the floor, and `?day=` is preserved.
  - Donut + day-summary sentence render; summary matches the metrics.
  - Hourly timeline shows bars for active hours.
  - "Where the time went" is expanded by default with domain/app children.
  - "Details & flags" is collapsed by default; expanding shows the plain-language metric rows + flags.
  - Both coaching and evaluative wording render correctly (set a role target on the Roles page + flip `mode` in Settings to check evaluative).

- [ ] **Step 5: Responsive + empty-state check**

  - Narrow the viewport (preview_resize) to ~900px; confirm tiles reflow (4→2 cols) and the roster stays readable.
  - Navigate to a past day with no data (day-nav ‹) and confirm the friendly "No activity for this day yet." empty state.

- [ ] **Step 6: Screenshot proof + commit any fixes**

Capture a screenshot of the new Floor and Person page for the record. If any issue was found and fixed, commit:
```bash
git add -A web/src
git commit -m "fix(web): polish from end-to-end dashboard verification"
```

- [ ] **Step 7: Finish the branch**

Use the superpowers:finishing-a-development-branch skill to decide merge/PR. Update the vault note `Coverage Tracker (repo)` per the write-back ritual (new `feat/dashboard-redesign` branch, what it did) before ending the session.

---

## Notes for the implementer

- **The compile gate is your test.** After every task, `cd web && npm run build` must be green. TypeScript catches the class of errors a JS test suite would here (missing props, wrong types, renamed fields).
- **Do not touch** `web/src/lib/api.ts`, the server, or the agent. If you feel you need a new field (e.g. `last_seen`), stop — it's out of scope; render the degraded form.
- **Preserve behavior that was hard-won:** local-date day math (`localDay`/`shiftLocalDay`), breakdown-expanded-by-default (commit `7023ff8`), and the coaching/evaluative distinction.
- **Screenshots not required per-task**, only at Task 12 — but if a subagent has the preview tools available mid-way and a page renders, an early look never hurts.
