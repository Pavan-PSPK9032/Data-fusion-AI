import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, Users, Database, Activity, HardDrive, AlertTriangle, RefreshCw, Server, Settings2 } from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import type { AdminOverview, ETLJob } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { Badge, Card, EmptyState, ErrorBox, PageLoader, ProgressBar, StatusBadge, Tabs } from "../components/ui";
import { formatBytes, formatDate, formatDuration, formatNumber } from "../lib/utils";

function Stat({ label, value, sub, icon }: { label: string; value: string | number; sub?: string; icon: React.ReactNode }) {
  return (
    <Card className="flex items-start gap-3 p-4">
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">{icon}</div>
      <div className="min-w-0">
        <div className="text-xs text-ink-500">{label}</div>
        <div className="mt-0.5 text-xl font-bold text-ink-900">{value}</div>
        {sub && <div className="text-[11px] text-ink-400">{sub}</div>}
      </div>
    </Card>
  );
}

function AdminUsers() {
  const queryClient = useQueryClient();
  const [search, setSearchInput] = useState("");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const usersQ = useQuery({ queryKey: ["admin", "users", q], queryFn: () => api.adminUsers({ search: q, page_size: 50 }) });

  const update = async (id: string, body: { is_active?: boolean; role?: string }, label: string) => {
    setBusy(id);
    try {
      await api.adminUpdateUser(id, body);
      toast.success(`User updated: ${label}`);
      queryClient.invalidateQueries({ queryKey: ["admin", "users"] });
    } catch (err: any) {
      toast.error(err.message || "Update failed.");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-4">
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setQ(search.trim());
        }}
      >
        <input className="input max-w-xs" placeholder="Search name, email or organization…" value={search} onChange={(e) => setSearchInput(e.target.value)} />
        <button className="btn-secondary" type="submit">Search</button>
      </form>
      <Card>
        {usersQ.isLoading ? (
          <PageLoader />
        ) : usersQ.isError ? (
          <div className="p-4"><ErrorBox message={(usersQ.error as Error).message} onRetry={() => usersQ.refetch()} /></div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>User</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th className="text-right">Datasets</th>
                  <th className="text-right">Jobs</th>
                  <th className="text-right">Storage</th>
                  <th>Joined</th>
                  <th>Last login</th>
                  <th className="text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {(usersQ.data?.items || []).map((u: any) => (
                  <tr key={u.id}>
                    <td>
                      <div className="font-medium text-ink-900">{u.full_name || "—"}</div>
                      <div className="text-xs text-ink-400">{u.email}{u.organization ? ` · ${u.organization}` : ""}</div>
                    </td>
                    <td><Badge tone={u.role === "admin" ? "brand" : "neutral"}>{u.role}</Badge></td>
                    <td><Badge tone={u.is_active ? "success" : "danger"}>{u.is_active ? "Active" : "Deactivated"}</Badge></td>
                    <td className="text-right tabular-nums">{formatNumber(u.dataset_count)}</td>
                    <td className="text-right tabular-nums">{formatNumber(u.job_count)}</td>
                    <td className="text-right tabular-nums">{formatBytes(u.storage_bytes)}</td>
                    <td className="text-xs">{formatDate(u.created_at, false)}</td>
                    <td className="text-xs">{formatDate(u.last_login_at)}</td>
                    <td>
                      <div className="flex justify-end gap-1.5">
                        <button
                          className="btn-secondary px-2 py-1 text-xs"
                          disabled={busy === u.id}
                          onClick={() => update(u.id, { is_active: !u.is_active }, u.is_active ? "deactivated" : "activated")}
                        >
                          {u.is_active ? "Deactivate" : "Activate"}
                        </button>
                        <button
                          className="btn-secondary px-2 py-1 text-xs"
                          disabled={busy === u.id}
                          onClick={() => update(u.id, { role: u.role === "admin" ? "user" : "admin" }, u.role === "admin" ? "role set to user" : "promoted to admin")}
                        >
                          {u.role === "admin" ? "Make user" : "Make admin"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <p className="text-xs text-ink-400">Administrators can see usage metadata and account status only. Private dataset contents, rows and reports are never shown here.</p>
    </div>
  );
}

function AdminJobs() {
  const [status, setStatus] = useState("");
  const jobsQ = useQuery({ queryKey: ["admin", "jobs", status], queryFn: () => api.adminJobs({ status: status || undefined, page_size: 50 }), refetchInterval: 5000 });
  return (
    <div className="space-y-4">
      <select className="input w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">All statuses</option>
        <option value="queued">Queued</option>
        <option value="running">Running</option>
        <option value="completed">Completed</option>
        <option value="failed">Failed</option>
        <option value="cancelled">Cancelled</option>
      </select>
      <Card>
        {jobsQ.isLoading ? <PageLoader /> : jobsQ.isError ? <div className="p-4"><ErrorBox message={(jobsQ.error as Error).message} /></div> : (
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Dataset</th>
                  <th>User</th>
                  <th>Status</th>
                  <th>Stage</th>
                  <th className="text-right">Progress</th>
                  <th className="text-right">Rows loaded</th>
                  <th className="text-right">Duration</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {(jobsQ.data?.items || []).map((j: ETLJob) => (
                  <tr key={j.id}>
                    <td className="font-medium text-ink-800">{j.dataset_name || "—"}</td>
                    <td className="text-xs">{j.user_email || "—"}</td>
                    <td><StatusBadge status={j.status} /></td>
                    <td className="text-xs">{j.stage}</td>
                    <td className="text-right tabular-nums">{j.progress}%</td>
                    <td className="text-right tabular-nums">{formatNumber(j.rows_loaded)}</td>
                    <td className="text-right tabular-nums">{formatDuration(j.duration_ms)}</td>
                    <td className="text-xs text-ink-500">{formatDate(j.created_at)}</td>
                  </tr>
                ))}
                {!(jobsQ.data?.items || []).length && <tr><td colSpan={8} className="py-8 text-center text-sm text-ink-400">No jobs found.</td></tr>}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

function AdminErrors() {
  const errQ = useQuery({ queryKey: ["admin", "errors"], queryFn: () => api.adminErrors({ page_size: 50 }) });
  if (errQ.isLoading) return <PageLoader />;
  if (errQ.isError) return <ErrorBox message={(errQ.error as Error).message} onRetry={() => errQ.refetch()} />;
  const items = errQ.data?.items || [];
  if (!items.length) return <Card><EmptyState icon={<ShieldCheck className="h-5 w-5" />} title="No errors logged" description="Application and ETL errors will appear here." /></Card>;
  return (
    <Card>
      <div className="divide-y divide-ink-100">
        {items.map((e: any) => (
          <div key={e.id} className="px-4 py-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge tone="danger">{e.source}</Badge>
              <span className="text-ink-400">{formatDate(e.created_at)}</span>
              {e.user_email && <span className="text-ink-500">{e.user_email}</span>}
            </div>
            <div className="mt-1 break-words text-sm text-ink-800">{e.message}</div>
            {e.details && Object.keys(e.details).length > 0 && <div className="mt-1 font-mono text-[11px] text-ink-400">{JSON.stringify(e.details)}</div>}
          </div>
        ))}
      </div>
    </Card>
  );
}

function AdminApiUsage() {
  const [status, setStatus] = useState("");
  const usageQ = useQuery({ queryKey: ["admin", "usage", status], queryFn: () => api.adminApiUsage(), enabled: true });
  // Fetch errors view separately via adminErrors is different; use api-usage with status filter through direct query not exposed in client. Keep simple: show overview usage.
  const items = (usageQ.data?.items || []).filter((r: any) => !status || (status === "error" ? r.status_code >= 400 : r.status_code < 400));
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <select className="input w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All requests</option>
          <option value="success">Successful</option>
          <option value="error">Errors (4xx/5xx)</option>
        </select>
        <button className="btn-secondary" onClick={() => usageQ.refetch()}><RefreshCw className={`h-4 w-4 ${usageQ.isFetching ? "animate-spin" : ""}`} /> Refresh</button>
      </div>
      <Card>
        {usageQ.isLoading ? <PageLoader /> : usageQ.isError ? <div className="p-4"><ErrorBox message={(usageQ.error as Error).message} /></div> : (
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Action</th>
                  <th>Path</th>
                  <th>User</th>
                  <th className="text-right">Status</th>
                  <th className="text-right">Duration</th>
                  <th>IP</th>
                </tr>
              </thead>
              <tbody>
                {items.slice(0, 100).map((r: any) => (
                  <tr key={r.id}>
                    <td className="whitespace-nowrap text-xs text-ink-500">{formatDate(r.created_at)}</td>
                    <td className="font-mono text-xs">{r.action}</td>
                    <td className="max-w-[240px] truncate font-mono text-[11px] text-ink-500">{r.path}</td>
                    <td className="text-xs">{r.user_email || "anonymous"}</td>
                    <td className="text-right"><Badge tone={r.status_code >= 400 ? "danger" : "success"}>{r.status_code}</Badge></td>
                    <td className="text-right text-xs tabular-nums">{r.duration_ms} ms</td>
                    <td className="font-mono text-[11px] text-ink-400">{r.ip_address}</td>
                  </tr>
                ))}
                {items.length === 0 && <tr><td colSpan={7} className="py-8 text-center text-sm text-ink-400">No API requests recorded yet.</td></tr>}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

function AdminConfig() {
  const cfgQ = useQuery({ queryKey: ["admin", "config"], queryFn: () => api.adminConfig() });
  if (cfgQ.isLoading) return <PageLoader />;
  if (cfgQ.isError) return <ErrorBox message={(cfgQ.error as Error).message} onRetry={() => cfgQ.refetch()} />;
  const cfg = cfgQ.data || {};
  return (
    <Card className="p-4">
      <h2 className="section-title mb-3">Non-secret platform configuration</h2>
      <dl className="grid gap-x-8 gap-y-2 text-sm sm:grid-cols-2">
        {Object.entries(cfg).map(([k, v]) => (
          <div key={k} className="flex items-start justify-between gap-3 border-b border-ink-100 py-1.5">
            <dt className="text-ink-400">{k}</dt>
            <dd className="text-right font-medium text-ink-800">
              {Array.isArray(v) ? v.join(", ") : typeof v === "boolean" ? (v ? "Yes" : "No") : String(v ?? "—")}
            </dd>
          </div>
        ))}
      </dl>
      {cfg.secret_key_is_default && (
        <div className="mt-4 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" /> SECRET_KEY is still the development default. Set a long random SECRET_KEY before production use.
        </div>
      )}
    </Card>
  );
}

export default function Admin() {
  const [tab, setTab] = useState("overview");
  const overviewQ = useQuery({ queryKey: ["admin", "overview"], queryFn: () => api.adminOverview(), refetchInterval: 15000 });
  const data: AdminOverview | undefined = overviewQ.data as any;

  return (
    <div>
      <PageHeader
        title="Admin Panel"
        description="Platform monitoring, user management, API usage and error logs. Private dataset contents are not accessible here."
        actions={
          <button className="btn-secondary" onClick={() => overviewQ.refetch()}>
            <RefreshCw className={`h-4 w-4 ${overviewQ.isFetching ? "animate-spin" : ""}`} /> Refresh
          </button>
        }
      />

      {overviewQ.isLoading ? (
        <PageLoader />
      ) : overviewQ.isError ? (
        <ErrorBox message={(overviewQ.error as Error).message} onRetry={() => overviewQ.refetch()} />
      ) : data ? (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Users" value={formatNumber(data.users.total)} sub={`${data.users.active} active · ${data.users.admins} admin`} icon={<Users className="h-4 w-4" />} />
            <Stat label="Datasets" value={formatNumber(data.datasets.total)} sub={`${data.datasets.ready} ready · ${data.datasets.failed} failed`} icon={<Database className="h-4 w-4" />} />
            <Stat label="Rows processed" value={formatNumber(data.datasets.rows_processed)} sub={`${formatNumber(data.jobs.rows_loaded)} rows loaded by jobs`} icon={<Activity className="h-4 w-4" />} />
            <Stat label="ETL jobs" value={formatNumber(data.jobs.total)} sub={`${data.system.active_workers} active worker(s) · avg ${formatDuration(data.jobs.avg_duration_ms)}`} icon={<Server className="h-4 w-4" />} />
            <Stat label="Storage" value={formatBytes(data.storage.object_storage_bytes)} sub={`${data.storage.backend} backend · disk free ${formatBytes(data.storage.disk.free_bytes)}`} icon={<HardDrive className="h-4 w-4" />} />
            <Stat label="API requests (24h)" value={formatNumber(data.api.requests_last_24h)} sub={`${data.api.errors_last_24h} errors · avg ${data.api.avg_duration_ms_last_24h ?? "—"} ms`} icon={<Activity className="h-4 w-4" />} />
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="p-4">
              <h3 className="section-title mb-3">System health</h3>
              <dl className="space-y-1.5 text-sm">
                <div className="flex justify-between"><dt className="text-ink-400">Status</dt><dd><Badge tone={data.system.status === "ok" ? "success" : "danger"}>{data.system.status}</Badge></dd></div>
                <div className="flex justify-between"><dt className="text-ink-400">Database</dt><dd className="font-medium">{data.system.database}</dd></div>
                <div className="flex justify-between"><dt className="text-ink-400">Uptime</dt><dd className="font-medium">{formatDuration(data.system.uptime_seconds * 1000)}</dd></div>
                <div className="flex justify-between"><dt className="text-ink-400">Environment</dt><dd className="font-medium">{data.system.environment}</dd></div>
                <div className="flex justify-between"><dt className="text-ink-400">Workers</dt><dd className="font-medium">{data.system.active_workers} active / {data.system.worker_threads} threads</dd></div>
                <div className="flex justify-between"><dt className="text-ink-400">Python</dt><dd className="font-medium">{data.system.python_version}</dd></div>
              </dl>
            </Card>
            <Card className="p-4">
              <h3 className="section-title mb-3">Jobs by status</h3>
              <div className="space-y-2">
                {Object.entries(data.jobs.by_status).map(([k, v]) => (
                  <div key={k} className="flex items-center justify-between text-sm">
                    <StatusBadge status={k} />
                    <span className="font-semibold tabular-nums">{formatNumber(v)}</span>
                  </div>
                ))}
                {Object.keys(data.jobs.by_status).length === 0 && <div className="text-sm text-ink-400">No jobs yet.</div>}
              </div>
              <div className="mt-4 border-t border-ink-100 pt-3 text-xs text-ink-500">Failed in last 24h: <strong>{data.jobs.failed_last_24h}</strong> · Error log entries: <strong>{data.errors.total}</strong> ({data.errors.last_24h} in 24h)</div>
            </Card>
            <Card className="p-4">
              <h3 className="section-title mb-3">Storage</h3>
              <div className="space-y-1.5 text-sm">
                <div className="flex justify-between"><dt className="text-ink-400">Dataset files</dt><dd className="font-medium">{formatBytes(data.storage.dataset_bytes)}</dd></div>
                <div className="flex justify-between"><dt className="text-ink-400">Reports</dt><dd className="font-medium">{formatBytes(data.storage.report_bytes)}</dd></div>
                <div className="flex justify-between"><dt className="text-ink-400">Disk used</dt><dd className="font-medium">{formatBytes(data.storage.disk.used_bytes)}</dd></div>
                <div className="flex justify-between"><dt className="text-ink-400">Disk total</dt><dd className="font-medium">{formatBytes(data.storage.disk.total_bytes)}</dd></div>
              </div>
              {data.storage.disk.total_bytes ? (
                <div className="mt-3">
                  <ProgressBar value={((data.storage.disk.used_bytes || 0) / data.storage.disk.total_bytes) * 100} tone={((data.storage.disk.used_bytes || 0) / data.storage.disk.total_bytes) > 0.9 ? "danger" : "brand"} />
                  <div className="mt-1 text-[11px] text-ink-400">{(((data.storage.disk.used_bytes || 0) / data.storage.disk.total_bytes) * 100).toFixed(1)}% of server disk used</div>
                </div>
              ) : null}
              <div className="mt-3 text-xs text-ink-500">AI provider: <strong>{data.config.ai_configured ? data.config.openai_model : "not configured"}</strong></div>
            </Card>
          </div>

          <div>
            <Tabs
              tabs={[
                { key: "overview", label: "Users", icon: <Users className="h-3.5 w-3.5" /> },
                { key: "jobs", label: "All jobs", icon: <Activity className="h-3.5 w-3.5" /> },
                { key: "usage", label: "API usage", icon: <RefreshCw className="h-3.5 w-3.5" /> },
                { key: "errors", label: "Errors", icon: <AlertTriangle className="h-3.5 w-3.5" /> },
                { key: "config", label: "Config", icon: <Settings2 className="h-3.5 w-3.5" /> },
              ]}
              active={tab}
              onChange={setTab}
            />
            <div className="pt-4">
              {tab === "overview" && <AdminUsers />}
              {tab === "jobs" && <AdminJobs />}
              {tab === "usage" && <AdminApiUsage />}
              {tab === "errors" && <AdminErrors />}
              {tab === "config" && <AdminConfig />}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
