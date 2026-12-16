import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { UploadCloud, FileCheck2, AlertTriangle, X, CheckCircle2, RefreshCw, ExternalLink, FileSpreadsheet } from "lucide-react";
import { toast } from "sonner";
import { api, ApiError } from "../lib/api";
import type { ETLJob, InspectResult } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { Card, ProgressBar, Spinner, StatusBadge } from "../components/ui";
import { formatBytes, formatDuration, formatNumber, titleCase } from "../lib/utils";

const ACCEPT = ".csv,.tsv,.json,.jsonl,.ndjson,.xml,.xlsx,.xls,.xlsb,.ods,.pdf,.docx,.txt,.html,.htm,.parquet,.avro,.orc,.sql,.sqlite,.db,.png,.jpg,.jpeg,.tif,.tiff,.gif";

export default function Upload() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const [inspect, setInspect] = useState<InspectResult | null>(null);
  const [inspectError, setInspectError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [sheet, setSheet] = useState("");
  const [table, setTable] = useState("");
  const [tableIndex, setTableIndex] = useState("");
  const [jobs, setJobs] = useState<ETLJob[]>([]);
  const [phase, setPhase] = useState<"idle" | "uploading" | "processing">("idle");
  const [uploadPct, setUploadPct] = useState(0);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const reset = () => {
    setFile(null);
    setInspect(null);
    setInspectError(null);
    setName("");
    setSheet("");
    setTable("");
    setTableIndex("");
    setUploadError(null);
    setUploadPct(0);
    if (inputRef.current) inputRef.current.value = "";
  };

  const handleFile = useCallback(async (f: File) => {
    setFile(f);
    setInspect(null);
    setInspectError(null);
    setUploadError(null);
    setName(f.name.replace(/\.[^.]+$/, ""));
    setSheet("");
    setTable("");
    setTableIndex("");
    setInspecting(true);
    try {
      const res = await api.inspect(f);
      setInspect(res);
      if (res.supported) {
        if (res.format === "pdf" && res.table_count && res.table_count > 0) setTableIndex("");
        if (res.sheets?.length) setSheet(res.sheets[0]);
        if (res.tables?.length) setTable(res.tables[0]);
      }
    } catch (err: any) {
      setInspectError(err.message || "Could not inspect the file.");
    } finally {
      setInspecting(false);
    }
  }, []);

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    const f = e.dataTransfer.files?.[0];
    if (f) handleFile(f);
  };

  const canUpload = !!file && !!inspect && inspect.supported && !inspect.duplicate_dataset_id && phase === "idle";

  const startUpload = async () => {
    if (!file || !inspect) return;
    setUploadError(null);
    setPhase("uploading");
    setUploadPct(0);
    try {
      const res = await api.upload(
        file,
        {
          name: name.trim() || undefined,
          sheet_name: inspect.format && ["xlsx", "xls", "xlsb", "ods"].includes(inspect.format) ? sheet || undefined : undefined,
          table_index: inspect.format === "pdf" && tableIndex !== "" ? tableIndex : undefined,
          table_name: (inspect.format === "json" || inspect.format === "xml" || inspect.format === "sql" || inspect.format === "sqlite") && table ? table : undefined,
        },
        (pct) => setUploadPct(pct),
      );
      toast.success("File uploaded. The ETL pipeline started.");
      setJobs((prev) => [res.job, ...prev]);
      setPhase("processing");
      queryClient.invalidateQueries({ queryKey: ["datasets"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    } catch (err: any) {
      setPhase("idle");
      const msg = err instanceof ApiError ? err.message : err?.message || "Upload failed.";
      setUploadError(msg);
      toast.error(msg);
    }
  };

  // Poll active jobs from this upload session
  useEffect(() => {
    const active = jobs.filter((j) => j.status === "running" || j.status === "queued");
    if (!active.length) return;
    const timer = setInterval(async () => {
      const updates = await Promise.all(
        active.map((j) =>
          api
            .getJob(j.id)
            .then((fresh) => fresh)
            .catch(() => j),
        ),
      );
      setJobs((prev) => {
        let changed = false;
        const next = prev.map((j) => {
          const u = updates.find((x) => x.id === j.id);
          if (u && (u.status !== j.status || u.progress !== j.progress || u.stage !== j.stage)) changed = true;
          return u || j;
        });
        return changed ? next : prev;
      });
      for (const u of updates) {
        if (u.status === "completed" && jobs.find((j) => j.id === u.id)?.status !== "completed") {
          toast.success(`Processing finished: ${u.dataset_name || "dataset"} is ready.`);
          queryClient.invalidateQueries({ queryKey: ["datasets"] });
        }
        if (u.status === "failed" && jobs.find((j) => j.id === u.id)?.status !== "failed") {
          toast.error(`Processing failed: ${u.error || "see job logs"}`);
          queryClient.invalidateQueries({ queryKey: ["datasets"] });
        }
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [jobs, queryClient]);

  const activeJobs = jobs.filter((j) => j.status === "running" || j.status === "queued");

  return (
    <div>
      <PageHeader title="Upload & ETL" description="Drop a file. DataFusion AI detects the format from the content, shows what it found, then runs the ETL pipeline." />

      <div className="grid gap-5 lg:grid-cols-5">
        <div className="space-y-5 lg:col-span-3">
          <Card className="p-4">
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={onDrop}
              className={`flex cursor-pointer flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed px-6 py-12 text-center transition-colors ${
                dragOver ? "border-brand-500 bg-brand-50" : "border-ink-200 bg-ink-50/50 hover:border-brand-400 hover:bg-brand-50/40"
              }`}
              onClick={() => inputRef.current?.click()}
            >
              <div className="flex h-12 w-12 items-center justify-center rounded-full bg-white text-brand-600 shadow-card">
                <UploadCloud className="h-6 w-6" />
              </div>
              <div>
                <p className="text-sm font-semibold text-ink-800">Drop a data file here, or click to choose</p>
                <p className="mt-1 text-xs text-ink-500">CSV, TSV, JSON, JSONL, XML, XLSX, XLS, XLSB, ODS, PDF, DOCX, TXT, HTML, Parquet, Avro, ORC, SQL, SQLite, images (OCR)</p>
              </div>
              <input
                ref={inputRef}
                type="file"
                accept={ACCEPT}
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) handleFile(f);
                }}
              />
            </div>
          </Card>

          {file && (
            <Card className="p-4">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
                  <FileSpreadsheet className="h-5 w-5" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-semibold text-ink-900">{file.name}</div>
                  <div className="text-xs text-ink-400">{formatBytes(file.size)}</div>
                </div>
                <button onClick={reset} className="rounded-lg p-1.5 text-ink-400 hover:bg-ink-100 hover:text-ink-700" aria-label="Remove file" disabled={phase !== "idle"}>
                  <X className="h-4 w-4" />
                </button>
              </div>

              {inspecting && (
                <div className="mt-4 flex items-center gap-2 text-sm text-ink-500">
                  <Spinner /> Detecting format and inspecting content…
                </div>
              )}

              {inspectError && <div className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{inspectError}</div>}

              {inspect && (
                <div className="mt-4 space-y-4">
                  <div className={`rounded-lg border px-3 py-2.5 text-sm ${inspect.supported ? "border-emerald-200 bg-emerald-50" : "border-red-200 bg-red-50"}`}>
                    <div className="flex items-center gap-2 font-semibold text-ink-800">
                      {inspect.supported ? <CheckCircle2 className="h-4 w-4 text-emerald-600" /> : <AlertTriangle className="h-4 w-4 text-red-600" />}
                      {inspect.format_label}
                      <span className="rounded bg-white/70 px-1.5 py-0.5 text-[10px] font-medium text-ink-500">{titleCase(inspect.format)}</span>
                    </div>
                    <p className="mt-1 text-xs text-ink-600">{inspect.reason}</p>
                    {!inspect.supported && inspect.message && <p className="mt-1 text-xs text-red-700">{inspect.message}</p>}
                  </div>

                  {inspect.warnings.length > 0 && (
                    <div className="space-y-1.5">
                      {inspect.warnings.map((w, i) => (
                        <div key={i} className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                          <span>{w}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  {inspect.duplicate_dataset_id && (
                    <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2.5 text-sm text-amber-900">
                      <div className="font-semibold">This file is already uploaded</div>
                      <p className="mt-0.5 text-xs">The same content exists as “{inspect.duplicate_dataset_name || "an existing dataset"}”. Delete the existing dataset first, or upload a different file.</p>
                      <Link to={`/app/datasets/${inspect.duplicate_dataset_id}`} className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-amber-900 underline">
                        Open existing dataset <ExternalLink className="h-3 w-3" />
                      </Link>
                    </div>
                  )}

                  {inspect.supported && !inspect.duplicate_dataset_id && (
                    <div className="space-y-3">
                      <label className="block">
                        <span className="label">Dataset name</span>
                        <input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} placeholder="Dataset name" disabled={phase !== "idle"} />
                      </label>

                      {inspect.sheets.length > 0 && (
                        <label className="block">
                          <span className="label">Worksheet ({inspect.sheets.length} found)</span>
                          <select className="input" value={sheet} onChange={(e) => setSheet(e.target.value)} disabled={phase !== "idle"}>
                            {inspect.sheets.map((s) => (
                              <option key={s} value={s}>
                                {s}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}

                      {inspect.tables.length > 0 && (
                        <label className="block">
                          <span className="label">Table ({inspect.tables.length} found)</span>
                          <select className="input" value={table} onChange={(e) => setTable(e.target.value)} disabled={phase !== "idle"}>
                            {inspect.tables.map((t) => (
                              <option key={t} value={t}>
                                {t}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}

                      {inspect.format === "pdf" && (
                        <label className="block">
                          <span className="label">PDF table index {inspect.table_count !== null ? `(${inspect.table_count} table(s) detected)` : ""}</span>
                          <input className="input" type="number" min={0} value={tableIndex} onChange={(e) => setTableIndex(e.target.value)} placeholder="Default: largest table" disabled={phase !== "idle"} />
                          <span className="mt-1 block text-[11px] text-ink-400">Leave empty to use the first usable table. If the PDF has no tables, text is extracted instead.</span>
                        </label>
                      )}

                      {phase === "uploading" && (
                        <div>
                          <div className="mb-1 flex justify-between text-xs text-ink-500">
                            <span>Uploading…</span>
                            <span>{uploadPct}%</span>
                          </div>
                          <ProgressBar value={uploadPct} />
                        </div>
                      )}

                      {uploadError && <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{uploadError}</div>}

                      <button className="btn-primary w-full py-2.5" onClick={startUpload} disabled={!canUpload}>
                        {phase !== "idle" ? <Spinner /> : <UploadCloud className="h-4 w-4" />}
                        {phase === "uploading" ? "Uploading…" : phase === "processing" ? "Processing… (you can upload another file)" : "Upload and process"}
                      </button>
                      {phase === "processing" && (
                        <button className="btn-secondary w-full" onClick={reset}>
                          <RefreshCw className="h-4 w-4" /> Choose another file
                        </button>
                      )}
                    </div>
                  )}

                  {(phase === "processing" || phase === "uploading") && (
                    <button className="btn-secondary w-full" onClick={reset} disabled={phase === "processing"}>
                      Choose another file
                    </button>
                  )}
                </div>
              )}
            </Card>
          )}
        </div>

        <div className="space-y-5 lg:col-span-2">
          <Card className="p-4">
            <h2 className="section-title mb-3">This session’s jobs</h2>
            {jobs.length === 0 ? (
              <p className="py-6 text-center text-sm text-ink-400">Uploaded jobs will appear here with live progress.</p>
            ) : (
              <div className="space-y-3">
                {jobs.map((j) => (
                  <div key={j.id} className="rounded-xl border border-ink-100 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-semibold text-ink-900">{j.dataset_name || "Dataset"}</span>
                      <StatusBadge status={j.status} />
                    </div>
                    <div className="mt-2 flex items-center justify-between text-[11px] text-ink-500">
                      <span>
                        {titleCase(j.stage)} · {j.progress}%
                      </span>
                      {j.duration_ms !== null && <span>{formatDuration(j.duration_ms)}</span>}
                    </div>
                    <ProgressBar className="mt-1.5" value={j.progress} tone={j.status === "failed" ? "danger" : j.status === "completed" ? "success" : "brand"} />
                    {j.status === "completed" && (
                      <div className="mt-2.5 grid grid-cols-3 gap-2 text-center text-[11px]">
                        <div className="rounded-lg bg-ink-50 p-1.5">
                          <div className="font-bold text-ink-800">{formatNumber(j.rows_extracted)}</div>
                          <div className="text-ink-400">extracted</div>
                        </div>
                        <div className="rounded-lg bg-ink-50 p-1.5">
                          <div className="font-bold text-ink-800">{formatNumber(j.rows_loaded)}</div>
                          <div className="text-ink-400">loaded</div>
                        </div>
                        <div className="rounded-lg bg-ink-50 p-1.5">
                          <div className="font-bold text-ink-800">{formatNumber(j.duplicate_records)}</div>
                          <div className="text-ink-400">duplicates</div>
                        </div>
                      </div>
                    )}
                    {j.status === "failed" && <div className="mt-2 rounded-lg bg-red-50 px-2 py-1.5 text-xs text-red-700">{j.error}</div>}
                    <div className="mt-2.5 flex gap-2">
                      <Link to={`/app/datasets/${j.dataset_id}`} className="btn-secondary flex-1 py-1.5 text-xs">
                        <FileCheck2 className="h-3.5 w-3.5" /> Open dataset
                      </Link>
                      {j.status === "completed" && (
                        <Link to={`/app/visualizations?dataset=${j.dataset_id}`} className="btn-primary flex-1 py-1.5 text-xs">
                          View dashboard
                        </Link>
                      )}
                    </div>
                  </div>
                ))}
                {activeJobs.length > 0 && (
                  <p className="text-center text-[11px] text-ink-400">Progress updates automatically every 1.5 seconds.</p>
                )}
              </div>
            )}
          </Card>

          <Card className="p-4">
            <h2 className="section-title mb-2">What happens after upload</h2>
            <ol className="space-y-2 text-xs leading-relaxed text-ink-500">
              <li><strong className="text-ink-700">1. Detect & extract</strong> — the format comes from the file content, not only the extension. Raw data is saved as Parquet parts.</li>
              <li><strong className="text-ink-700">2. Clean & infer</strong> — types, dates, currencies and meanings are inferred. Exact duplicates are removed and invalid rows are counted.</li>
              <li><strong className="text-ink-700">3. Profile & score</strong> — every column is profiled and the quality score is computed from completeness, validity, uniqueness and consistency.</li>
              <li><strong className="text-ink-700">4. Publish</strong> — a cleaned Parquet dataset is ready for dashboards, analysis, forecasting and reports.</li>
            </ol>
            <p className="mt-3 rounded-lg bg-ink-50 px-3 py-2 text-[11px] text-ink-500">Ambiguous numeric columns (for example “amount”) are flagged. Confirm their meaning on the dataset page before they are used in business metrics.</p>
          </Card>
        </div>
      </div>
    </div>
  );
}
