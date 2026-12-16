import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { GitMerge, Users, Database, Sparkles, CheckCircle2, AlertTriangle, Eye } from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import type { Dataset } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { Badge, Card, EmptyState, ErrorBox, Modal, PageLoader, Spinner } from "../components/ui";
import { formatDate, titleCase } from "../lib/utils";

function DatasetColumns({ datasets, value, onChange, label }: { datasets: Dataset[]; value: string; onChange: (id: string) => void; label: string }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Select dataset…</option>
        {datasets.map((d) => (
          <option key={d.id} value={d.id}>{d.name}</option>
        ))}
      </select>
    </label>
  );
}

export default function Integrations() {
  const queryClient = useQueryClient();
  const readyQ = useQuery({ queryKey: ["datasets", "ready"], queryFn: () => api.listDatasets({ status: "ready", page_size: 100 }) });
  const sugQ = useQuery({ queryKey: ["integrations", "suggestions"], queryFn: () => api.integrationSuggestions() });
  const histQ = useQuery({ queryKey: ["integrations", "history"], queryFn: () => api.integrations() });
  const datasets = readyQ.data?.items || [];

  const [leftId, setLeftId] = useState("");
  const [rightId, setRightId] = useState("");
  const [how, setHow] = useState("inner");
  const [leftKey, setLeftKey] = useState("");
  const [rightKey, setRightKey] = useState("");
  const [name, setName] = useState("");
  const [leftCols, setLeftCols] = useState<{ name: string; role: string; semantic_label?: string }[]>([]);
  const [rightCols, setRightCols] = useState<{ name: string; role: string; semantic_label?: string }[]>([]);
  const [preview, setPreview] = useState<any | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    if (!leftId) return setLeftCols([]);
    api.getDataset(leftId).then((d) => setLeftCols(d.schema)).catch(() => setLeftCols([]));
  }, [leftId]);
  useEffect(() => {
    if (!rightId) return setRightCols([]);
    api.getDataset(rightId).then((d) => setRightCols(d.schema)).catch(() => setRightCols([]));
  }, [rightId]);

  const buildBody = () => ({
    left_dataset_id: leftId,
    right_dataset_id: rightId,
    how,
    left_key: how === "union" ? null : leftKey || null,
    right_key: how === "union" ? null : rightKey || null,
  });

  const runPreview = async () => {
    if (!leftId || !rightId) {
      toast.error("Choose two datasets first.");
      return;
    }
    if (leftId === rightId) {
      toast.error("Choose two different datasets.");
      return;
    }
    setPreviewing(true);
    try {
      const res = await api.integrationPreview(buildBody());
      setPreview(res);
    } catch (err: any) {
      toast.error(err.message || "Preview failed.");
    } finally {
      setPreviewing(false);
    }
  };

  const create = async () => {
    if (!leftId || !rightId) return;
    setCreating(true);
    try {
      const res = await api.createIntegration({ ...buildBody(), name: name.trim() || undefined });
      toast.success(`Integrated dataset “${res.dataset.name}” created.`);
      setPreview(null);
      setName("");
      queryClient.invalidateQueries({ queryKey: ["datasets"] });
      queryClient.invalidateQueries({ queryKey: ["integrations"] });
    } catch (err: any) {
      toast.error(err.message || "Integration failed.");
    } finally {
      setCreating(false);
    }
  };

  const applySuggestion = (s: any) => {
    setLeftId(s.left_dataset_id);
    setRightId(s.right_dataset_id);
    setHow(s.how);
    setLeftKey(s.left_key || "");
    setRightKey(s.right_key || "");
    setName(`${s.left_dataset_name || "Left"} ${s.how === "union" ? "union" : "joined with"} ${s.right_dataset_name || "Right"}`);
    setPreview(null);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const suggestions = sugQ.data?.suggestions || [];
  const history = histQ.data?.items || [];

  return (
    <div>
      <PageHeader title="Integrations" description="Join or merge two ready datasets. The engine suggests likely keys by matching column names, types and shared values, then shows a preview before saving." />

      <div className="grid gap-5 lg:grid-cols-5">
        <Card className="p-4 lg:col-span-2">
          <h2 className="section-title mb-3">Build an integration</h2>
          <div className="space-y-3">
            <DatasetColumns datasets={datasets} value={leftId} onChange={(v) => { setLeftId(v); setPreview(null); }} label="Left dataset" />
            <DatasetColumns datasets={datasets} value={rightId} onChange={(v) => { setRightId(v); setPreview(null); }} label="Right dataset" />
            <label className="block">
              <span className="label">Operation</span>
              <select className="input" value={how} onChange={(e) => { setHow(e.target.value); setPreview(null); }}>
                <option value="inner">Inner join — only matching keys</option>
                <option value="left">Left join — keep all left rows</option>
                <option value="right">Right join — keep all right rows</option>
                <option value="full">Full join — keep all rows from both</option>
                <option value="union">Union — append rows (same columns)</option>
              </select>
            </label>
            {how !== "union" && (
              <div className="grid grid-cols-2 gap-2">
                <label className="block">
                  <span className="label">Left key</span>
                  <select className="input" value={leftKey} onChange={(e) => { setLeftKey(e.target.value); setPreview(null); }}>
                    <option value="">Choose column…</option>
                    {leftCols.map((c) => <option key={c.name} value={c.name}>{c.name} ({titleCase(c.role || "")})</option>)}
                  </select>
                </label>
                <label className="block">
                  <span className="label">Right key</span>
                  <select className="input" value={rightKey} onChange={(e) => { setRightKey(e.target.value); setPreview(null); }}>
                    <option value="">Choose column…</option>
                    {rightCols.map((c) => <option key={c.name} value={c.name}>{c.name} ({titleCase(c.role || "")})</option>)}
                  </select>
                </label>
              </div>
            )}
            <label className="block">
              <span className="label">Result dataset name (optional)</span>
              <input className="input" value={name} maxLength={240} onChange={(e) => setName(e.target.value)} placeholder="Auto-generated from the inputs" />
            </label>
            <div className="flex gap-2">
              <button className="btn-secondary flex-1" onClick={runPreview} disabled={previewing || !leftId || !rightId}>
                {previewing ? <Spinner /> : <Eye className="h-4 w-4" />} Preview
              </button>
              <button className="btn-primary flex-1" onClick={create} disabled={creating || !leftId || !rightId}>
                {creating ? <Spinner /> : <GitMerge className="h-4 w-4" />} Create dataset
              </button>
            </div>
            <p className="text-[11px] text-ink-400">Always preview first. A join on a repeating key can multiply rows; the preview warns you. Unions append rows and do not remove duplicates across files.</p>
          </div>
        </Card>

        <div className="space-y-5 lg:col-span-3">
          <Card>
            <div className="flex items-center gap-2 border-b border-ink-100 px-4 py-3">
              <Sparkles className="h-4 w-4 text-brand-600" />
              <h2 className="section-title">Suggested integrations</h2>
              {suggestions.length > 0 && <Badge tone="brand">{suggestions.length}</Badge>}
            </div>
            {sugQ.isLoading ? (
              <PageLoader />
            ) : sugQ.isError ? (
              <div className="p-4"><ErrorBox message={(sugQ.error as Error).message} onRetry={() => sugQ.refetch()} /></div>
            ) : suggestions.length === 0 ? (
              <EmptyState icon={<GitMerge className="h-5 w-5" />} title="No suggestions yet" description="Upload at least two ready datasets with a shared column (for example customer_id) to see join suggestions." />
            ) : (
              <div className="divide-y divide-ink-100">
                {suggestions.slice(0, 8).map((s: any) => (
                  <div key={s.id} className="px-4 py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-ink-900">{s.left_dataset_name} + {s.right_dataset_name}</span>
                      <Badge tone={s.confidence_label === "High" ? "success" : s.confidence_label === "Medium" ? "warning" : "neutral"}>
                        {s.how === "union" ? "Union" : `${titleCase(s.how)} join`} · {s.confidence_label} ({(s.confidence * 100).toFixed(0)}%)
                      </Badge>
                      {s.recommended && <Badge tone="brand">Recommended</Badge>}
                    </div>
                    <p className="mt-1 text-xs text-ink-500">
                      {s.how === "union" ? "Matching schemas" : `Key: ${s.left_key} ↔ ${s.right_key}`}{s.overlap_pct !== undefined && s.how !== "union" ? ` · ${s.overlap_pct}% key overlap` : ""}
                    </p>
                    {(s.reasons || []).slice(0, 2).map((r: string, i: number) => (
                      <div key={i} className="mt-1 flex items-start gap-1.5 text-xs text-ink-600"><CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-emerald-600" /> {r}</div>
                    ))}
                    {(s.warnings || []).slice(0, 2).map((w: string, i: number) => (
                      <div key={i} className="mt-1 flex items-start gap-1.5 text-xs text-amber-700"><AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" /> {w}</div>
                    ))}
                    <button className="btn-secondary mt-2 px-2.5 py-1.5 text-xs" onClick={() => applySuggestion(s)}>
                      Use this setup
                    </button>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card>
            <div className="flex items-center gap-2 border-b border-ink-100 px-4 py-3">
              <Users className="h-4 w-4 text-brand-600" />
              <h2 className="section-title">Integration history</h2>
            </div>
            {histQ.isLoading ? (
              <PageLoader />
            ) : history.length === 0 ? (
              <div className="px-4 py-8 text-center text-sm text-ink-400">No integrations created yet.</div>
            ) : (
              <div className="divide-y divide-ink-100">
                {history.slice(0, 10).map((h: any) => (
                  <div key={h.id} className="flex flex-wrap items-center gap-2 px-4 py-2.5 text-sm">
                    <Database className="h-3.5 w-3.5 text-ink-400" />
                    <span className="font-medium text-ink-800">{h.name}</span>
                    <Badge>{h.how === "union" ? "Union" : `${titleCase(h.how)} join`}</Badge>
                    <span className="text-xs text-ink-400">
                      {h.left_dataset_name} {h.how === "union" ? "+" : `↔ ${h.right_dataset_name}`} {h.stats?.rows !== undefined ? `· ${h.stats.rows} rows` : ""} · {formatDate(h.created_at)}
                    </span>
                    {h.result_dataset_id && (
                      <Link to={`/app/datasets/${h.result_dataset_id}`} className="ml-auto text-xs font-semibold text-brand-600 hover:underline">Open result</Link>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      </div>

      <Modal open={!!preview} onClose={() => setPreview(null)} title={preview ? `Preview: ${preview.how === "union" ? "Union" : `${titleCase(preview.how)} join`} (${preview.result_rows?.toLocaleString()} rows)` : "Preview"} wide>
        {preview && (
          <div className="space-y-3">
            {(preview.warnings || []).map((w: string, i: number) => (
              <div key={i} className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {w}
              </div>
            ))}
            <div className="text-xs text-ink-500">
              {preview.left_dataset_name} {preview.how === "union" ? "merged with" : `joined with ${preview.right_dataset_name} on ${preview.left_key} ↔ ${preview.right_key}`}. Showing the first {preview.rows?.length || 0} of {preview.result_rows?.toLocaleString()} rows.
            </div>
            <div className="max-h-[55vh] overflow-auto rounded-lg border border-ink-200">
              <table className="table-base">
                <thead>
                  <tr>
                    {(preview.columns || []).map((c: string) => <th key={c}>{c}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {(preview.rows || []).map((row: any, i: number) => (
                    <tr key={i}>
                      {(preview.columns || []).map((c: string) => (
                        <td key={c} className="max-w-[200px] truncate font-mono text-xs">{row[c] === null || row[c] === undefined ? <span className="text-ink-300">null</span> : String(row[c])}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex justify-end gap-2">
              <button className="btn-secondary" onClick={() => setPreview(null)}>Close</button>
              <button className="btn-primary" onClick={create} disabled={creating}>
                {creating ? <Spinner /> : <GitMerge className="h-4 w-4" />} Create integrated dataset
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
