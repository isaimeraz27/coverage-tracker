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
