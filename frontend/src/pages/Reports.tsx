import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Download, Trash2, FileSpreadsheet, FileJson, FileType } from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import type { ReportItem } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { DatasetSelect, useDatasetParam } from "../components/DatasetSelect";
import { Card, ConfirmDialog, EmptyState, ErrorBox, PageLoader, Spinner } from "../components/ui";
import { formatBytes, formatDate } from "../lib/utils";

const FORMATS = [
  { key: "pdf", label: "PDF", desc: "Formatted report with charts", icon: FileType },
  { key: "xlsx", label: "Excel", desc: "Workbook with data sheets", icon: FileSpreadsheet },
  { key: "csv", label: "CSV", desc: "Key metrics table", icon: FileText },
  { key: "json", label: "JSON", desc: "Full structured results", icon: FileJson },
];
const FORMAT_ICON: Record<string, any> = { pdf: FileType, xlsx: FileSpreadsheet, csv: FileText, json: FileJson };

export default function Reports() {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useDatasetParam();
  const readyQ = useQuery({ queryKey: ["datasets", "ready"], queryFn: () => api.listDatasets({ status: "ready", page_size: 100 }) });
  const effective = selected || readyQ.data?.items?.[0]?.id || null;
  const [format, setFormat] = useState("pdf");
  const [title, setTitle] = useState("");
  const [creating, setCreating] = useState(false);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<ReportItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  const reportsQ = useQuery({ queryKey: ["reports"], queryFn: () => api.listReports({ page_size: 50 }) });

  const generate = async () => {
    if (!effective) {
      toast.error("Choose a ready dataset first.");
      return;
    }
    setCreating(true);
    try {
      const rep = await api.createReport(effective, { format, title: title.trim() || undefined });
      toast.success(`Report generated: ${rep.title}`);
      setTitle("");
      queryClient.invalidateQueries({ queryKey: ["reports"] });
    } catch (err: any) {
      toast.error(err.message || "Report generation failed.");
    } finally {
      setCreating(false);
    }
  };

  const download = async (r: ReportItem) => {
    setDownloading(r.id);
    try {
      const safe = r.title.replace(/[^A-Za-z0-9._-]+/g, "_").slice(0, 80) || "report";
      await api.downloadReport(r.id, `${safe}.${r.format}`);
    } catch (err: any) {
      toast.error(err.message || "Download failed.");
    } finally {
      setDownloading(null);
    }
  };

  const doDelete = async () => {
    if (!toDelete) return;
    setDeleting(true);
    try {
      await api.deleteReport(toDelete.id);
      toast.success("Report deleted.");
      setToDelete(null);
      queryClient.invalidateQueries({ queryKey: ["reports"] });
    } catch (err: any) {
      toast.error(err.message || "Delete failed.");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div>
      <PageHeader title="Reports" description="Generate and download shareable reports. Reports include the dataset summary, quality, business metrics, insights and forecast (when available)." />

      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="p-4">
          <h2 className="section-title mb-3">Generate a report</h2>
          <div className="space-y-3">
            <div>
              <span className="label">Dataset</span>
              <DatasetSelect value={effective} onChange={setSelected} />
            </div>
            <div>
              <span className="label">Format</span>
              <div className="grid grid-cols-2 gap-2">
                {FORMATS.map((f) => (
                  <button
                    key={f.key}
                    onClick={() => setFormat(f.key)}
                    className={`flex items-start gap-2 rounded-lg border p-2.5 text-left transition-colors ${format === f.key ? "border-brand-500 bg-brand-50" : "border-ink-200 hover:bg-ink-50"}`}
                  >
                    <f.icon className={`mt-0.5 h-4 w-4 ${format === f.key ? "text-brand-600" : "text-ink-400"}`} />
                    <div>
                      <div className="text-xs font-semibold text-ink-800">{f.label}</div>
                      <div className="text-[10px] text-ink-400">{f.desc}</div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
            <label className="block">
              <span className="label">Report title (optional)</span>
              <input className="input" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} placeholder="Default: dataset name — Business Analysis Report" />
            </label>
            <button className="btn-primary w-full" onClick={generate} disabled={creating || !effective}>
              {creating ? <Spinner /> : <FileText className="h-4 w-4" />} {creating ? "Generating… (may take a few seconds)" : "Generate report"}
            </button>
            <p className="text-[11px] text-ink-400">The report is generated from the cleaned dataset with confirmed meanings. Ambiguous unconfirmed columns are excluded.</p>
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <div className="border-b border-ink-100 px-4 py-3">
            <h2 className="section-title">Generated reports</h2>
          </div>
          {reportsQ.isLoading ? (
            <PageLoader />
          ) : reportsQ.isError ? (
            <div className="p-4"><ErrorBox message={(reportsQ.error as Error).message} onRetry={() => reportsQ.refetch()} /></div>
          ) : !reportsQ.data?.items.length ? (
            <EmptyState icon={<FileText className="h-5 w-5" />} title="No reports yet" description="Pick a dataset and format on the left to generate your first report." />
          ) : (
            <div className="divide-y divide-ink-100">
              {reportsQ.data.items.map((r) => {
                const Icon = FORMAT_ICON[r.format] || FileText;
                return (
                  <div key={r.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-ink-100 text-ink-600">
                      <Icon className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-sm font-semibold text-ink-900">{r.title}</div>
                      <div className="text-xs text-ink-400">
                        {r.dataset_name} · <span className="uppercase">{r.format}</span> · {formatBytes(r.size_bytes)} · {formatDate(r.created_at)}
                      </div>
                    </div>
                    <button className="btn-secondary px-2.5 py-1.5 text-xs" onClick={() => download(r)} disabled={downloading === r.id}>
                      {downloading === r.id ? <Spinner /> : <Download className="h-3.5 w-3.5" />} Download
                    </button>
                    <button className="rounded-lg p-1.5 text-ink-400 hover:bg-red-50 hover:text-red-600" onClick={() => setToDelete(r)} aria-label="Delete report">
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </Card>
      </div>

      <ConfirmDialog
        open={!!toDelete}
        title="Delete report?"
        message={`“${toDelete?.title || ""}” will be permanently deleted.`}
        onCancel={() => setToDelete(null)}
        onConfirm={doDelete}
        busy={deleting}
      />
    </div>
  );
}
