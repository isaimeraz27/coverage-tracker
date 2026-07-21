import { useCallback, useEffect, useState } from "react";
import { api, Overview as OverviewData, localDay, shiftLocalDay } from "../lib/api";
import { TopBar } from "../components/TopBar";
import { KpiTile } from "../components/KpiTile";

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
