import { useQuery } from "@tanstack/react-query";
import { LineChart, RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import { PageHeader } from "../components/Layout";
import { DatasetSelect, NoDatasetHint, useDatasetParam } from "../components/DatasetSelect";
import { KpiGrid } from "../components/ChartCard";
import { Card, EmptyState, ErrorBox, PageLoader } from "../components/ui";
import { formatNumber, formatValue, titleCase } from "../lib/utils";

function StatTable({ rows, kind }: { rows: any[]; kind: "numeric" | "categorical" }) {
  if (!rows.length) return <div className="px-4 py-8 text-center text-sm text-ink-400">No {kind} columns found.</div>;
  return (
    <div className="overflow-x-auto">
      <table className="table-base">
        <thead>
          <tr>
            <th>Column</th>
            <th>Meaning</th>
            {kind === "numeric" ? (
              <>
                <th className="text-right">Count</th>
                <th className="text-right">Missing</th>
                <th className="text-right">Sum</th>
                <th className="text-right">Mean</th>
                <th className="text-right">Median</th>
                <th className="text-right">Min</th>
                <th className="text-right">Max</th>
                <th className="text-right">Std dev</th>
                <th className="text-right">P95</th>
              </>
            ) : (
              <>
                <th className="text-right">Count</th>
                <th className="text-right">Missing</th>
                <th className="text-right">Unique</th>
                <th>Most common</th>
                <th>Top values</th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.column}>
              <td className="font-mono text-xs font-semibold text-ink-800">{r.column}</td>
              <td className="text-xs">{r.label}</td>
              {kind === "numeric" ? (
                <>
                  <td className="text-right tabular-nums">{formatNumber(r.count)}</td>
                  <td className="text-right tabular-nums">{r.missing_pct !== undefined ? `${Number(r.missing_pct).toFixed(1)}%` : "—"}</td>
                  <td className="text-right tabular-nums">{formatValue(r.sum, r.semantic === "percent" ? "percent" : r.currency ? "currency" : "number", r.currency)}</td>
                  <td className="text-right tabular-nums">{formatNumber(r.mean, 2)}</td>
                  <td className="text-right tabular-nums">{formatNumber(r.median, 2)}</td>
                  <td className="text-right tabular-nums">{formatNumber(r.min, 2)}</td>
                  <td className="text-right tabular-nums">{formatNumber(r.max, 2)}</td>
                  <td className="text-right tabular-nums">{formatNumber(r.std_dev, 2)}</td>
                  <td className="text-right tabular-nums">{formatNumber(r.p95, 2)}</td>
                </>
              ) : (
                <>
                  <td className="text-right tabular-nums">{formatNumber(r.count)}</td>
                  <td className="text-right tabular-nums">{r.missing_pct !== undefined ? `${Number(r.missing_pct).toFixed(1)}%` : "—"}</td>
                  <td className="text-right tabular-nums">{formatNumber(r.unique)}</td>
                  <td className="max-w-[160px] truncate text-xs">{r.mode !== undefined && r.mode !== null ? String(r.mode) : "—"}</td>
                  <td className="max-w-[320px]">
                    <div className="flex flex-wrap gap-1">
                      {(r.top_values || []).slice(0, 5).map((t: any, i: number) => (
                        <span key={i} className="rounded bg-ink-100 px-1.5 py-0.5 text-[10px] text-ink-600">
                          {String(t.value ?? t[0] ?? t)} {t.count !== undefined ? `(${t.count})` : ""}
                        </span>
                      ))}
                    </div>
                  </td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Analytics() {
  const [selected, setSelected] = useDatasetParam();
  const readyQ = useQuery({ queryKey: ["datasets", "ready"], queryFn: () => api.listDatasets({ status: "ready", page_size: 100 }) });
  const effective = selected || readyQ.data?.items?.[0]?.id || null;
  const q = useQuery({ queryKey: ["analytics", effective], queryFn: () => api.analytics(effective!), enabled: !!effective });

  return (
    <div>
      <PageHeader
        title="Automated Analytics"
        description="Descriptive statistics, business metrics, outliers and correlations, computed directly from the cleaned dataset."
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
        <NoDatasetHint />
      ) : q.isLoading || readyQ.isLoading ? (
        <PageLoader label="Running analysis…" />
      ) : q.isError ? (
        <ErrorBox message={(q.error as Error).message} onRetry={() => q.refetch()} />
      ) : q.data ? (
        <div className="space-y-5">
          {q.data.meta?.sampled && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
              Analysis used the first {q.data.meta.rows_analysed?.toLocaleString()} of {q.data.meta.row_count?.toLocaleString()} rows; totals may be approximate.
            </div>
          )}

          <Card className="p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="section-title">Key business metrics</h2>
              <div className="flex flex-wrap gap-1">
                {(q.data.business.available_metrics || []).map((m) => (
                  <span key={m} className="rounded-full bg-brand-50 px-2 py-0.5 text-[10px] font-medium text-brand-700">{titleCase(m)}</span>
                ))}
              </div>
            </div>
            {q.data.business.kpis.length ? <KpiGrid kpis={q.data.business.kpis} /> : <div className="text-sm text-ink-400">No business metrics are available for this dataset.</div>}
            {(q.data.business.notes || []).length > 0 && (
              <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-ink-500">
                {q.data.business.notes.map((n, i) => <li key={i}>{n}</li>)}
              </ul>
            )}
            {q.data.business.date_range && (
              <p className="mt-2 text-xs text-ink-500">
                Date range ({q.data.business.date_column}): <strong>{q.data.business.date_range.start?.slice(0, 10)}</strong> to <strong>{q.data.business.date_range.end?.slice(0, 10)}</strong>
              </p>
            )}
            {q.data.business.growth && (
              <div className="mt-4 grid gap-3 sm:grid-cols-3">
                <div className="rounded-lg bg-ink-50 p-3 text-sm">
                  <div className="text-xs text-ink-400">Latest month change</div>
                  <div className="mt-0.5 font-bold text-ink-900">{q.data.business.growth.latest_growth_pct !== null && q.data.business.growth.latest_growth_pct !== undefined ? `${q.data.business.growth.latest_growth_pct}%` : "—"}</div>
                </div>
                <div className="rounded-lg bg-ink-50 p-3 text-sm">
                  <div className="text-xs text-ink-400">Overall growth ({q.data.business.growth.first_period} → {q.data.business.growth.last_period})</div>
                  <div className="mt-0.5 font-bold text-ink-900">{q.data.business.growth.overall_growth_pct !== null && q.data.business.growth.overall_growth_pct !== undefined ? `${q.data.business.growth.overall_growth_pct}%` : "—"}</div>
                </div>
                <div className="rounded-lg bg-ink-50 p-3 text-sm">
                  <div className="text-xs text-ink-400">Peak month</div>
                  <div className="mt-0.5 font-bold text-ink-900">{q.data.business.growth.peak?.period} · {formatNumber(q.data.business.growth.peak?.value, 2)}</div>
                </div>
              </div>
            )}
          </Card>

          <Card>
            <div className="border-b border-ink-100 px-4 py-3">
              <h2 className="section-title">Numeric statistics</h2>
              <p className="text-xs text-ink-500">Computed from the stored column profiles.</p>
            </div>
            <StatTable rows={q.data.descriptive.numeric} kind="numeric" />
          </Card>

          <Card>
            <div className="border-b border-ink-100 px-4 py-3">
              <h2 className="section-title">Categorical summary</h2>
              <p className="text-xs text-ink-500">Distinct counts and most common values per text column.</p>
            </div>
            <StatTable rows={q.data.descriptive.categorical} kind="categorical" />
          </Card>

          {q.data.business.anomalies?.length > 0 && (
            <Card className="p-4">
              <h2 className="section-title mb-3">Time-series anomalies</h2>
              <div className="space-y-2">
                {q.data.business.anomalies.map((a: any, i: number) => (
                  <div key={i} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                    <span className="font-semibold">{a.period}</span>
                    <span>{a.message || `${a.direction || "Unusual"} value: ${formatNumber(a.value, 2)}`}</span>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {q.data.correlations?.columns?.length > 0 && (
            <Card className="p-4">
              <h2 className="section-title mb-1">Strong correlations</h2>
              <p className="mb-3 text-xs text-ink-500">Pearson correlation between numeric measures. Correlation does not prove causation.</p>
              <div className="flex flex-wrap gap-2">
                {(q.data.correlations.pairs || q.data.correlations.strong_pairs || [])
                  .slice(0, 12)
                  .map((p: any, i: number) => (
                    <span key={i} className="rounded-lg bg-ink-50 px-2.5 py-1.5 text-xs text-ink-700">
                      {p.a || p.column_a || p.x} ↔ {p.b || p.column_b || p.y}: <strong>{Number(p.r ?? p.value ?? p.correlation ?? 0).toFixed(2)}</strong>
                    </span>
                  ))}
                {!(q.data.correlations.pairs || q.data.correlations.strong_pairs || []).length && (
                  <span className="text-xs text-ink-400">See the correlation heatmap on the Visualizations page.</span>
                )}
              </div>
            </Card>
          )}

          {q.data.descriptive.numeric.length === 0 && q.data.descriptive.categorical.length === 0 && (
            <EmptyState icon={<LineChart className="h-5 w-5" />} title="No analysable columns" />
          )}
        </div>
      ) : null}
    </div>
  );
}
