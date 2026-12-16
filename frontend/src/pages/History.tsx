import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { History as HistoryIcon, Trash2, Eye, BarChart3, Lightbulb, TrendingUp, LineChart } from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import type { AnalysisSummary } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { ChartCard, KpiGrid } from "../components/ChartCard";
import { Card, ConfirmDialog, EmptyState, ErrorBox, Modal, PageLoader } from "../components/ui";
import { formatDate, formatNumber, titleCase } from "../lib/utils";

const KIND_ICON: Record<string, any> = { analytics: LineChart, visualizations: BarChart3, insights: Lightbulb, forecast: TrendingUp };
const KIND_LABEL: Record<string, string> = { analytics: "Analytics", visualizations: "Visualizations", insights: "Insights", forecast: "Forecast" };

function ResultViewer({ item }: { item: AnalysisSummary }) {
  const r = item.result || {};
  if (item.kind === "visualizations") {
    return (
      <div className="space-y-4">
        <KpiGrid kpis={r.kpis || []} />
        <div className="grid gap-4 xl:grid-cols-2">
          {(r.charts || []).map((c: any) => (
            <div key={c.id} className={c.type === "heatmap" || c.type === "pivot" || c.type === "table" ? "xl:col-span-2" : ""}>
              <ChartCard spec={c} />
            </div>
          ))}
        </div>
      </div>
    );
  }
  if (item.kind === "insights") {
    return (
      <div className="space-y-3">
        {(r.insights || []).map((ins: any) => (
          <div key={ins.id} className="rounded-xl border border-ink-200 p-3">
            <div className="text-[10px] font-semibold uppercase tracking-wide text-brand-600">{ins.category}</div>
            <div className="mt-0.5 text-sm font-semibold text-ink-900">{ins.title}</div>
            <p className="mt-1 text-sm text-ink-600">{ins.body}</p>
          </div>
        ))}
        {!(r.insights || []).length && <p className="text-sm text-ink-400">No insights in this saved result.</p>}
      </div>
    );
  }
  if (item.kind === "forecast") {
    return (
      <div className="space-y-3">
        {r.available ? (
          <>
            <div className="grid gap-2 sm:grid-cols-3 text-sm">
              <div className="rounded-lg bg-ink-50 p-3"><div className="text-xs text-ink-400">Measure</div><div className="font-semibold">{r.measure?.label}</div></div>
              <div className="rounded-lg bg-ink-50 p-3"><div className="text-xs text-ink-400">Model</div><div className="font-semibold">{r.selected_model?.label}</div></div>
              <div className="rounded-lg bg-ink-50 p-3"><div className="text-xs text-ink-400">Horizon</div><div className="font-semibold">{r.forecast?.length} months</div></div>
            </div>
            <table className="table-base">
              <thead><tr><th>Month</th><th className="text-right">Forecast</th><th className="text-right">Lower</th><th className="text-right">Upper</th></tr></thead>
              <tbody>
                {(r.forecast || []).map((p: any) => (
                  <tr key={p.period}>
                    <td>{p.period}</td>
                    <td className="text-right tabular-nums">{formatNumber(p.value, 2)}</td>
                    <td className="text-right tabular-nums">{formatNumber(p.lower, 2)}</td>
                    <td className="text-right tabular-nums">{formatNumber(p.upper, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        ) : (
          <p className="text-sm text-ink-500">{r.reason || "Forecast was not available."}</p>
        )}
      </div>
    );
  }
  // analytics
  const b = r.business || {};
  const d = r.descriptive || {};
  return (
    <div className="space-y-4">
      <KpiGrid kpis={b.kpis || []} />
      {b.notes?.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-xs text-ink-500">
          {b.notes.map((n: string, i: number) => <li key={i}>{n}</li>)}
        </ul>
      )}
      {(d.numeric || []).length > 0 && (
        <div className="overflow-auto rounded-lg border border-ink-200">
          <table className="table-base">
            <thead><tr><th>Numeric column</th><th className="text-right">Count</th><th className="text-right">Mean</th><th className="text-right">Median</th><th className="text-right">Min</th><th className="text-right">Max</th></tr></thead>
            <tbody>
              {d.numeric.map((c: any) => (
                <tr key={c.column}>
                  <td className="font-mono text-xs">{c.column}</td>
                  <td className="text-right tabular-nums">{formatNumber(c.count)}</td>
                  <td className="text-right tabular-nums">{formatNumber(c.mean, 2)}</td>
                  <td className="text-right tabular-nums">{formatNumber(c.median, 2)}</td>
                  <td className="text-right tabular-nums">{formatNumber(c.min, 2)}</td>
                  <td className="text-right tabular-nums">{formatNumber(c.max, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function History() {
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const openId = params.get("id");
  const [kind, setKind] = useState("");
  const [toDelete, setToDelete] = useState<AnalysisSummary | null>(null);
  const [deleting, setDeleting] = useState(false);

  const listQ = useQuery({ queryKey: ["history", "list", { kind }], queryFn: () => api.history({ page_size: 50, kind: kind || undefined }) });
  const detailQ = useQuery({ queryKey: ["history", "item", openId], queryFn: () => api.historyItem(openId!), enabled: !!openId });

  const open = (id: string) => {
    const next = new URLSearchParams(params);
    next.set("id", id);
    setParams(next, { replace: true });
  };
  const close = () => {
    const next = new URLSearchParams(params);
    next.delete("id");
    setParams(next, { replace: true });
  };

  const doDelete = async () => {
    if (!toDelete) return;
    setDeleting(true);
    try {
      await api.deleteHistory(toDelete.id);
      toast.success("Saved analysis deleted.");
      if (openId === toDelete.id) close();
      setToDelete(null);
      queryClient.invalidateQueries({ queryKey: ["history"] });
    } catch (err: any) {
      toast.error(err.message || "Delete failed.");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div>
      <PageHeader
        title="Analysis History"
        description="Each dataset keeps its latest saved analytics, visual dashboard, insights and forecast. Open one to review the stored results."
        actions={
          <select className="input w-auto" value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">All kinds</option>
            {Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        }
      />

      <Card>
        {listQ.isLoading ? (
          <PageLoader />
        ) : listQ.isError ? (
          <div className="p-4"><ErrorBox message={(listQ.error as Error).message} onRetry={() => listQ.refetch()} /></div>
        ) : !listQ.data?.items.length ? (
          <EmptyState icon={<HistoryIcon className="h-5 w-5" />} title="No saved analyses" description="Run analytics, open visualizations, generate insights or a forecast. Results are saved here automatically." />
        ) : (
          <div className="divide-y divide-ink-100">
            {listQ.data.items.map((item) => {
              const Icon = KIND_ICON[item.kind] || HistoryIcon;
              return (
                <div key={item.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
                    <Icon className="h-4 w-4" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-semibold text-ink-900">{item.title}</div>
                    <div className="text-xs text-ink-400">
                      {titleCase(item.kind)} · <Link to={`/app/datasets/${item.dataset_id}`} className="hover:text-brand-600 hover:underline">{item.dataset_name}</Link> · {formatDate(item.created_at)}
                    </div>
                  </div>
                  <button className="btn-secondary px-2.5 py-1.5 text-xs" onClick={() => open(item.id)}>
                    <Eye className="h-3.5 w-3.5" /> View
                  </button>
                  <button className="rounded-lg p-1.5 text-ink-400 hover:bg-red-50 hover:text-red-600" onClick={() => setToDelete(item)} aria-label="Delete saved analysis">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Modal open={!!openId} onClose={close} title={detailQ.data?.title || "Saved analysis"} wide>
        {detailQ.isLoading ? (
          <PageLoader />
        ) : detailQ.isError ? (
          <ErrorBox message={(detailQ.error as Error).message} onRetry={() => detailQ.refetch()} />
        ) : detailQ.data ? (
          <div>
            <div className="mb-4 text-xs text-ink-500">
              {titleCase(detailQ.data.kind)} · {detailQ.data.dataset_name}
              {detailQ.data.dataset_name && (
                <Link to={`/app/datasets/${detailQ.data.dataset_id}`} className="ml-2 font-semibold text-brand-600 hover:underline">Open dataset</Link>
              )}
            </div>
            <ResultViewer item={detailQ.data} />
          </div>
        ) : null}
      </Modal>

      <ConfirmDialog open={!!toDelete} title="Delete saved analysis?" message={`“${toDelete?.title || ""}” will be removed from your history.`} onCancel={() => setToDelete(null)} onConfirm={doDelete} busy={deleting} />
    </div>
  );
}
