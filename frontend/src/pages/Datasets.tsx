import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Database, Search, Trash2, UploadCloud, ArrowUpDown, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import type { Dataset } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { Card, ConfirmDialog, EmptyState, ErrorBox, GradeBadge, PageLoader, ScoreBar, Spinner, StatusBadge } from "../components/ui";
import { formatBytes, formatNumber, timeAgo } from "../lib/utils";

export default function Datasets() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [status, setStatus] = useState("");
  const [format, setFormat] = useState("");
  const [sort, setSort] = useState("created_at");
  const [order, setOrder] = useState<"asc" | "desc">("desc");
  const [toDelete, setToDelete] = useState<Dataset | null>(null);
  const [deleting, setDeleting] = useState(false);

  const query = useQuery({
    queryKey: ["datasets", "list", { page, search, status, format, sort, order }],
    queryFn: () => api.listDatasets({ page, page_size: 15, search, status, format, sort, order }),
    refetchInterval: (q) => {
      const items = (q.state.data as any)?.items || [];
      return items.some((d: Dataset) => d.status === "queued" || d.status === "processing") ? 2500 : false;
    },
  });

  const doDelete = async () => {
    if (!toDelete) return;
    setDeleting(true);
    try {
      await api.deleteDataset(toDelete.id);
      toast.success(`Deleted “${toDelete.name}”.`);
      setToDelete(null);
      queryClient.invalidateQueries({ queryKey: ["datasets"] });
    } catch (err: any) {
      toast.error(err.message || "Delete failed.");
    } finally {
      setDeleting(false);
    }
  };

  const toggleSort = (col: string) => {
    if (sort === col) setOrder(order === "desc" ? "asc" : "desc");
    else {
      setSort(col);
      setOrder("desc");
    }
    setPage(1);
  };

  const SortBtn = ({ col, children }: { col: string; children: React.ReactNode }) => (
    <button className="inline-flex items-center gap-1 hover:text-ink-800" onClick={() => toggleSort(col)}>
      {children}
      <ArrowUpDown className={`h-3 w-3 ${sort === col ? "text-brand-600" : "text-ink-300"}`} />
    </button>
  );

  return (
    <div>
      <PageHeader
        title="Datasets"
        description="All of your uploaded and integrated datasets. Open a dataset to explore rows, check quality, confirm column meanings and run analyses."
        actions={
          <Link to="/app/upload" className="btn-primary">
            <UploadCloud className="h-4 w-4" /> Upload data
          </Link>
        }
      />

      <Card className="mb-4 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <form
            className="flex min-w-[220px] flex-1 items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              setSearch(searchInput.trim());
              setPage(1);
            }}
          >
            <div className="relative flex-1">
              <Search className="absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" />
              <input className="input pl-8" placeholder="Search by name or filename…" value={searchInput} onChange={(e) => setSearchInput(e.target.value)} />
            </div>
            <button type="submit" className="btn-secondary">
              Search
            </button>
          </form>
          <select
            className="input w-auto"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            <option value="ready">Ready</option>
            <option value="queued">Queued</option>
            <option value="processing">Processing</option>
            <option value="failed">Failed</option>
            <option value="cancelled">Cancelled</option>
          </select>
          <select
            className="input w-auto"
            value={format}
            onChange={(e) => {
              setFormat(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All formats</option>
            {["csv", "tsv", "json", "jsonl", "xml", "html", "txt", "xlsx", "xls", "xlsb", "ods", "pdf", "docx", "parquet", "avro", "orc", "sql", "sqlite", "png", "jpg", "tiff", "gif"].map((f) => (
              <option key={f} value={f}>
                {f.toUpperCase()}
              </option>
            ))}
          </select>
          <button className="btn-ghost" onClick={() => query.refetch()} aria-label="Refresh">
            <RefreshCw className={`h-4 w-4 ${query.isFetching ? "animate-spin" : ""}`} />
          </button>
        </div>
      </Card>

      <Card>
        {query.isLoading ? (
          <PageLoader />
        ) : query.isError ? (
          <div className="p-4">
            <ErrorBox message={(query.error as Error).message} onRetry={() => query.refetch()} />
          </div>
        ) : !query.data?.items.length ? (
          <EmptyState
            icon={<Database className="h-5 w-5" />}
            title="No datasets found"
            description={search || status || format ? "Try a different search or filter." : "Upload a file to create your first dataset."}
            action={
              <Link to="/app/upload" className="btn-primary">
                <UploadCloud className="h-4 w-4" /> Upload data
              </Link>
            }
          />
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="table-base">
                <thead>
                  <tr>
                    <th>
                      <SortBtn col="name">Dataset</SortBtn>
                    </th>
                    <th>Format</th>
                    <th>Status</th>
                    <th className="text-right">
                      <SortBtn col="row_count">Rows</SortBtn>
                    </th>
                    <th className="text-right">Columns</th>
                    <th className="w-36">Quality</th>
                    <th>
                      <SortBtn col="size_bytes">Size</SortBtn>
                    </th>
                    <th>
                      <SortBtn col="created_at">Created</SortBtn>
                    </th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((d) => (
                    <tr key={d.id} className="cursor-pointer hover:bg-ink-50/60" onClick={() => navigate(`/app/datasets/${d.id}`)}>
                      <td>
                        <div className="font-medium text-ink-900">{d.name}</div>
                        <div className="text-xs text-ink-400">{d.original_filename}</div>
                      </td>
                      <td>
                        <span className="rounded bg-ink-100 px-1.5 py-0.5 text-[11px] font-semibold uppercase text-ink-600">{d.format}</span>
                      </td>
                      <td>
                        <StatusBadge status={d.status} />
                        {d.latest_job?.progress !== undefined && (d.status === "processing" || d.status === "queued") && (
                          <div className="mt-1 text-[11px] text-ink-400">{d.latest_job.progress}%</div>
                        )}
                      </td>
                      <td className="text-right tabular-nums">{formatNumber(d.row_count)}</td>
                      <td className="text-right tabular-nums">{d.column_count}</td>
                      <td>
                        <div className="flex items-center gap-2">
                          <ScoreBar value={d.quality_score} className="w-20" />
                          <GradeBadge grade={d.quality_grade} />
                        </div>
                      </td>
                      <td className="tabular-nums">{formatBytes(d.size_bytes)}</td>
                      <td className="whitespace-nowrap text-xs text-ink-500">{timeAgo(d.created_at)}</td>
                      <td>
                        <button
                          className="rounded-lg p-1.5 text-ink-400 hover:bg-red-50 hover:text-red-600"
                          onClick={(e) => {
                            e.stopPropagation();
                            setToDelete(d);
                          }}
                          aria-label="Delete dataset"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ink-100 px-4 py-3 text-xs text-ink-500">
              <span>
                Showing {(query.data.page - 1) * query.data.page_size + 1}–{Math.min(query.data.page * query.data.page_size, query.data.total)} of {query.data.total}
              </span>
              <div className="flex items-center gap-2">
                <button className="btn-secondary px-2.5 py-1.5 text-xs" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                  Previous
                </button>
                <span>
                  Page {query.data.page} of {query.data.pages}
                </span>
                <button className="btn-secondary px-2.5 py-1.5 text-xs" disabled={page >= query.data.pages} onClick={() => setPage((p) => p + 1)}>
                  Next
                </button>
              </div>
            </div>
          </>
        )}
      </Card>

      <ConfirmDialog
        open={!!toDelete}
        title="Delete dataset?"
        message={`“${toDelete?.name || ""}” and its stored files, reports and saved analyses will be permanently deleted. This cannot be undone.`}
        onCancel={() => setToDelete(null)}
        onConfirm={doDelete}
        busy={deleting}
      />
    </div>
  );
}
