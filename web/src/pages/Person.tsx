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

      {data.timeline.hours.length > 0 && <HourlyTimeline tl={data.timeline} />}
      {data.breakdown.length > 0 && <WhereTime breakdown={data.breakdown} onTask={data.on_task_set} />}
      <Details ins={ins} />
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
                {pretty(c.category)} <span className="text-muted">· {on ? "expected" : "not in role"}</span>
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
