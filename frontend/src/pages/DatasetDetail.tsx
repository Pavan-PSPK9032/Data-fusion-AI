import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  BarChart3,
  CheckCircle2,
  Database,
  FileText,
  Lightbulb,
  LineChart,
  RefreshCw,
  Table2,
  Trash2,
  TrendingUp,
  ShieldCheck,
  AlertTriangle,
  ArrowUp,
  ArrowDown,
} from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import type { ColumnProfile, DatasetDetail as DatasetDetailType } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { Badge, Card, ConfirmDialog, EmptyState, ErrorBox, GradeBadge, PageLoader, ProgressBar, ScoreBar, Spinner, StatusBadge, Tabs } from "../components/ui";
import { formatBytes, formatDate, formatDuration, formatNumber, formatValue, titleCase } from "../lib/utils";

const SEMANTIC_OPTIONS = [
  "revenue",
  "cost",
  "profit",
  "quantity",
  "price",
  "percent",
  "customer",
  "product",
  "category",
  "region",
  "date",
  "identifier",
  "numeric",
  "text",
  "boolean",
  "country",
  "city",
  "email",
  "phone",
  "url",
  "sku",
  "order",
  "employee",
  "department",
];
const ROLE_OPTIONS = ["measure", "dimension", "date", "identifier", "geo", "text"];

function InfoRow({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-1.5 text-sm">
      <span className="shrink-0 text-ink-400">{label}</span>
      <span className="text-right font-medium text-ink-800">{value}</span>
    </div>
  );
}

