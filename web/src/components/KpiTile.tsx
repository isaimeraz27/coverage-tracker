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
