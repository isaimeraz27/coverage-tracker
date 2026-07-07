import { useEffect, useState } from "react";
import { api, Category, Mode, Settings as S } from "../lib/api";
import { Masthead } from "../components/Masthead";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function Settings() {
  const [s, setS] = useState<S | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    api.getSettings().then(setS);
  }, []);

  if (!s) return <Shell><div className="text-muted">Loading…</div></Shell>;

  const days = new Set((s.work_days || "").split(",").filter(Boolean).map(Number));
  const set = (patch: Partial<S>) => setS({ ...s, ...patch } as S);

  async function save(patch: Partial<S>) {
    const next = await api.putSettings(patch);
    setS(next);
    setSaved(true);
    setTimeout(() => setSaved(false), 1500);
  }

  function toggleDay(i: number) {
    const d = new Set(days);
    d.has(i) ? d.delete(i) : d.add(i);
    set({ work_days: [...d].sort().join(",") });
  }

  return (
    <Shell mode={s.mode}>
      <div className="max-w-[640px]">
        <h1 className="font-serif text-2xl font-bold mb-4">Settings</h1>

        {/* MODE TOGGLE — the coaching/evaluative switch */}
        <div className="card mb-4">
          <h3 className="font-serif font-semibold mb-1">Presentation mode</h3>
          <p className="text-muted text-[13px] mb-3">
            Coaching compares people to their own baseline (no pass/fail). Evaluative compares
            calibrated roles to their target. Uncalibrated roles always show as coaching.
          </p>
          <div className="flex gap-2">
            {(["coaching", "evaluative"] as Mode[]).map((m) => (
              <button
                key={m}
                onClick={() => save({ mode: m })}
                className={`flex-1 border rounded px-3 py-2 capitalize ${
                  s.mode === m ? "border-gold bg-gold/10 font-semibold" : "border-border"
                }`}
              >
                {m}
              </button>
            ))}
          </div>
        </div>

        <div className="card mb-4">
          <h3 className="font-serif font-semibold mb-3">Work hours</h3>
          <div className="flex items-center gap-2 mb-3 text-[13px]">
            <span>From</span>
            <input
              type="number"
              className="w-16 border border-border rounded px-2 py-1"
              value={s.work_start}
              onChange={(e) => set({ work_start: e.target.value })}
            />
            <span>to</span>
            <input
              type="number"
              className="w-16 border border-border rounded px-2 py-1"
              value={s.work_end}
              onChange={(e) => set({ work_end: e.target.value })}
            />
            <span>(local hour)</span>
          </div>
          <div className="flex gap-1.5 mb-3">
            {DAYS.map((d, i) => (
              <button
                key={d}
                onClick={() => toggleDay(i)}
                className={`px-2.5 py-1 rounded text-[12px] border ${
                  days.has(i) ? "border-gold bg-gold/10 font-semibold" : "border-border text-muted"
                }`}
              >
                {d}
              </button>
            ))}
          </div>
          <button
            className="bg-ink text-white rounded px-4 py-1.5 text-[13px]"
            onClick={() => save({ work_start: s.work_start, work_end: s.work_end, work_days: s.work_days })}
          >
            Save work hours
          </button>
        </div>

        <div className="card mb-4">
          <h3 className="font-serif font-semibold mb-3">Organization</h3>
          <LabeledSave label="Organization name" value={s.org_name} onSave={(v) => save({ org_name: v })} />
          <LabeledSave
            label="Setup password (employees type this to enroll)"
            value={s.enroll_password}
            onSave={(v) => save({ enroll_password: v })}
          />
        </div>

        <ScreenshotsCard s={s} save={save} />

        {saved && <div className="text-good text-[13px]">Saved.</div>}
      </div>
    </Shell>
  );
}