function OverviewTab({ ds, onDelete, onReprocess }: { ds: DatasetDetailType; onDelete: () => void; onReprocess: (opts: { sheet_name?: string | null; table_index?: number | null }) => void; }) {
  const meta = ds.extraction_meta || {};
  const sheets: string[] = meta.sheets || [];
  const options = ds.extraction_options || {};
  const [sheet, setSheet] = useState<string>(options.sheet_name || "");
  const [tableIndex, setTableIndex] = useState<string>(options.table_index !== undefined && options.table_index !== null ? String(options.table_index) : "");
  const warnings: string[] = meta.extraction_warnings || [meta.detection_reason].filter(Boolean);
  const limitations: string[] = meta.limitations || [];

  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Card className="p-4 lg:col-span-2">
        <h2 className="section-title mb-3">Dataset summary</h2>
        <div className="grid gap-x-8 sm:grid-cols-2">
          <div className="divide-y divide-ink-100">
            <InfoRow label="Status" value={<StatusBadge status={ds.status} />} />
            <InfoRow label="Original file" value={<span className="break-all">{ds.original_filename}</span>} />
            <InfoRow label="Detected format" value={<Badge tone="brand">{meta.format_label || ds.format.toUpperCase()}</Badge>} />
            <InfoRow label="Source" value={titleCase(ds.source)} />
            <InfoRow label="File size" value={formatBytes(ds.size_bytes)} />
            <InfoRow label="Rows" value={formatNumber(ds.row_count)} />
            <InfoRow label="Columns" value={ds.column_count} />
          </div>
          <div className="divide-y divide-ink-100">
            <InfoRow label="Quality score" value={<span className="flex items-center gap-2"><ScoreBar value={ds.quality_score} className="w-24" /><GradeBadge grade={ds.quality_grade} /></span>} />
            <InfoRow label="Created" value={formatDate(ds.created_at)} />
            <InfoRow label="Updated" value={formatDate(ds.updated_at)} />
            {meta.selected_sheet && <InfoRow label="Selected sheet" value={meta.selected_sheet} />}
            {meta.rows_extracted !== undefined && <InfoRow label="Rows extracted" value={formatNumber(meta.rows_extracted)} />}
            {meta.duplicate_records !== undefined && <InfoRow label="Duplicates removed" value={formatNumber(meta.duplicate_records)} />}
            {meta.invalid_records !== undefined && <InfoRow label="Invalid records" value={formatNumber(meta.invalid_records)} />}
            {ds.latest_job?.id && <InfoRow label="Latest job" value={<Link className="text-brand-600 hover:underline" to="/app/jobs">{ds.latest_job.id.slice(0, 8)} · {titleCase(ds.latest_job.stage)}</Link>} />}
          </div>
        </div>

        {meta.detection_reason && (
          <div className="mt-4 rounded-lg bg-ink-50 px-3 py-2 text-xs text-ink-600">
            <span className="font-semibold text-ink-700">Format detection:</span> {meta.detection_reason}
          </div>
        )}

        {warnings.length > 0 && (
          <div className="mt-4 space-y-1.5">
            {warnings.map((w, i) => (
              <div key={i} className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" /> <span>{w}</span>
              </div>
            ))}
          </div>
        )}
        {limitations.length > 0 && (
          <div className="mt-3 space-y-1.5">
            {limitations.map((w, i) => (
              <div key={i} className="flex items-start gap-2 rounded-lg border border-ink-200 bg-ink-50 px-3 py-2 text-xs text-ink-600">
                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" /> <span>{w}</span>
              </div>
            ))}
          </div>
        )}

        {ds.preview?.length > 0 && (
          <div className="mt-5">
            <h3 className="mb-2 text-sm font-semibold text-ink-800">Data preview ({ds.preview.length} rows)</h3>
            <div className="max-h-72 overflow-auto rounded-lg border border-ink-200">
              <table className="table-base">
                <thead>
                  <tr>
                    {Object.keys(ds.preview[0]).map((k) => (
                      <th key={k}>{k}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {ds.preview.slice(0, 15).map((row, i) => (
                    <tr key={i}>
                      {Object.keys(ds.preview[0]).map((k) => (
                        <td key={k} className="max-w-[220px] truncate">{row[k] === null || row[k] === undefined ? <span className="text-ink-300">—</span> : String(row[k])}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Card>

      <div className="space-y-5">
        {ds.status === "ready" && (
          <Card className="p-4">
            <h2 className="section-title mb-3">Analyse this dataset</h2>
            <div className="grid grid-cols-2 gap-2">
              {[
                { to: "visualizations", label: "Visualizations", icon: BarChart3 },
                { to: "analytics", label: "Analytics", icon: LineChart },
                { to: "insights", label: "Insights", icon: Lightbulb },
                { to: "forecast", label: "Forecast", icon: TrendingUp },
                { to: "reports", label: "Reports", icon: FileText },
              ].map((a) => (
                <Link key={a.to} to={`/app/${a.to}?dataset=${ds.id}`} className="flex items-center gap-2 rounded-lg border border-ink-200 px-3 py-2 text-xs font-medium text-ink-700 hover:border-brand-300 hover:bg-brand-50/50">
                  <a.icon className="h-3.5 w-3.5 text-brand-600" /> {a.label}
                </Link>
              ))}
            </div>
          </Card>
        )}

        {ds.source === "upload" && ds.status !== "processing" && ds.status !== "queued" && (
          <Card className="p-4">
            <h2 className="section-title mb-2">Reprocess</h2>
            <p className="mb-3 text-xs text-ink-500">Run the ETL pipeline again with different source options. The stored original file is reused.</p>
            {sheets.length > 0 && (
              <label className="mb-3 block">
                <span className="label">Worksheet</span>
                <select className="input" value={sheet} onChange={(e) => setSheet(e.target.value)}>
                  <option value="">Default</option>
                  {sheets.map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
              </label>
            )}
            {ds.format === "pdf" && (
              <label className="mb-3 block">
                <span className="label">Table index (optional)</span>
                <input className="input" type="number" min={0} value={tableIndex} onChange={(e) => setTableIndex(e.target.value)} placeholder="Default: largest table" />
              </label>
            )}
            <button
              className="btn-secondary w-full"
              onClick={() =>
                onReprocess({
                  ...(sheets.length > 0 && ds.format !== "pdf" ? { sheet_name: sheet || null } : {}),
                  ...(ds.format === "pdf" ? { table_index: tableIndex === "" ? null : Number(tableIndex) } : {}),
                })
              }
            >
              <RefreshCw className="h-4 w-4" /> Reprocess dataset
            </button>
          </Card>
        )}

        <Card className="p-4">
          <h2 className="section-title mb-2">Danger zone</h2>
          <p className="mb-3 text-xs text-ink-500">Deletes the dataset, its cleaned Parquet file, raw parts, reports and saved analyses.</p>
          <button className="btn-danger w-full" onClick={onDelete}>
            <Trash2 className="h-4 w-4" /> Delete dataset
          </button>
        </Card>
      </div>
    </div>
  );
}

function QualityTab({ datasetId }: { datasetId: string }) {
  const q = useQuery({ queryKey: ["quality", datasetId], queryFn: () => api.quality(datasetId) });
  if (q.isLoading) return <PageLoader />;
  if (q.isError) return <ErrorBox message={(q.error as Error).message} onRetry={() => q.refetch()} />;
  const data = q.data!;
  const quality: any = data.quality || {};
  const dims: Record<string, number> = quality.dimensions || {};
  const weights: Record<string, number> = quality.weights || { completeness: 35, validity: 25, uniqueness: 20, consistency: 20 };
  const dimLabels: Record<string, string> = { completeness: "Completeness", validity: "Validity", uniqueness: "Uniqueness", consistency: "Consistency" };
  const issues: any[] = quality.issues || [];

  return (
    <div className="space-y-5">
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="flex flex-col items-center justify-center p-6">
          <div className="text-xs font-medium uppercase tracking-wide text-ink-400">Quality score</div>
          <div className="mt-2 flex items-end gap-2">
            <span className="text-5xl font-extrabold tracking-tight text-ink-900">{quality.score !== undefined ? Number(quality.score).toFixed(0) : "—"}</span>
            <span className="pb-1 text-sm text-ink-400">/ 100</span>
            <span className="pb-1.5"><GradeBadge grade={quality.grade} /></span>
          </div>
          <ScoreBar value={quality.score} className="mt-4 w-full" />
          <p className="mt-3 text-center text-xs text-ink-500">Weighted from the four dimensions below. Higher is better. Missing values and invalid cells lower the score.</p>
        </Card>
        <Card className="p-5 lg:col-span-2">
          <h3 className="section-title mb-4">Dimensions</h3>
          <div className="space-y-4">
            {Object.keys(dimLabels).map((k) => (
              <div key={k}>
                <div className="mb-1 flex items-center justify-between text-xs">
                  <span className="font-medium text-ink-700">
                    {dimLabels[k]} <span className="font-normal text-ink-400">· weight {weights[k]}%</span>
                  </span>
                  <span className="font-semibold tabular-nums text-ink-800">{dims[k] !== undefined ? `${Number(dims[k]).toFixed(1)}%` : "—"}</span>
                </div>
                <ScoreBar value={dims[k]} />
              </div>
            ))}
          </div>
          <div className="mt-4 grid grid-cols-2 gap-2 text-center text-xs sm:grid-cols-4">
            <div className="rounded-lg bg-ink-50 p-2"><div className="text-base font-bold text-ink-900">{formatNumber(quality.missing_cells || 0)}</div><div className="text-ink-400">missing cells</div></div>
            <div className="rounded-lg bg-ink-50 p-2"><div className="text-base font-bold text-ink-900">{formatNumber(quality.invalid_cells || 0)}</div><div className="text-ink-400">invalid cells</div></div>
            <div className="rounded-lg bg-ink-50 p-2"><div className="text-base font-bold text-ink-900">{formatNumber(quality.duplicate_records || 0)}</div><div className="text-ink-400">duplicates removed</div></div>
            <div className="rounded-lg bg-ink-50 p-2"><div className="text-base font-bold text-ink-900">{formatNumber(data.columns.length)}</div><div className="text-ink-400">columns profiled</div></div>
          </div>
        </Card>
      </div>

      <Card className="p-4">
        <h3 className="section-title mb-3">Issues found</h3>
        {issues.length === 0 ? (
          <div className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2.5 text-sm text-emerald-700">
            <CheckCircle2 className="h-4 w-4" /> No data-quality issues were detected.
          </div>
        ) : (
          <div className="space-y-2">
            {issues.map((issue, i) => {
              const severe = issue.severity === "high" || issue.severity === "error";
              return (
                <div key={i} className={`flex items-start gap-2.5 rounded-lg border px-3 py-2 text-sm ${severe ? "border-red-200 bg-red-50 text-red-800" : "border-amber-200 bg-amber-50 text-amber-800"}`}>
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <div className="flex-1">
                    <div className="font-medium">{titleCase(issue.type || "issue")}{issue.column ? ` · ${issue.column}` : ""}</div>
                    <div className="text-xs opacity-90">{issue.message}</div>
                  </div>
                  {issue.count !== undefined && <span className="rounded bg-white/60 px-1.5 py-0.5 text-[11px] font-semibold">{formatNumber(issue.count)}</span>}
                </div>
              );
            })}
          </div>
        )}
        {(quality.notes || []).length > 0 && (
          <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-ink-500">
            {quality.notes.map((n: string, i: number) => <li key={i}>{n}</li>)}
          </ul>
        )}
      </Card>

      <Card className="p-4">
        <h3 className="section-title mb-3">Column gaps</h3>
        <div className="overflow-x-auto rounded-lg border border-ink-200">
          <table className="table-base">
            <thead>
              <tr>
                <th>Column</th>
                <th>Meaning</th>
                <th>Type</th>
                <th className="text-right">Missing</th>
                <th className="w-40">Missing %</th>
                <th className="text-right">Unique</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {data.columns.map((c: any) => (
                <tr key={c.name}>
                  <td className="font-medium text-ink-800">{c.name}</td>
                  <td>{c.semantic_label || c.dtype}</td>
                  <td><span className="rounded bg-ink-100 px-1.5 py-0.5 text-[11px] text-ink-600">{c.dtype}</span></td>
                  <td className="text-right tabular-nums">{formatNumber(c.missing)}</td>
                  <td>
                    <ScoreBar value={100 - (c.missing_pct || 0)} />
                    <div className="mt-0.5 text-[10px] text-ink-400">{Number(c.missing_pct || 0).toFixed(1)}% missing</div>
                  </td>
                  <td className="text-right tabular-nums">{formatNumber(c.unique)}</td>
                  <td>
                    {c.ambiguous && !c.confirmed ? (
                      <Badge tone="warning">Needs confirmation</Badge>
                    ) : c.confirmed ? (
                      <Badge tone="success">Confirmed</Badge>
                    ) : (
                      <Badge tone="neutral">OK</Badge>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {(data.transform_log || []).length > 0 && (
        <Card className="p-4">
          <h3 className="section-title mb-3">Transformation log</h3>
          <div className="space-y-1.5">
            {data.transform_log.map((step: any, i: number) => (
              <div key={i} className="flex items-start gap-3 rounded-lg bg-ink-50 px-3 py-2 text-xs">
                <span className="w-5 shrink-0 font-mono text-ink-400">{i + 1}</span>
                <div className="min-w-0 flex-1">
                  <span className="font-semibold text-ink-800">{titleCase(step.step || "step")}</span>
                  {step.message && <span className="text-ink-600"> — {step.message}</span>}
                  {step.details && Object.keys(step.details).length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {Object.entries(step.details).map(([k, v]) => (
                        <span key={k} className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-ink-500">{k}: {typeof v === "object" ? JSON.stringify(v) : String(v)}</span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}

function SchemaTab({ datasetId }: { datasetId: string }) {
  const queryClient = useQueryClient();
  const q = useQuery({ queryKey: ["dataset", datasetId], queryFn: () => api.getDataset(datasetId) });
  const [editing, setEditing] = useState<string | null>(null);
  const [semantic, setSemantic] = useState("");
  const [role, setRole] = useState("");
  const [saving, setSaving] = useState(false);

  const save = async (col: ColumnProfile, confirmed: boolean) => {
    setSaving(true);
    try {
      const override: any = { confirmed };
      if (editing === col.name) {
        if (semantic) override.semantic = semantic;
        if (role) override.role = role;
      }
      const updated = await api.updateSchema(datasetId, { [col.name]: override });
      queryClient.setQueryData(["dataset", datasetId], updated);
      queryClient.invalidateQueries({ queryKey: ["datasets"] });
      queryClient.invalidateQueries({ queryKey: ["quality", datasetId] });
      toast.success(`Column “${col.name}” saved.`);
      setEditing(null);
    } catch (err: any) {
      toast.error(err.message || "Could not update the schema.");
    } finally {
      setSaving(false);
    }
  };

  if (q.isLoading) return <PageLoader />;
  if (q.isError) return <ErrorBox message={(q.error as Error).message} onRetry={() => q.refetch()} />;
  const ds = q.data!;
  const ambiguous = ds.schema.filter((c) => c.ambiguous && !c.confirmed);

  return (
    <div className="space-y-4">
      {ambiguous.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <div className="flex items-center gap-2 font-semibold"><AlertTriangle className="h-4 w-4" /> {ambiguous.length} column(s) need confirmation</div>
          <p className="mt-1 text-xs">These columns have generic names such as “amount” or “total”. Their meaning is not certain, so business metrics leave them out until you confirm or change them.</p>
        </div>
      )}
      <Card>
        <div className="overflow-x-auto">
          <table className="table-base">
            <thead>
              <tr>
                <th>Column</th>
                <th>Type</th>
                <th>Meaning</th>
                <th>Role</th>
                <th>Currency</th>
                <th className="text-right">Missing</th>
                <th className="text-right">Unique</th>
                <th>Status</th>
                <th className="text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {ds.schema.map((c) => {
                const isEditing = editing === c.name;
                return (
                  <tr key={c.name} className={c.ambiguous && !c.confirmed ? "bg-amber-50/50" : ""}>
                    <td>
                      <div className="font-mono text-xs font-semibold text-ink-800">{c.name}</div>
                      {ds.raw_columns?.[c.name] && ds.raw_columns[c.name] !== c.name && <div className="text-[10px] text-ink-400">from “{ds.raw_columns[c.name]}”</div>}
                    </td>
                    <td><span className="rounded bg-ink-100 px-1.5 py-0.5 text-[11px] text-ink-600">{c.dtype}</span></td>
                    <td>
                      {isEditing ? (
                        <select className="input py-1 text-xs" value={semantic || c.semantic} onChange={(e) => setSemantic(e.target.value)}>
                          {Array.from(new Set([c.semantic, ...SEMANTIC_OPTIONS])).map((s) => (
                            <option key={s} value={s}>{titleCase(s)}</option>
                          ))}
                        </select>
                      ) : (
                        <span className="text-xs">{c.semantic_label || c.semantic}</span>
                      )}
                    </td>
                    <td>
                      {isEditing ? (
                        <select className="input py-1 text-xs" value={role || c.role} onChange={(e) => setRole(e.target.value)}>
                          {Array.from(new Set([c.role, ...ROLE_OPTIONS])).map((r) => (
                            <option key={r} value={r}>{titleCase(r)}</option>
                          ))}
                        </select>
                      ) : (
                        <span className="text-xs">{titleCase(c.role || "—")}</span>
                      )}
                    </td>
                    <td className="text-xs">{c.currency || "—"}</td>
                    <td className="text-right text-xs tabular-nums">{formatNumber(c.missing)}</td>
                    <td className="text-right text-xs tabular-nums">{formatNumber(c.unique)}</td>
                    <td>
                      {c.ambiguous && !c.confirmed ? (
                        <Badge tone="warning">Needs confirmation</Badge>
                      ) : c.confirmed ? (
                        <Badge tone="success">Confirmed</Badge>
                      ) : (
                        <Badge tone="neutral">Inferred</Badge>
                      )}
                    </td>
                    <td>
                      <div className="flex justify-end gap-1.5">
                        {c.ambiguous && !c.confirmed && (
                          <button className="btn-primary px-2 py-1 text-xs" disabled={saving} onClick={() => save(c, true)}>
                            {saving ? <Spinner /> : <CheckCircle2 className="h-3 w-3" />} Confirm
                          </button>
                        )}
                        {isEditing ? (
                          <>
                            <button className="btn-primary px-2 py-1 text-xs" disabled={saving} onClick={() => save(c, true)}>
                              Save
                            </button>
                            <button className="btn-ghost px-2 py-1 text-xs" onClick={() => setEditing(null)}>
                              Cancel
                            </button>
                          </>
                        ) : (
                          <button
                            className="btn-secondary px-2 py-1 text-xs"
                            onClick={() => {
                              setEditing(c.name);
                              setSemantic(c.semantic);
                              setRole(c.role);
                            }}
                          >
                            Edit
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

function ExplorerTab({ datasetId }: { datasetId: string }) {
  const [page, setPage] = useState(0);
  const [limit, setLimit] = useState(50);
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<string | null>(null);
  const [order, setOrder] = useState<"asc" | "desc">("asc");

  const q = useQuery({
    queryKey: ["rows", datasetId, { page, limit, search, sortBy, order }],
    queryFn: () => api.rows(datasetId, { limit, offset: page * limit, search, sort_by: sortBy || undefined, order }),
  });

  const toggleSort = (name: string) => {
    if (sortBy === name) setOrder(order === "asc" ? "desc" : "asc");
    else {
      setSortBy(name);
      setOrder("asc");
    }
    setPage(0);
  };

  if (q.isLoading) return <PageLoader label="Loading rows…" />;
  if (q.isError) return <ErrorBox message={(q.error as Error).message} onRetry={() => q.refetch()} />;
  const data = q.data!;
  const shown = data.rows.length;
  const start = shown ? data.offset + 1 : 0;

  return (
    <div className="space-y-3">
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setSearch(searchInput.trim());
          setPage(0);
        }}
      >
        <input className="input max-w-xs" placeholder="Search any value in the rows…" value={searchInput} onChange={(e) => setSearchInput(e.target.value)} />
        <button type="submit" className="btn-secondary">Search</button>
        {search && (
          <button type="button" className="btn-ghost text-xs" onClick={() => { setSearch(""); setSearchInput(""); setPage(0); }}>
            Clear search
          </button>
        )}
        <div className="ml-auto flex items-center gap-2 text-xs text-ink-500">
          <span>Rows per page</span>
          <select className="input w-auto py-1.5" value={limit} onChange={(e) => { setLimit(Number(e.target.value)); setPage(0); }}>
            {[25, 50, 100, 200].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          <button type="button" className="btn-secondary px-2.5 py-1.5 text-xs" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>Previous</button>
          <button type="button" className="btn-secondary px-2.5 py-1.5 text-xs" disabled={page * limit + limit >= data.filtered_total} onClick={() => setPage((p) => p + 1)}>Next</button>
        </div>
      </form>
      <div className="text-xs text-ink-500">
        Showing {formatNumber(start)}–{formatNumber(data.offset + shown)} of {formatNumber(data.filtered_total)}
        {search ? ` matching rows (${formatNumber(data.total)} total)` : " rows"}
      </div>
      <Card>
        <div className="max-h-[65vh] overflow-auto">
          <table className="table-base">
            <thead>
              <tr>
                {data.columns.map((c) => (
                  <th key={c.name}>
                    <button className="inline-flex items-center gap-1 hover:text-ink-800" onClick={() => toggleSort(c.name)}>
                      {c.name}
                      {sortBy === c.name ? order === "asc" ? <ArrowUp className="h-3 w-3 text-brand-600" /> : <ArrowDown className="h-3 w-3 text-brand-600" /> : null}
                    </button>
                    <div className="text-[10px] font-normal normal-case text-ink-400">{c.label && c.label !== c.name ? c.label : c.dtype}</div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row, i) => (
                <tr key={i} className="hover:bg-ink-50/60">
                  {data.columns.map((c) => (
                    <td key={c.name} className="max-w-[260px] truncate whitespace-nowrap font-mono text-xs">
                      {row[c.name] === null || row[c.name] === undefined ? <span className="text-ink-300">null</span> : formatValue(row[c.name])}
                    </td>
                  ))}
                </tr>
              ))}
              {data.rows.length === 0 && (
                <tr><td colSpan={data.columns.length || 1} className="py-10 text-center text-sm text-ink-400">No rows match your search.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

export default function DatasetDetail() {
  const { datasetId } = useParams<{ datasetId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") || "overview";
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const q = useQuery({
    queryKey: ["dataset", datasetId],
    queryFn: () => api.getDataset(datasetId!),
    enabled: !!datasetId,
    refetchInterval: (query) => {
      const st = (query.state.data as any)?.status;
      return st === "queued" || st === "processing" ? 1500 : false;
    },
  });

  // When the status becomes ready, refresh quality and schema queries.
  const status = q.data?.status;
  useEffect(() => {
    if (status === "ready" && datasetId) {
      queryClient.invalidateQueries({ queryKey: ["quality", datasetId] });
      queryClient.invalidateQueries({ queryKey: ["datasets"] });
    }
  }, [status, datasetId, queryClient]);

  const setTab = (key: string) => {
    const next = new URLSearchParams(params);
    next.set("tab", key);
    setParams(next, { replace: true });
  };

  const tabs = useMemo(
    () => [
      { key: "overview", label: "Overview", icon: <Database className="h-3.5 w-3.5" /> },
      { key: "quality", label: "Data Quality", icon: <ShieldCheck className="h-3.5 w-3.5" /> },
      { key: "schema", label: "Schema & Meanings", icon: <Table2 className="h-3.5 w-3.5" /> },
      { key: "explorer", label: "Data Explorer", icon: <Table2 className="h-3.5 w-3.5" /> },
    ],
    [],
  );

  if (q.isLoading) return <PageLoader />;
  if (q.isError) {
    return (
      <div>
        <Link to="/app/datasets" className="btn-ghost mb-3 px-0 text-xs"><ArrowLeft className="h-3.5 w-3.5" /> Back to datasets</Link>
        <ErrorBox message={(q.error as Error).message} onRetry={() => q.refetch()} />
      </div>
    );
  }
  const ds = q.data!;

  const doDelete = async () => {
    setDeleting(true);
    try {
      await api.deleteDataset(ds.id);
      toast.success(`Deleted “${ds.name}”.`);
      queryClient.invalidateQueries({ queryKey: ["datasets"] });
      navigate("/app/datasets");
    } catch (err: any) {
      toast.error(err.message || "Delete failed.");
    } finally {
      setDeleting(false);
    }
  };

  const doReprocess = async (opts: { sheet_name?: string | null; table_index?: number | null }) => {
    try {
      await api.reprocess(ds.id, opts);
      toast.success("Reprocessing started.");
      queryClient.invalidateQueries({ queryKey: ["dataset", ds.id] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    } catch (err: any) {
      toast.error(err.message || "Reprocess failed.");
    }
  };

  const active = ds.status === "queued" || ds.status === "processing";

  return (
    <div>
      <Link to="/app/datasets" className="btn-ghost mb-2 px-0 text-xs"><ArrowLeft className="h-3.5 w-3.5" /> Back to datasets</Link>
      <PageHeader
        title={ds.name}
        description={`${ds.original_filename} · ${ds.format.toUpperCase()} · ${formatBytes(ds.size_bytes)}`}
        actions={
          <>
            <StatusBadge status={ds.status} />
            {ds.status === "ready" && (
              <Link to={`/app/visualizations?dataset=${ds.id}`} className="btn-primary">
                <BarChart3 className="h-4 w-4" /> Open dashboard
              </Link>
            )}
          </>
        }
      />

      {active && (
        <Card className="mb-5 p-4">
          <div className="mb-2 flex items-center justify-between text-sm">
            <span className="flex items-center gap-2 font-medium text-ink-700">
              <Spinner /> {titleCase(ds.latest_job?.stage || ds.status)}… {ds.latest_job?.progress ?? 0}%
            </span>
            <Link to="/app/jobs" className="text-xs font-semibold text-brand-600 hover:underline">View job logs</Link>
          </div>
          <ProgressBar value={ds.latest_job?.progress ?? 5} />
          <p className="mt-2 text-xs text-ink-400">This page updates automatically when processing finishes.</p>
        </Card>
      )}
      {ds.status === "failed" && (
        <div className="mb-5 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <div className="font-semibold">Processing failed</div>
            <div className="text-xs">{ds.error || ds.latest_job?.error || "The ETL pipeline could not process this file."}</div>
            <Link to="/app/jobs" className="mt-1 inline-block text-xs font-semibold underline">Open ETL Processing to see logs and retry</Link>
          </div>
        </div>
      )}
      {ds.status === "cancelled" && (
        <div className="mb-5 rounded-xl border border-ink-200 bg-ink-50 p-4 text-sm text-ink-600">Processing was cancelled. You can retry it from the ETL Processing page.</div>
      )}

      <div className="mb-4">
        <Tabs tabs={tabs.filter((t) => t.key === "overview" || t.key === "schema" || ds.status === "ready").map((t) => t)} active={tab} onChange={setTab} />
      </div>

      {ds.status !== "ready" && tab !== "overview" && (
        <Card><EmptyState title="Not ready yet" description="Quality and row explorer are available after the ETL job completes." /></Card>
      )}
      {tab === "overview" && (
        <OverviewTab
          ds={ds}
          onDelete={() => setConfirmDelete(true)}
          onReprocess={doReprocess}
        />
      )}
      {tab === "quality" && ds.status === "ready" && <QualityTab datasetId={ds.id} />}
      {tab === "schema" && <SchemaTab datasetId={ds.id} />}
      {tab === "explorer" && ds.status === "ready" && <ExplorerTab datasetId={ds.id} />}

      <ConfirmDialog
        open={confirmDelete}
        title="Delete dataset?"
        message={`“${ds.name}” and its files, reports and saved analyses will be permanently deleted.`}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={doDelete}
        busy={deleting}
      />
    </div>
  );
}
