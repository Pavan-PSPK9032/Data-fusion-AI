import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Database, UploadCloud, FileText, Activity, ArrowRight, TrendingUp, Lightbulb, BarChart3, CheckCircle2, AlertTriangle } from "lucide-react";
import { api } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { PageHeader } from "../components/Layout";
import { Card, EmptyState, ErrorBox, GradeBadge, PageLoader, ScoreBar, StatusBadge } from "../components/ui";
import { formatBytes, formatDate, formatNumber, timeAgo } from "../lib/utils";

function StatCard({ label, value, hint, icon, to }: { label: string; value: string | number; hint?: string; icon: React.ReactNode; to?: string }) {
  const inner = (
    <Card className="flex items-start gap-3 p-4 transition-colors hover:border-brand-300">
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">{icon}</div>
      <div className="min-w-0">
        <div className="text-xs font-medium text-ink-500">{label}</div>
        <div className="mt-0.5 text-xl font-bold text-ink-900">{value}</div>
        {hint && <div className="text-[11px] text-ink-400">{hint}</div>}
      </div>
    </Card>
  );
  return to ? <Link to={to}>{inner}</Link> : inner;
}

export default function Overview() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const datasetsQ = useQuery({ queryKey: ["datasets", "recent"], queryFn: () => api.listDatasets({ page_size: 8, sort: "created_at", order: "desc" }) });
  const jobsQ = useQuery({
    queryKey: ["jobs", "recent"],
    queryFn: () => api.listJobs({ page_size: 6 }),
    refetchInterval: (query) => {
      const items = (query.state.data as any)?.items || [];
      return items.some((j: any) => j.status === "running" || j.status === "queued") ? 2000 : false;
    },
  });
  const reportsQ = useQuery({ queryKey: ["reports", "recent"], queryFn: () => api.listReports({ page_size: 4 }) });
  const historyQ = useQuery({ queryKey: ["history", "recent"], queryFn: () => api.history({ page_size: 4 }) });

  if (datasetsQ.isLoading) return <PageLoader label="Loading your workspace…" />;
  if (datasetsQ.isError) return <ErrorBox message={(datasetsQ.error as Error).message} onRetry={() => datasetsQ.refetch()} />;

  const datasets = datasetsQ.data?.items || [];
  const ready = datasets.filter((d) => d.status === "ready");
  const totalRows = datasets.reduce((sum, d) => sum + (d.row_count || 0), 0);
  const scored = ready.filter((d) => d.quality_score !== null);
  const avgQuality = scored.length ? scored.reduce((s, d) => s + (d.quality_score || 0), 0) / scored.length : null;
  const activeJobs = (jobsQ.data?.items || []).filter((j) => j.status === "running" || j.status === "queued");

  const firstReady = ready[0];

  return (
    <div>
      <PageHeader
        title={`Welcome back, ${user?.full_name?.split(" ")[0] || "there"}`}
        description="Upload a file to run the automatic ETL pipeline, or open a ready dataset to see dashboards, insights and forecasts."
        actions={
          <Link to="/app/upload" className="btn-primary">
            <UploadCloud className="h-4 w-4" /> Upload data
          </Link>
        }
      />

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Datasets" value={formatNumber(datasetsQ.data?.total || 0)} hint={`${ready.length} ready in recent list`} icon={<Database className="h-4 w-4" />} to="/app/datasets" />
        <StatCard label="Rows loaded" value={formatNumber(totalRows)} hint="Across recent datasets" icon={<BarChart3 className="h-4 w-4" />} to="/app/datasets" />
        <StatCard label="Average quality" value={avgQuality !== null ? `${avgQuality.toFixed(0)}/100` : "—"} hint={scored.length ? `${scored.length} dataset(s) scored` : "Upload a dataset to see quality"} icon={<CheckCircle2 className="h-4 w-4" />} to="/app/datasets" />
        <StatCard label="Active ETL jobs" value={activeJobs.length} hint={activeJobs.length ? "Processing now" : "Queue is idle"} icon={<Activity className="h-4 w-4" />} to="/app/jobs" />
      </div>

      {firstReady && (
        <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {[
            { to: `/app/visualizations?dataset=${firstReady.id}`, label: "Visualizations", text: `Dashboards for ${firstReady.name}`, icon: BarChart3 },
            { to: `/app/analytics?dataset=${firstReady.id}`, label: "Automated analytics", text: "Statistics and business metrics", icon: TrendingUp },
            { to: `/app/insights?dataset=${firstReady.id}`, label: "Business insights", text: "Evidence-based findings", icon: Lightbulb },
            { to: `/app/forecast?dataset=${firstReady.id}`, label: "Forecasting", text: "Monthly projections", icon: TrendingUp },
          ].map((a) => (
            <Link key={a.label} to={a.to} className="card flex items-center gap-3 p-4 transition-colors hover:border-brand-300">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-ink-900 text-white">
                <a.icon className="h-4 w-4" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-semibold text-ink-900">{a.label}</div>
                <div className="truncate text-xs text-ink-500">{a.text}</div>
              </div>
              <ArrowRight className="h-4 w-4 text-ink-300" />
            </Link>
          ))}
        </div>
      )}

      <div className="mt-5 grid gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <div className="flex items-center justify-between border-b border-ink-100 px-4 py-3">
            <h2 className="section-title">Recent datasets</h2>
            <Link to="/app/datasets" className="text-xs font-semibold text-brand-600 hover:text-brand-700">
              View all
            </Link>
          </div>
          {datasets.length === 0 ? (
            <EmptyState
              title="No datasets yet"
              description="Upload a CSV, Excel, JSON, PDF or other supported file. The ETL engine processes it automatically."
              action={
                <Link to="/app/upload" className="btn-primary">
                  <UploadCloud className="h-4 w-4" /> Upload your first file
                </Link>
              }
            />
          ) : (
            <div className="divide-y divide-ink-100">
              {datasets.map((d) => (
                <button key={d.id} onClick={() => navigate(`/app/datasets/${d.id}`)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-ink-50/70">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-ink-100 text-[10px] font-bold uppercase text-ink-600">{d.format.slice(0, 4)}</div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium text-ink-900">{d.name}</div>
                    <div className="truncate text-xs text-ink-400">
                      {formatNumber(d.row_count)} rows · {d.column_count} cols · {formatBytes(d.size_bytes)} · {timeAgo(d.created_at)}
                    </div>
                  </div>
                  <StatusBadge status={d.status} />
                  <GradeBadge grade={d.quality_grade} />
                </button>
              ))}
            </div>
          )}
        </Card>

        <div className="space-y-5">
          <Card>
            <div className="flex items-center justify-between border-b border-ink-100 px-4 py-3">
              <h2 className="section-title">Recent ETL jobs</h2>
              <Link to="/app/jobs" className="text-xs font-semibold text-brand-600 hover:text-brand-700">
                View all
              </Link>
            </div>
            {(jobsQ.data?.items || []).length === 0 ? (
              <div className="px-4 py-8 text-center text-sm text-ink-400">No jobs yet.</div>
            ) : (
              <div className="divide-y divide-ink-100">
                {(jobsQ.data?.items || []).map((j) => (
                  <div key={j.id} className="px-4 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-medium text-ink-800">{j.dataset_name || "Dataset"}</span>
                      <StatusBadge status={j.status} />
                    </div>
                    <div className="mt-1 flex items-center gap-2 text-[11px] text-ink-400">
                      <span>{j.stage}</span>
                      <span>·</span>
                      <span>{formatDate(j.created_at)}</span>
                    </div>
                    {(j.status === "running" || j.status === "queued") && (
                      <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-ink-100">
                        <div className="h-full rounded-full bg-brand-600 transition-all" style={{ width: `${j.progress}%` }} />
                      </div>
                    )}
                    {j.error && (
                      <div className="mt-1 flex items-start gap-1 text-[11px] text-red-600">
                        <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                        <span className="line-clamp-2">{j.error}</span>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card>
            <div className="flex items-center justify-between border-b border-ink-100 px-4 py-3">
              <h2 className="section-title">Reports & history</h2>
            </div>
            <div className="space-y-1 p-2">
              {(reportsQ.data?.items || []).slice(0, 3).map((r) => (
                <Link key={r.id} to="/app/reports" className="flex items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-ink-50">
                  <FileText className="h-3.5 w-3.5 text-ink-400" />
                  <span className="min-w-0 flex-1 truncate text-xs text-ink-700">{r.title}</span>
                  <span className="text-[10px] font-semibold uppercase text-ink-400">{r.format}</span>
                </Link>
              ))}
              {(historyQ.data?.items || []).slice(0, 3).map((h) => (
                <Link key={h.id} to={`/app/history?id=${h.id}`} className="flex items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-ink-50">
                  <Activity className="h-3.5 w-3.5 text-ink-400" />
                  <span className="min-w-0 flex-1 truncate text-xs text-ink-700">{h.title}</span>
                  <span className="text-[10px] text-ink-400">{timeAgo(h.created_at)}</span>
                </Link>
              ))}
              {(reportsQ.data?.items || []).length === 0 && (historyQ.data?.items || []).length === 0 && (
                <div className="px-2 py-6 text-center text-sm text-ink-400">Nothing generated yet.</div>
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