function LabeledSave({ label, value, onSave }: { label: string; value: string; onSave: (v: string) => void }) {
  const [v, setV] = useState(value);
  return (
    <div className="mb-3">
      <label className="block text-[12px] text-muted mb-1">{label}</label>
      <div className="flex gap-2">
        <input className="flex-1 border border-border rounded px-3 py-1.5" value={v} onChange={(e) => setV(e.target.value)} />
        <button className="bg-ink text-white rounded px-3 text-[13px]" onClick={() => onSave(v)}>
          Save
        </button>
      </div>
    </div>
  );
}

const POLICIES = ["never", "eligible", "blur"];

// Defaults applied when a setting key has never been saved (keys are absent until first write).
const SS_DEFAULTS = { cooldown_s: "300", max_per_hour: "6", distraction_trigger_s: "90" };

function ScreenshotsCard({ s, save }: { s: S; save: (patch: Partial<S>) => Promise<void> }) {
  const on = s["screenshots.enabled"] === "1";

  // Local, editable copies of the numeric/toggle settings (seeded with defaults for missing keys).
  const [cooldown, setCooldown] = useState(s["screenshots.cooldown_s"] ?? SS_DEFAULTS.cooldown_s);
  const [maxPerHour, setMaxPerHour] = useState(s["screenshots.max_per_hour"] ?? SS_DEFAULTS.max_per_hour);
  const [trigger, setTrigger] = useState(
    s["screenshots.distraction_trigger_s"] ?? SS_DEFAULTS.distraction_trigger_s,
  );
  const [captureMeetings, setCaptureMeetings] = useState(s["screenshots.capture_meetings"] === "1");
  const [blurDefault, setBlurDefault] = useState(s["screenshots.blur_default"] === "1");

  const [cats, setCats] = useState<Category[] | null>(null);
  const [purged, setPurged] = useState<Record<string, number> | null>(null);
  const [purging, setPurging] = useState(false);

  useEffect(() => {
    if (on && cats === null) api.categories().then((r) => setCats(r.categories));
  }, [on, cats]);

  function saveDetails() {
    save({
      "screenshots.cooldown_s": cooldown,
      "screenshots.max_per_hour": maxPerHour,
      "screenshots.distraction_trigger_s": trigger,
      "screenshots.capture_meetings": captureMeetings ? "1" : "0",
      "screenshots.blur_default": blurDefault ? "1" : "0",
    });
  }

  async function setPolicy(sub_category: string, policy: string) {
    const r = await api.setCategoryCapturePolicy(sub_category, policy);
    setCats(r.categories);
  }

  async function purge() {
    setPurging(true);
    try {
      const r = await api.purgeNow();
      setPurged(r.purged);
    } finally {
      setPurging(false);
    }
  }

  return (
    <div className="card mb-4">
      <h3 className="font-serif font-semibold mb-1">Screenshots</h3>
      <p className="text-muted text-[13px] mb-3">
        Screenshots are captured only at flagged moments (sustained distraction), never on
        customer-data screens. Blurred by default; every reveal is audited; images auto-delete after
        7 days.
      </p>

      <div className="flex items-center justify-between border border-border rounded px-3 py-2 mb-3">
        <span className="text-[13px]">Smart screenshots</span>
        <button
          role="switch"
          aria-checked={on}
          onClick={() => save({ "screenshots.enabled": on ? "0" : "1" })}
          className={`border rounded px-3 py-1 text-[13px] ${
            on ? "border-gold bg-gold/10 font-semibold" : "border-border text-muted"
          }`}
        >
          {on ? "On" : "Off"}
        </button>
      </div>

      {on && s["screenshots.host_encrypted"] !== "1" && (
        <div className="bg-danger/10 border border-danger text-danger rounded px-3 py-2 text-[13px] mb-3">
          <b>⚠ Capture is blocked:</b> this host isn&rsquo;t attested as encrypted. Screenshots stay
          OFF until the server is deployed on an OS-encrypted volume and started with{" "}
          <code className="font-mono">TRACKER_SCREENSHOTS_HOST_ENCRYPTED=1</code>. The setting is
          saved, but no screenshots will be captured or stored until then.
        </div>
      )}

      {on && (
        <>
          <div className="grid grid-cols-3 gap-2 mb-3">
            <NumberField label="Cooldown" hint="seconds" value={cooldown} onChange={setCooldown} />
            <NumberField label="Max captures" hint="per hour" value={maxPerHour} onChange={setMaxPerHour} />
            <NumberField label="Distraction trigger" hint="seconds" value={trigger} onChange={setTrigger} />
          </div>

          <div className="flex flex-col gap-2 mb-3">
            <ToggleRow
              label="Capture during meetings"
              on={captureMeetings}
              onToggle={() => setCaptureMeetings((v) => !v)}
            />
            <ToggleRow
              label="Blur by default"
              on={blurDefault}
              onToggle={() => setBlurDefault((v) => !v)}
            />
          </div>

          <button className="bg-ink text-white rounded px-4 py-1.5 text-[13px] mb-4" onClick={saveDetails}>
            Save screenshot settings
          </button>

          <div className="border-t border-border pt-3 mb-4">
            <h4 className="font-serif font-semibold text-[14px] mb-1">Per-category capture policy</h4>
            <p className="text-muted text-[12px] mb-2">
              Only &lsquo;eligible&rsquo; (and &lsquo;blur&rsquo;) categories can ever be captured —
              everything defaults to never.
            </p>
            {cats === null ? (
              <div className="text-muted text-[13px]">Loading…</div>
            ) : cats.length === 0 ? (
              <div className="text-muted text-[13px]">No categories yet.</div>
            ) : (
              <div className="flex flex-col gap-1">
                {cats.map((c) => (
                  <div
                    key={c.sub_category}
                    className="flex items-center justify-between gap-2 text-[13px] py-0.5"
                  >
                    <span className="truncate">
                      {c.sub_category}
                      <span className="text-muted"> · {c.coarse_class}</span>
                    </span>
                    <select
                      className="border border-border rounded px-2 py-1 text-[12px]"
                      aria-label={`Capture policy for ${c.sub_category}`}
                      value={c.capture_policy}
                      onChange={(e) => setPolicy(c.sub_category, e.target.value)}
                    >
                      {POLICIES.map((p) => (
                        <option key={p} value={p}>
                          {p}
                        </option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="border-t border-border pt-3">
            <h4 className="font-serif font-semibold text-[14px] mb-1">Retention</h4>
            <div className="flex items-center gap-3">
              <button
                className="bg-ink text-white rounded px-4 py-1.5 text-[13px] disabled:opacity-50"
                onClick={purge}
                disabled={purging}
              >
                {purging ? "Purging…" : "Purge expired data now"}
              </button>
              {purged && (
                <span className="text-good text-[13px]">
                  Purged: {Object.entries(purged).map(([k, v]) => `${k} ${v}`).join(", ") || "nothing"}
                </span>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function NumberField({
  label,
  hint,
  value,
  onChange,
}: {
  label: string;
  hint: string;
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <div>
      <label className="block text-[12px] text-muted mb-1">{label}</label>
      <input
        type="number"
        className="w-full border border-border rounded px-2 py-1 text-[13px]"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <span className="text-[11px] text-muted">{hint}</span>
    </div>
  );
}

function ToggleRow({ label, on, onToggle }: { label: string; on: boolean; onToggle: () => void }) {
  return (
    <div className="flex items-center justify-between border border-border rounded px-3 py-2">
      <span className="text-[13px]">{label}</span>
      <button
        role="switch"
        aria-checked={on}
        onClick={onToggle}
        className={`border rounded px-3 py-1 text-[13px] ${
          on ? "border-gold bg-gold/10 font-semibold" : "border-border text-muted"
        }`}
      >
        {on ? "On" : "Off"}
      </button>
    </div>
  );
}

function Shell({ children, mode }: { children: React.ReactNode; mode?: Mode }) {
  return (
    <div className="min-h-screen">
      <Masthead title="Settings" mode={mode} />
      <div className="max-w-[1000px] mx-auto px-6 py-5">{children}</div>
    </div>
  );
}
