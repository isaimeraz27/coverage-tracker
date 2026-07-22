// Plain-language + formatting layer for the dashboard. All pure functions —
// they turn API metric fields into manager-readable copy so wording is
// consistent across the Floor and Person pages (and unit-testable).
import type { Card, Person } from "./api";

export const pct = (x: number): string => `${Math.round(x * 100)}%`;
// Durations read as minutes under an hour ("18m", "6m") and switch to hours at 1h+
// ("1.5h") — "0.3h" for 18 minutes was confusing. 0 → "0m"; sub-hour rounds to whole minutes.
export const hours = (secs: number): string =>
  secs < 3600 ? `${Math.round(secs / 60)}m` : `${(secs / 3600).toFixed(1)}h`;

// Turn a snake_case category id into Title Case ("agency_management" → "Agency Management").
// Shared so the day summary and the breakdown list render a category the same way.
export const prettyCategory = (s: string): string =>
  s.replace(/_/g, " ").replace(/\b\w/g, (m) => m.toUpperCase());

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
  const where = top ? prettyCategory(top.category) : "work";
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
