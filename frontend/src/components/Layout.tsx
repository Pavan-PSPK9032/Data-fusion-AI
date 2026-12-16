import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useState } from "react";
import {
  LayoutDashboard,
  UploadCloud,
  Database,
  Activity,
  BarChart3,
  Lightbulb,
  TrendingUp,
  FileText,
  History,
  Settings,
  ShieldCheck,
  GitMerge,
  Menu,
  X,
  LogOut,
  Sparkles,
  LineChart,
  ChevronRight,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { cn } from "../lib/utils";

const NAV = [
  { to: "/app", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/app/upload", label: "Upload & ETL", icon: UploadCloud },
  { to: "/app/datasets", label: "Datasets", icon: Database },
  { to: "/app/jobs", label: "ETL Processing", icon: Activity },
  { to: "/app/integrations", label: "Integrations", icon: GitMerge },
  { to: "/app/visualizations", label: "Visualizations", icon: BarChart3 },
  { to: "/app/analytics", label: "Analytics", icon: LineChart },
  { to: "/app/insights", label: "Insights", icon: Lightbulb },
  { to: "/app/forecast", label: "Forecasting", icon: TrendingUp },
  { to: "/app/reports", label: "Reports", icon: FileText },
  { to: "/app/history", label: "Analysis History", icon: History },
  { to: "/app/settings", label: "Profile & Settings", icon: Settings },
];

function TopBreadcrumb() {
  const location = useLocation();
  const parts = location.pathname.split("/").filter(Boolean);
  return (
    <div className="hidden items-center gap-1 text-xs text-ink-400 md:flex">
      {parts.map((p, i) => (
        <span key={i} className="flex items-center gap-1">
          {i > 0 && <ChevronRight className="h-3 w-3" />}
          <span className={i === parts.length - 1 ? "font-medium text-ink-700" : ""}>{decodeURIComponent(p).replace(/-/g, " ")}</span>
        </span>
      ))}
    </div>
  );
}

export default function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleLogout = () => {
    logout();
    navigate("/");
  };

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    cn(
      "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
      isActive ? "bg-brand-50 text-brand-700" : "text-ink-600 hover:bg-ink-100 hover:text-ink-900",
    );

  const sidebar = (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2.5 px-4 py-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-700 text-white shadow-sm">
          <Sparkles className="h-5 w-5" />
        </div>
        <div>
          <div className="text-sm font-bold tracking-tight text-ink-900">DataFusion AI</div>
          <div className="text-[11px] text-ink-400">ETL · Analytics · Insights</div>
        </div>
      </div>
      <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 pb-4">
        {NAV.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end as boolean | undefined} className={linkClass} onClick={() => setMobileOpen(false)}>
            <item.icon className="h-4 w-4 shrink-0" />
            {item.label}
          </NavLink>
        ))}
        {user?.role === "admin" && (
          <>
            <div className="px-3 pb-1 pt-4 text-[10px] font-semibold uppercase tracking-wider text-ink-400">Administration</div>
            <NavLink to="/app/admin" className={linkClass} onClick={() => setMobileOpen(false)}>
              <ShieldCheck className="h-4 w-4 shrink-0" />
              Admin Panel
            </NavLink>
          </>
        )}
      </nav>
      <div className="border-t border-ink-100 p-3">
        <div className="mb-2 flex items-center gap-2.5 rounded-lg px-2 py-1.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-ink-900 text-xs font-semibold text-white">
            {(user?.full_name || user?.email || "U").slice(0, 1).toUpperCase()}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-semibold text-ink-800">{user?.full_name || "User"}</div>
            <div className="truncate text-[11px] text-ink-400">{user?.email}</div>
          </div>
        </div>
        <button onClick={handleLogout} className="btn-ghost w-full justify-start text-xs">
          <LogOut className="h-3.5 w-3.5" /> Sign out
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-ink-50">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 border-r border-ink-200 bg-white lg:block">{sidebar}</aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-ink-950/40" onClick={() => setMobileOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64 bg-white shadow-pop">
            <button className="absolute right-3 top-4 rounded-lg p-1 text-ink-500 hover:bg-ink-100" onClick={() => setMobileOpen(false)}>
              <X className="h-4 w-4" />
            </button>
            {sidebar}
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col lg:pl-60">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-ink-200 bg-white/85 px-4 backdrop-blur">
          <button className="rounded-lg p-2 text-ink-600 hover:bg-ink-100 lg:hidden" onClick={() => setMobileOpen(true)} aria-label="Open menu">
            <Menu className="h-5 w-5" />
          </button>
          <TopBreadcrumb />
          <div className="ml-auto flex items-center gap-2">
            <a href="/api/docs" target="_blank" rel="noreferrer" className="btn-ghost hidden text-xs sm:inline-flex">
              API Docs
            </a>
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1400px] flex-1 p-4 sm:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

export function PageHeader({ title, description, actions }: { title: string; description?: string; actions?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-ink-900 sm:text-2xl">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-ink-500">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
