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
