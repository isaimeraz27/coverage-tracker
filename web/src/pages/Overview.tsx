import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Overview as OverviewData, Card, localDay, shiftLocalDay } from "../lib/api";
import { TopBar } from "../components/TopBar";
import { KpiTile } from "../components/KpiTile";
import { Avatar } from "../components/Avatar";
import { DayBar } from "../components/DayBar";
import { Delta } from "../components/Delta";
import { reasonLine, seenLabel, rosterSortKey, pct } from "../lib/format";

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
      <TopBar title="The floor" mode={mode} right={<div className="flex items-center gap-4">{dayNav}<span className="live-dot" title="live" /></div>} />
      <div className="px-5 py-4 max-w-[1040px]">
        {err && <div className="text-danger mb-4">{err}</div>}
        {!data && !err && <div className="text-muted">Loading…</div>}
        {data && <Hero data={data} />}
        {data && <Tiles data={data} />}
        {data && <Roster data={data} />}
      </div>
    </>
  );
}

function Hero({ data }: { data: OverviewData }) {
  const t = data.team;
  return (
    <div className="mb-4">
      <div className="text-[12px] text-muted mb-0.5">Team on-task now</div>
      <span className="text-[34px] font-serif font-bold text-ink leading-none">{Math.round(t.on_task_pct)}%</span>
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
        <>
          <div className="border border-border rounded-[10px] overflow-hidden bg-surface">
            <div className="grid grid-cols-[1.6fr_0.8fr_1.3fr_1.5fr_0.7fr_0.6fr] px-3.5 py-2 text-[11px] text-muted bg-bg border-b border-border">
              <span>Person</span><span>Score</span><span>Where the time went</span><span>Now</span><span>On-task</span><span className="text-right">Seen</span>
            </div>
            {all.map((c) => <Row key={c.uid} c={c} />)}
          </div>

          <div className="flex flex-wrap gap-4 mt-2.5 text-[11px] text-muted items-center">
            <Legend c="#D4AF37" t="productive" />
            <Legend c="#F4D77A" t="meeting" />
            <Legend c="rgba(176,0,32,.55)" t="distracting" />
            <Legend c="#cdcdcd" t="idle" />
            <span className="ml-auto">
              {coaching ? "Coaching view · compared to each person's own baseline" : "Evaluative view · calibrated roles vs target"}
            </span>
          </div>
        </>
      )}
    </section>
  );
}

function Row({ c }: { c: Card }) {
  const attention = c.persist || c.attention;
  const trend = c.coaching?.trend ?? 0;
  return (
    <Link
      to={`/person/${c.uid}?day=${encodeURIComponent(c.day)}`}
      className={`grid grid-cols-[1.6fr_0.8fr_1.3fr_1.5fr_0.7fr_0.6fr] items-center px-3.5 py-2.5 border-b border-border last:border-0 no-underline text-ink hover:bg-bg ${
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
      <NowCell now={c.now} />
      <div className="text-[13px]">{c.low_conf ? "—" : pct(c.adherence)}</div>
      <div className={`text-right text-[11.5px] ${c.active ? "text-good" : "text-muted"}`}>{seenLabel(c)}</div>
    </Link>
  );
}

// Live "right now" cell: current app · site, with a green dot when the last event is fresh
// (within ~2 ship cycles) and active. Shows "idle" when the latest sample was idle, and a
// muted "offline · Nm ago" when the agent hasn't reported recently.
function NowCell({ now }: { now?: Card["now"] }) {
  if (!now) return <div className="text-[11px] text-muted">—</div>;
  const ago =
    now.secs_ago == null ? "" : now.secs_ago < 90 ? "now" : now.secs_ago < 5400 ? `${Math.round(now.secs_ago / 60)}m ago` : `${(now.secs_ago / 3600).toFixed(1)}h ago`;
  // Not fresh → agent hasn't shipped in a while; show offline rather than stale activity.
  if (!now.fresh) {
    return <div className="text-[11px] text-muted truncate" title={`last event ${ago}`}>offline · {ago}</div>;
  }
  const where = now.domain || now.app || "—";
  if (now.idle) {
    return (
      <div className="flex items-center gap-1.5 text-[11.5px] text-muted min-w-0" title={`idle on ${where}`}>
        <span className="h-1.5 w-1.5 rounded-full bg-[#cdcdcd] shrink-0" />
        <span className="truncate">idle · {where}</span>
      </div>
    );
  }
  return (
    <div className="flex items-center gap-1.5 text-[11.5px] min-w-0" title={`${now.app || ""} · ${where}`}>
      <span className="h-1.5 w-1.5 rounded-full bg-good shrink-0 animate-pulse" />
      <span className="truncate">{where}</span>
    </div>
  );
}

function Legend({ c, t }: { c: string; t: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="h-2 w-2 rounded-[2px]" style={{ background: c }} /> {t}
    </span>
  );
}
