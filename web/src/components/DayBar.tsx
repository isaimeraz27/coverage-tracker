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
