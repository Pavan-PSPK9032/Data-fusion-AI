import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Lightbulb, RefreshCw, Sparkles, Quote, CheckCircle2 } from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import type { Insight } from "../lib/types";
import { PageHeader } from "../components/Layout";
import { DatasetSelect, NoDatasetHint, useDatasetParam } from "../components/DatasetSelect";
import { Badge, ErrorBox, PageLoader, Spinner } from "../components/ui";

const CATEGORY_STYLE: Record<string, { label: string; cls: string; icon: string }> = {
  summary: { label: "Summary", cls: "border-brand-200 bg-brand-50 text-brand-800", icon: "◆" },
  positive: { label: "Positive", cls: "border-emerald-200 bg-emerald-50 text-emerald-800", icon: "▲" },
  negative: { label: "Negative", cls: "border-red-200 bg-red-50 text-red-800", icon: "▼" },
  anomaly: { label: "Anomaly", cls: "border-amber-200 bg-amber-50 text-amber-800", icon: "!" },
  opportunity: { label: "Opportunity", cls: "border-violet-200 bg-violet-50 text-violet-800", icon: "★" },
  recommendation: { label: "Recommendation", cls: "border-cyan-200 bg-cyan-50 text-cyan-800", icon: "→" },
};

export default function Insights() {
  const [selected, setSelected] = useDatasetParam();
  const readyQ = useQuery({ queryKey: ["datasets", "ready"], queryFn: () => api.listDatasets({ status: "ready", page_size: 100 }) });
  const effective = selected || readyQ.data?.items?.[0]?.id || null;
  const [useLlm, setUseLlm] = useState(false);
  const [running, setRunning] = useState(false);
  const q = useQuery({ queryKey: ["insights", effective], queryFn: () => api.insights(effective!, false), enabled: !!effective });
  const [override, setOverride] = useState<any | null>(null);

  useEffect(() => {
    setOverride(null);
  }, [effective]);

  const generate = async (llm: boolean) => {
    if (!effective) return;
    setRunning(true);
    try {
      const res = await api.insights(effective, llm);
      setOverride(res);
      if (llm && res.ai?.used) toast.success("Insights rewritten with AI wording. Numbers are checked against the calculated values.");
      else if (llm && !res.ai?.used) toast.info(res.ai?.note || "AI provider is not configured. Deterministic insights are shown.");
      else toast.success("Insights generated.");
    } catch (err: any) {
      toast.error(err.message || "Could not generate insights.");
    } finally {
      setRunning(false);
    }
  };

  const data = override || q.data;
  const loading = q.isLoading || readyQ.isLoading;

  return (
    <div>
      <PageHeader
        title="Business Insights"
        description="Insights are calculated from your data and cite the numbers behind them. Optional AI wording only rephrases verified values."
        actions={
          <>
            <DatasetSelect value={effective} onChange={setSelected} />
            {effective && (
              <>
                <label className="flex items-center gap-1.5 text-xs text-ink-600">
                  <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} className="rounded border-ink-300" />
                  Use AI wording (optional)
                </label>
                <button className="btn-primary" onClick={() => generate(useLlm)} disabled={running}>
                  {running ? <Spinner /> : <Sparkles className="h-4 w-4" />} Generate insights
                </button>
              </>
            )}
          </>
        }
      />

      {!effective && !readyQ.isLoading ? (
        <NoDatasetHint />
      ) : loading ? (
        <PageLoader label="Analysing your dataset…" />
      ) : q.isError && !override ? (
        <ErrorBox message={(q.error as Error).message} onRetry={() => q.refetch()} />
      ) : data ? (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {(Object.entries(data.counts || {}) as [string, number][]).map(([k, v]) => (
              <Badge key={k} tone={k === "positive" ? "success" : k === "negative" ? "danger" : k === "anomaly" ? "warning" : "brand"}>
                {CATEGORY_STYLE[k]?.label || k}: {v}
              </Badge>
            ))}
            {data.ai?.used && <Badge tone="brand"><Sparkles className="h-3 w-3" /> AI wording · {data.ai.model || data.ai.provider || "provider"}</Badge>}
            {data.ai?.requested && !data.ai?.used && <Badge tone="neutral">AI not used{data.ai?.note ? `: ${data.ai.note}` : ""}</Badge>}
          </div>

          {data.insights.length === 0 ? (
            <div className="card flex flex-col items-center gap-2 p-10 text-center">
              <Lightbulb className="h-7 w-7 text-ink-300" />
              <p className="text-sm font-medium text-ink-700">No insights could be derived</p>
              <p className="text-xs text-ink-500">The dataset may not contain measures, dates, categories or segments that support an insight.</p>
            </div>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {data.insights.map((ins: Insight) => {
                const style = CATEGORY_STYLE[ins.category] || CATEGORY_STYLE.summary;
                return (
                  <div key={ins.id} className={`rounded-xl border p-4 ${style.cls}`}>
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wide">
                        <span>{style.icon}</span> {style.label}
                      </div>
                      {ins.confidence !== undefined && <span className="rounded-full bg-white/60 px-2 py-0.5 text-[10px] font-medium">Confidence {Math.round((ins.confidence || 0) * (ins.confidence <= 1 ? 100 : 1))}%</span>}
                    </div>
                    <h3 className="mt-2 text-sm font-bold text-ink-900">{ins.title}</h3>
                    <p className="mt-1 text-sm leading-relaxed text-ink-700">{ins.body}</p>
                    {(ins.evidence || []).length > 0 && (
                      <div className="mt-3 rounded-lg bg-white/60 p-2.5">
                        <div className="mb-1 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-ink-500">
                          <Quote className="h-3 w-3" /> Evidence
                        </div>
                        <ul className="space-y-1">
                          {ins.evidence.map((ev: any, i: number) => (
                            <li key={i} className="flex items-start gap-1.5 text-xs text-ink-600">
                              <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-emerald-600" />
                              <span>{typeof ev === "string" ? ev : ev.text || ev.label || ev.description || ev.metric || JSON.stringify(ev)}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          <div className="card p-4 text-xs text-ink-500">
            Generated at {new Date(data.generated_at).toLocaleString()}. Insights are derived only from the cleaned dataset and confirmed business meanings. Unconfirmed ambiguous columns are excluded from business metrics. Always review findings before making decisions.
          </div>
        </div>
      ) : null}
    </div>
  );
}
