import clsx from "clsx";
import { CalendarRange, LogOut, Menu, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Navigate, NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../../lib/auth";
import { NAV } from "../../nav";
import { PageSpinner } from "../ui/States";

const groups = [...new Set(NAV.map((n) => n.group))];

function SidebarContent({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Main" className="flex h-full flex-col">
      <div className="flex items-center gap-2.5 px-5 py-5">
        <span className="grid size-9 place-items-center rounded-xl bg-brand-600 text-white"><CalendarRange className="size-5" aria-hidden /></span>
        <div className="leading-tight">
          <p className="text-sm font-semibold text-ink">Timetable Studio</p>
          <p className="text-xs text-muted">School administration</p>
        </div>
      </div>
      <div className="flex-1 space-y-5 overflow-y-auto px-3 pb-4">
        {groups.map((g) => (
          <div key={g}>
            <p className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-muted/80">{g}</p>
            <ul className="space-y-0.5">
              {NAV.filter((n) => n.group === g).map(({ to, label, icon: Icon, ready }) => (
                <li key={to}>
                  <NavLink to={to} end={to === "/"} onClick={onNavigate}
                    className={({ isActive }) => clsx("flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                      isActive ? "bg-brand-50 text-brand-700" : "text-muted hover:bg-surface hover:text-ink")}>
                    <Icon className="size-[18px] shrink-0" aria-hidden />
                    <span className="flex-1 truncate">{label}</span>
                    {!ready && <span className="rounded bg-surface px-1.5 py-0.5 text-[10px] font-semibold uppercase text-muted">Soon</span>}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </nav>
  );
}

export function AppLayout() {
  const { status, me, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);

  if (status === "loading") return <PageSpinner label="Restoring your session…" />;
  if (status === "anonymous") return <Navigate to="/login" replace state={{ from: loc.pathname }} />;

  return (
    <div className="flex h-full bg-surface">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-2 focus:rounded focus:bg-white focus:px-3 focus:py-2">Skip to content</a>
      <aside className="hidden w-72 shrink-0 border-r border-line bg-white lg:block"><SidebarContent /></aside>

      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button aria-label="Close menu" className="absolute inset-0 bg-ink/40" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-72 bg-white shadow-xl">
            <button aria-label="Close menu" onClick={() => setOpen(false)} className="absolute right-3 top-4 rounded p-1 text-muted hover:bg-surface"><X className="size-5" /></button>
            <SidebarContent onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 items-center justify-between border-b border-line bg-white px-4 lg:px-8">
          <button aria-label="Open menu" onClick={() => setOpen(true)} className="rounded-lg p-2 text-muted hover:bg-surface lg:hidden"><Menu className="size-5" /></button>
          <div className="hidden lg:block" />
          <div className="flex items-center gap-3">
            <div className="text-right leading-tight">
              <p className="max-w-[14rem] truncate text-sm font-medium text-ink">{me?.email}</p>
              <p className="text-xs capitalize text-muted">{me?.role}</p>
            </div>
            <button onClick={logout} className="inline-flex items-center gap-2 rounded-lg border border-line px-3 py-2 text-sm font-medium text-muted hover:bg-surface hover:text-ink">
              <LogOut className="size-4" aria-hidden /> Sign out
            </button>
          </div>
        </header>
        <main id="main" tabIndex={-1} className="flex-1 overflow-y-auto p-4 lg:p-8">
          <div className="mx-auto max-w-6xl"><Outlet /></div>
        </main>
      </div>
    </div>
  );
}
