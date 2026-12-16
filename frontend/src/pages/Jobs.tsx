import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, RotateCcw, XCircle, RefreshCw, ChevronDown, ChevronUp } from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import type { ETLJob } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { Card, EmptyState, ErrorBox, PageLoader, ProgressBar, StatusBadge } from "../components/ui";
import { formatDuration, formatNumber, formatDate, titleCase } from "../lib/utils";

export default function Jobs() {
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["jobs", "list", { page, status }],
    queryFn: () => api.listJobs({ page, page_size: 15, status }),
    refetchInterval: (q) => {
      const items = (q.state.data as any)?.items || [];
      return items.some((j: ETLJob) => j.status === "running" || j.status === "queued") ? 2000 : false;
    },
  });

  const act = async (job: ETLJob, action: "cancel" | "retry") => {
    setBusyId(job.id);
    try {
      if (action === "cancel") {
        const res = await api.cancelJob(job.id);
        toast.success(res.message || "Cancellation requested.");
      } else {
        await api.retryJob(job.id);
        toast.success("Job queued again.");
      }
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["datasets"] });
    } catch (err: any) {
      toast.error(err.message || "Action failed.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div>
      <PageHeader
        title="ETL Processing"
        description="Track extraction, transformation, loading and profiling jobs. Active jobs update automatically."
        actions={
          <>
            <select
              className="input w-auto"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All jobs</option>
              <option value="queued">Queued</option>
              <option value="running">Running</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
              <option value="cancelled">Cancelled</option>
            </select>
            <button className="btn-secondary" onClick={() => query.refetch()}>
              <RefreshCw className={`h-4 w-4 ${query.isFetching ? "animate-spin" : ""}`} /> Refresh
            </button>
          </>
        }
      />

      <Card>
        {query.isLoading ? (
          <PageLoader />
        ) : query.isError ? (
          <div className="p-4">
            <ErrorBox message={(query.error as Error).message} onRetry={() => query.refetch()} />
          </div>
        ) : !query.data?.items.length ? (
          <EmptyState icon={<Activity className="h-5 w-5" />} title="No ETL jobs" description="Jobs appear here when you upload a file or reprocess a dataset." />
        ) : (
          <>
            <div className="divide-y divide-ink-100">
              {query.data.items.map((j) => {
                const open = expanded === j.id;
                const active = j.status === "running" || j.status === "queued";
                return (
                  <div key={j.id} className="px-4 py-3.5">
                    <div className="flex flex-wrap items-center gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <Link to={`/app/datasets/${j.dataset_id}`} className="truncate text-sm font-semibold text-ink-900 hover:text-brand-700">
                            {j.dataset_name || "Dataset"}
                          </Link>
                          <StatusBadge status={j.status} />
                        </div>
                        <div className="mt-0.5 text-xs text-ink-400">
                          {titleCase(j.stage)} · started {formatDate(j.created_at)} {j.duration_ms !== null ? `· ${formatDuration(j.duration_ms)}` : ""}
                        </div>
                      </div>
                      <div className="flex items-center gap-4 text-xs text-ink-500">
                        <div className="hidden text-right sm:block">
                          <div className="font-semibold text-ink-800 tabular-nums">{formatNumber(j.rows_loaded)}</div>
                          <div>rows loaded</div>
                        </div>
                        <div className="hidden text-right md:block">
                          <div className="font-semibold text-ink-800 tabular-nums">{formatNumber(j.duplicate_records)}</div>
                          <div>duplicates</div>
                        </div>
                        <div className="hidden text-right md:block">
                          <div className="font-semibold text-ink-800 tabular-nums">{formatNumber(j.invalid_records)}</div>
                          <div>invalid</div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {active && (
                            <button className="btn-secondary px-2 py-1.5 text-xs" onClick={() => act(j, "cancel")} disabled={busyId === j.id}>
                              <XCircle className="h-3.5 w-3.5" /> Cancel
                            </button>
                          )}
                          {(j.status === "failed" || j.status === "cancelled") && (
                            <button className="btn-secondary px-2 py-1.5 text-xs" onClick={() => act(j, "retry")} disabled={busyId === j.id}>
                              <RotateCcw className="h-3.5 w-3.5" /> Retry
                            </button>
                          )}
                          <button className="btn-ghost px-2 py-1.5 text-xs" onClick={() => setExpanded(open ? null : j.id)}>
                            {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />} Details
                          </button>
                        </div>
                      </div>
                    </div>
                    {(active || j.stage === "cancelling") && (
                      <div className="mt-2.5">
                        <div className="mb-1 flex justify-between text-[11px] text-ink-500">
                          <span>{titleCase(j.stage)}</span>
                          <span>{j.progress}%</span>
                        </div>
                        <ProgressBar value={j.progress} />
                      </div>
                    )}
                    {j.error && <div className="mt-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{j.error}</div>}
                    {open && (
                      <div className="mt-3 rounded-xl bg-ink-50 p-3">
                        <div className="mb-2 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                          <div><span className="text-ink-400">Rows extracted:</span> <span className="font-medium">{formatNumber(j.rows_extracted)}</span></div>
                          <div><span className="text-ink-400">Rows loaded:</span> <span className="font-medium">{formatNumber(j.rows_loaded)}</span></div>
                          <div><span className="text-ink-400">Duplicates:</span> <span className="font-medium">{formatNumber(j.duplicate_records)}</span></div>
                          <div><span className="text-ink-400">Invalid:</span> <span className="font-medium">{formatNumber(j.invalid_records)}</span></div>
                        </div>
                        <div className="max-h-56 space-y-1 overflow-auto rounded-lg border border-ink-200 bg-white p-2 font-mono text-[11px] text-ink-600">
                          {(j.logs || []).length === 0 ? (
                            <div className="text-ink-400">No log entries yet.</div>
                          ) : (
                            j.logs.map((l, i) => (
                              <div key={i} className={l.level === "error" ? "text-red-600" : ""}>
                                {l.at ? `[${formatDate(l.at)}] ` : ""}
                                {l.step ? `${l.step}: ` : ""}
                                {l.message || JSON.stringify(l)}
                              </div>
                            ))
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
            <div className="flex items-center justify-between border-t border-ink-100 px-4 py-3 text-xs text-ink-500">
              <span>
                {query.data.total} job(s) · page {query.data.page} of {query.data.pages}
              </span>
              <div className="flex gap-2">
                <button className="btn-secondary px-2.5 py-1.5 text-xs" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                  Previous
                </button>
                <button className="btn-secondary px-2.5 py-1.5 text-xs" disabled={page >= query.data.pages} onClick={() => setPage((p) => p + 1)}>
                  Next
                </button>
              </div>
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
