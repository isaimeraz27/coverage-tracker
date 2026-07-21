import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../auth";

type Item = { to: string; label: string; icon: string; admin?: boolean };

// Inline SVG icons keep us dependency-free (no icon lib). 18px stroke glyphs.
const ICONS: Record<string, JSX.Element> = {
  floor: <path d="M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z" />,
  people: <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" />,
  roles: <path d="M12 2l3 7h7l-5.5 4 2 7L12 17l-6.5 5 2-7L2 9h7z" />,
  machines: <path d="M2 3h20v14H2zM8 21h8M12 17v4" />,
  settings: <path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 8 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H2a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 3.6 8a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H8a1.65 1.65 0 0 0 1-1.51V2a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V8a1.65 1.65 0 0 0 1.51 1H22a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />,
};

const ITEMS: Item[] = [
  { to: "/", label: "The floor", icon: "floor" },
  { to: "/admin/users", label: "People", icon: "people", admin: true },
  { to: "/admin/roles", label: "Roles", icon: "roles", admin: true },
  { to: "/admin/machines", label: "Machines", icon: "machines", admin: true },
  { to: "/settings", label: "Settings", icon: "settings", admin: true },
];

export function Sidebar() {
  const { me, orgName } = useAuth();
  const loc = useLocation();
  const items = ITEMS.filter((it) => !it.admin || me?.role === "admin");
  return (
    <aside className="w-[172px] shrink-0 bg-ink py-3.5 flex flex-col min-h-screen">
      <Link to="/" className="flex items-center gap-2 px-3.5 pb-4 no-underline">
        <img src="/brand/coverage-mark.png" alt="" className="h-[22px] w-[22px] rounded-[5px]" />
        <span className="text-white font-medium text-[15px] tracking-wide">{orgName}</span>
      </Link>
      <nav className="px-2 flex flex-col gap-0.5">
        {items.map((it) => {
          const active = it.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(it.to);
          return (
            <Link
              key={it.to}
              to={it.to}
              className={`flex items-center gap-2.5 px-2.5 py-2 rounded-[7px] text-[13.5px] no-underline ${
                active ? "bg-gold/[.14] text-gold-l" : "text-[#c9c9c9] hover:text-white"
              }`}
            >
              <svg viewBox="0 0 24 24" width={17} height={17} fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
                {ICONS[it.icon]}
              </svg>
              {it.label}
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
