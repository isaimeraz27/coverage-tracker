import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, Person, localDay } from "../lib/api";
import { TopBar } from "../components/TopBar";
import { ScoreDonut } from "../components/ScoreDonut";
import { Avatar } from "../components/Avatar";
import { daySummary, pct } from "../lib/format";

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
