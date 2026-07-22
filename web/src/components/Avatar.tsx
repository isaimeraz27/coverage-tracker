// Initials circle with a deterministic brand-tinted background (by name hash).
const TINTS = [
  ["#f4e4c4", "#7a5a00"],
  ["#e4eee4", "#2a5a2a"],
  ["#e6eef6", "#274b6d"],
  ["#f6e6ea", "#7a2a3d"],
] as const;

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  const a = parts[0]?.[0] ?? "";
  const b = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (a + b).toUpperCase() || "?";
}

export function Avatar({ name, size = 28 }: { name: string; size?: number }) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  const [bg, fg] = TINTS[h % TINTS.length];
  return (
    <span
      style={{ width: size, height: size, background: bg, color: fg, fontSize: size * 0.4 }}
      className="inline-flex items-center justify-center rounded-full font-sans font-medium shrink-0"
    >
      {initials(name)}
    </span>
  );
}
