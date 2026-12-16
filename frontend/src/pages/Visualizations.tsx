import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { BarChart3, RefreshCw, Download } from "lucide-react";
import { api } from "../lib/api";
import { PageHeader } from "../components/Layout";
import { DatasetSelect, NoDatasetHint, useDatasetParam } from "../components/DatasetSelect";
import { ChartCard, KpiGrid } from "../components/ChartCard";
import { EmptyState, ErrorBox, PageLoader } from "../components/ui";

export default function Visualizations() {
  const [selected, setSelected] = useDatasetParam();
  const navigate = useNavigate();
  const readyQ = useQuery({ queryKey: ["datasets", "ready"], queryFn: () => api.listDatasets({ status: "ready", page_size: 100 }) });

  // Auto-select the most recently updated ready dataset if none is chosen.
  const effective = selected || readyQ.data?.items?.[0]?.id || null;

  const q = useQuery({
    queryKey: ["visualizations", effective],
    queryFn: () => api.visualizations(effective!),
    enabled: !!effective,
  });

  return (
    <div>
      <PageHeader
        title="Visualizations"
        description="KPI cards and charts are selected automatically from the structure of the dataset. Financial charts appear only when reliable revenue and cost columns exist."
        actions={
          <>
            <DatasetSelect value={effective} onChange={setSelected} />
            {effective && (
              <button className="btn-secondary" onClick={() => q.refetch()}>
                <RefreshCw className={`h-4 w-4 ${q.isFetching ? "animate-spin" : ""}`} /> Refresh
              </button>
            )}
          </>
        }
      />

      {!effective && !readyQ.isLoading ? (
        <NoDatasetHint>
          No ready datasets yet. Upload a file on the <button className="font-semibold text-brand-600 underline" onClick={() => navigate("/app/upload")}>Upload & ETL</button> page first.
        </NoDatasetHint>
      ) : q.isLoading || readyQ.isLoading ? (
        <PageLoader label="Building your dashboard…" />
      ) : q.isError ? (
        <ErrorBox message={(q.error as Error).message} onRetry={() => q.refetch()} />
      ) : q.data ? (
        <div className="space-y-5">
          {q.data.meta?.sampled && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
              The dataset has {q.data.meta.row_count?.toLocaleString()} rows. The analysis used the first {q.data.meta.rows_analysed?.toLocaleString()} rows (MAX_ANALYSIS_ROWS), so wide-dataset totals may be approximate.
            </div>
          )}
          <KpiGrid kpis={q.data.kpis} />
          {q.data.charts.length === 0 ? (
            <EmptyState icon={<BarChart3 className="h-5 w-5" />} title="No charts could be generated for this dataset" description="The dataset may not have numeric measures, dates or categorical columns that support a chart." />
          ) : (
            <div className="grid gap-4 xl:grid-cols-2">
              {q.data.charts.map((chart) => (
                <div key={chart.id} className={chart.type === "heatmap" || chart.type === "pivot" || chart.type === "table" ? "xl:col-span-2" : ""}>
                  <ChartCard spec={chart} />
                </div>
              ))}
            </div>
          )}
          {(q.data.analysis?.business?.notes || []).length > 0 && (
            <div className="card p-4">
              <h3 className="section-title mb-2">Notes and limitations</h3>
              <ul className="list-disc space-y-1 pl-5 text-xs text-ink-500">
                {q.data.analysis.business.notes.map((n, i) => <li key={i}>{n}</li>)}
              </ul>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
