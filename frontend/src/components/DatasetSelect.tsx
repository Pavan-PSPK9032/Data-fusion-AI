import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Database } from "lucide-react";
import { api } from "../lib/api";
import type { Dataset } from "../lib/types";
import { formatNumber } from "../lib/utils";

export function useReadyDatasets() {
  return useQuery({
    queryKey: ["datasets", "ready"],
    queryFn: () => api.listDatasets({ status: "ready", page_size: 100, sort: "updated_at", order: "desc" }),
  });
}

export function DatasetSelect({ value, onChange, allowAll }: { value: string | null; onChange: (id: string | null) => void; allowAll?: boolean }) {
  const { data, isLoading } = useReadyDatasets();
  const datasets = data?.items || [];
  return (
    <div className="flex items-center gap-2">
      <Database className="h-4 w-4 text-ink-400" />
      <select
        className="input max-w-xs py-1.5 text-sm"
        value={value || ""}
        onChange={(e) => onChange(e.target.value || null)}
        disabled={isLoading}
      >
        {allowAll && <option value="">All ready datasets</option>}
        {!allowAll && <option value="">Select a ready dataset…</option>}
        {datasets.map((d: Dataset) => (
          <option key={d.id} value={d.id}>
            {d.name} · {formatNumber(d.row_count)} rows
          </option>
        ))}
      </select>
    </div>
  );
}

export function useDatasetParam() {
  const [params, setParams] = useSearchParams();
  const selected = params.get("dataset");
  const setSelected = (id: string | null) => {
    const next = new URLSearchParams(params);
    if (id) next.set("dataset", id);
    else next.delete("dataset");
    setParams(next, { replace: true });
  };
  return [selected, setSelected] as const;
}

export function NoDatasetHint({ children }: { children?: React.ReactNode }) {
  return (
    <div className="card flex flex-col items-center justify-center gap-2 p-10 text-center">
      <Database className="h-8 w-8 text-ink-300" />
      <p className="text-sm font-medium text-ink-700">Choose a ready dataset to continue</p>
      <p className="max-w-md text-sm text-ink-500">{children || "Upload a file on the Upload & ETL page. After processing finishes, the dataset appears in this list."}</p>
    </div>
  );
}
