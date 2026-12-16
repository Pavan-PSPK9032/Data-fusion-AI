import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Area, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis, CartesianGrid, Legend } from "recharts";
import { TrendingUp, Play, AlertTriangle } from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import type { ForecastResult } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { DatasetSelect, NoDatasetHint, useDatasetParam } from "../components/DatasetSelect";
import { Card, ErrorBox, PageLoader, Spinner } from "../components/ui";
import { formatCurrency, formatNumber } from "../lib/utils";

function ForecastChart({ result }: { result: ForecastResult }) {
  const series = result.series || [];
  const cur = result.measure?.currency;
  const isMoney = result.measure?.format === "currency";
  return (
    <div className="h-80 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={series} margin={{ top: 8, right: 16, left: 4, bottom: 8 }}>
          <defs>
            <linearGradient id="band" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#3b62f6" stopOpacity={0.18} />
              <stop offset="100%" stopColor="#3b62f6" stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e8ecf3" />
          <XAxis dataKey="period" tick={{ fontSize: 10, fill: "#64748b" }} />
          <YAxis tick={{ fontSize: 10, fill: "#64748b" }} tickFormatter={(v) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}K` : String(v))} width={54} />
          <Tooltip
            formatter={(value: any, name: any) => {
              if (value === null || value === undefined) return ["—", name];
              const v = Number(value);
              return [isMoney ? formatCurrency(v, cur) : formatNumber(v, 2), String(name)];
            }}
          />
          <Legend iconType="circle" wrapperStyle={{ fontSize: 11 }} />
          <Area type="monotone" dataKey="upper" name="Upper bound" stroke="none" fill="url(#band)" connectNulls={false} />
          <Area type="monotone" dataKey="lower" name="Lower bound" stroke="none" fill="#ffffff" fillOpacity={0} connectNulls={false} />
          <Line type="monotone" dataKey="actual" name="Actual" stroke="#3b62f6" strokeWidth={2.2} dot={{ r: 2 }} connectNulls={false} />
          <Line type="monotone" dataKey="forecast" name="Forecast" stroke="#f59e0b" strokeWidth={2.2} strokeDasharray="5 4" dot={{ r: 2.5 }} connectNulls={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function Forecast() {
  const [selected, setSelected] = useDatasetParam();
  const readyQ = useQuery({ queryKey: ["datasets", "ready"], queryFn: () => api.listDatasets({ status: "ready", page_size: 100 }) });
  const effective = selected || readyQ.data?.items?.[0]?.id || null;
  const [measure, setMeasure] = useState("");
  const [horizon, setHorizon] = useState(6);
  const [model, setModel] = useState("auto");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<ForecastResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setResult(null);
    setMeasure("");
    setError(null);
  }, [effective]);

  const run = async () => {
    if (!effective) return;
    setRunning(true);
    setError(null);
    try {
      const res = await api.forecast(effective, { measure: measure || null, horizon, model });
      setResult(res);
      if (!res.available) toast.info(res.reason || "Forecast is not available for this dataset.");
      else toast.success("Forecast generated.");
    } catch (err: any) {
      setError(err.message || "Forecast failed.");
    } finally {
      setRunning(false);
    }
  };

  const isMoney = result?.measure?.format === "currency";

  return (
    <div>
      <PageHeader
        title="Forecasting"
        description="Monthly forecast of a business measure, with holdout accuracy metrics and widening confidence bands. Models are chosen by measured holdout error."
        actions={<DatasetSelect value={effective} onChange={setSelected} />}
      />

      {!effective && !readyQ.isLoading ? (
        <NoDatasetHint>Forecasting needs a ready dataset with a date column and enough monthly history (at least 8 periods).</NoDatasetHint>
      ) : readyQ.isLoading ? (
        <PageLoader />
      ) : (
        <div className="space-y-5">
          <Card className="p-4">
            <div className="grid gap-3 sm:grid-cols-4">
              <label className="block">
                <span className="label">Measure</span>
                <select className="input" value={measure} onChange={(e) => setMeasure(e.target.value)}>
                  <option value="">Auto (primary measure)</option>
                  {(result?.measure_options || []).map((m) => (
                    <option key={m.column} value={m.column}>
                      {m.label} ({m.column})
                    </option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="label">Horizon (months)</span>
                <input className="input" type="number" min={1} max={24} value={horizon} onChange={(e) => setHorizon(Math.max(1, Math.min(24, Number(e.target.value) || 1)))} />
              </label>
              <label className="block">
                <span className="label">Model</span>
                <select className="input" value={model} onChange={(e) => setModel(e.target.value)}>
                  <option value="auto">Auto (choose by holdout error)</option>
                  <option value="linear">Linear trend + seasonality</option>
                  <option value="random_forest">Random Forest</option>
                </select>
              </label>
              <div className="flex items-end">
                <button className="btn-primary w-full py-2" onClick={run} disabled={running}>
                  {running ? <Spinner /> : <Play className="h-4 w-4" />} Run forecast
                </button>
              </div>
            </div>
            <p className="mt-3 text-xs text-ink-400">First run uses the primary confirmed measure. After that, the list shows all confirmed numeric measures. Forecasts assume past patterns continue.</p>
          </Card>

          {error && <ErrorBox message={error} onRetry={run} />}

          {result && !result.available && (
            <Card className="flex items-start gap-3 p-5">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-50 text-amber-600"><AlertTriangle className="h-4 w-4" /></div>
              <div>
                <h3 className="text-sm font-semibold text-ink-900">Forecast is not available</h3>
                <p className="mt-1 text-sm text-ink-600">{result.reason}</p>
              </div>
            </Card>
          )}

          {result?.available && (
            <>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <Card className="p-4">
                  <div className="text-xs text-ink-500">Measure</div>
                  <div className="mt-1 text-lg font-bold text-ink-900">{result.measure?.label}</div>
                  <div className="text-[11px] text-ink-400">{result.measure?.column}{result.measure?.currency ? ` · ${result.measure.currency}` : ""}</div>
                </Card>
                <Card className="p-4">
                  <div className="text-xs text-ink-500">Selected model</div>
                  <div className="mt-1 text-lg font-bold text-ink-900">{result.selected_model?.label}</div>
                  <div className="text-[11px] text-ink-400">{result.selected_model?.reason}</div>
                </Card>
                <Card className="p-4">
                  <div className="text-xs text-ink-500">Holdout error (RMSE)</div>
                  <div className="mt-1 text-lg font-bold text-ink-900">{isMoney ? formatCurrency(result.metrics?.rmse, result.measure?.currency) : formatNumber(result.metrics?.rmse, 2)}</div>
                  <div className="text-[11px] text-ink-400">MAE {formatNumber(result.metrics?.mae, 2)} · MAPE {result.metrics?.mape !== null && result.metrics?.mape !== undefined ? `${result.metrics.mape}%` : "—"} · R² {result.metrics?.r2 ?? "—"}</div>
                </Card>
                <Card className="p-4">
                  <div className="text-xs text-ink-500">History & horizon</div>
                  <div className="mt-1 text-lg font-bold text-ink-900">{result.forecast?.length} months ahead</div>
                  <div className="text-[11px] text-ink-400">{result.history?.length} months of history · {result.metrics?.holdout_points} holdout points</div>
                </Card>
              </div>

              <Card className="p-4">
                <h2 className="section-title">History and forecast</h2>
                <p className="mb-2 text-xs text-ink-500">Solid line: actual monthly totals. Dashed line: forecast. Shaded area: approximate 95% interval from holdout error.</p>
                <ForecastChart result={result} />
              </Card>

              <div className="grid gap-5 lg:grid-cols-2">
                <Card className="p-4">
                  <h2 className="section-title mb-3">Forecast values</h2>
                  <div className="overflow-auto rounded-lg border border-ink-200">
                    <table className="table-base">
                      <thead>
                        <tr>
                          <th>Month</th>
                          <th className="text-right">Forecast</th>
                          <th className="text-right">Lower bound</th>
                          <th className="text-right">Upper bound</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(result.forecast || []).map((p) => (
                          <tr key={p.period}>
                            <td className="font-medium">{p.period}</td>
                            <td className="text-right tabular-nums font-semibold">{isMoney ? formatCurrency(p.value, result.measure?.currency) : formatNumber(p.value, 2)}</td>
                            <td className="text-right tabular-nums text-ink-500">{isMoney ? formatCurrency(p.lower, result.measure?.currency) : formatNumber(p.lower, 2)}</td>
                            <td className="text-right tabular-nums text-ink-500">{isMoney ? formatCurrency(p.upper, result.measure?.currency) : formatNumber(p.upper, 2)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Card>
                <div className="space-y-5">
                  {(result.models_evaluated || []).length > 0 && (
                    <Card className="p-4">
                      <h2 className="section-title mb-3">Models evaluated on holdout</h2>
                      <div className="overflow-auto rounded-lg border border-ink-200">
                        <table className="table-base">
                          <thead>
                            <tr>
                              <th>Model</th>
                              <th className="text-right">MAE</th>
                              <th className="text-right">RMSE</th>
                              <th className="text-right">MAPE</th>
                              <th className="text-right">R²</th>
                            </tr>
                          </thead>
                          <tbody>
                            {(result.models_evaluated || []).map((m: any) => (
                              <tr key={m.key} className={m.key === result.selected_model?.key ? "bg-brand-50/50" : ""}>
                                <td className="font-medium">{m.label}{m.key === result.selected_model?.key ? " ★" : ""}</td>
                                <td className="text-right tabular-nums">{formatNumber(m.mae, 2)}</td>
                                <td className="text-right tabular-nums">{formatNumber(m.rmse, 2)}</td>
                                <td className="text-right tabular-nums">{m.mape !== null ? `${m.mape}%` : "—"}</td>
                                <td className="text-right tabular-nums">{m.r2 ?? "—"}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </Card>
                  )}
                  <Card className="p-4">
                    <h2 className="section-title mb-2">Notes and limitations</h2>
                    <ul className="list-disc space-y-1 pl-5 text-xs text-ink-500">
                      {(result.notes || []).map((n, i) => <li key={`n${i}`}>{n}</li>)}
                      {(result.limitations || []).map((n, i) => <li key={`l${i}`}>{n}</li>)}
                    </ul>
                  </Card>
                </div>
              </div>
            </>
          )}

          {!result && !running && (
            <Card className="flex flex-col items-center gap-2 p-10 text-center">
              <TrendingUp className="h-7 w-7 text-ink-300" />
              <p className="text-sm font-medium text-ink-700">No forecast yet</p>
              <p className="max-w-md text-xs text-ink-500">Choose the horizon and model, then select “Run forecast”. A dataset needs a date column and at least 8 monthly periods.</p>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
