import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { api, Mode } from "../lib/api";

export function TopBar({ title, right, mode }: { title: string; right?: React.ReactNode; mode?: Mode }) {
  const { me, setMe } = useAuth();
  const nav = useNavigate();
  async function logout() {
    await api.logout();
    setMe(null);
    nav("/login");
  }
  return (
    <header className="flex items-center gap-2.5 px-5 py-3 border-b border-border bg-surface">
      <span className="text-[19px] font-serif font-medium text-ink">{title}</span>
      {mode && (
        <span
          className={`text-[11px] px-2 py-0.5 rounded ${
            mode === "coaching" ? "bg-gold/15 text-ink" : "bg-ink/10 text-ink"
          }`}
          title={
            mode === "coaching"
              ? "Coaching: compared to each person's own baseline. No pass/fail."
              : "Evaluative: compared to calibrated role targets."
          }
        >
          {mode}
        </span>
      )}
      <div className="ml-auto flex items-center gap-4 text-[13px]">
        {right}
        {me && (
          <button onClick={logout} className="text-muted hover:text-ink">
            {me.display_name} · sign out
          </button>
        )}
      </div>
    </header>
  );
}
