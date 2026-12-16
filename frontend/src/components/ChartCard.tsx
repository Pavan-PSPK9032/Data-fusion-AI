import {
  ResponsiveContainer,
  LineChart,
  Line,
  AreaChart,
  Area,
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ZAxis,
} from "recharts";
import type { ChartSpec, Kpi } from "../lib/types";
import { formatValue, formatNumber, formatCurrency } from "../lib/utils";

const COLORS = ["#3b62f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899", "#84cc16", "#f97316", "#64748b"];

function shortNumber(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1_000_000_000) return `${(v / 1_000_000_000).toFixed(1)}B`;
  if (abs >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (abs >= 1_000) return `${(v / 1_000).toFixed(1)}K`;
  return formatNumber(v, abs < 10 && !Number.isInteger(v) ? 2 : 0);
}

function tooltipFormatter(chart: ChartSpec) {
  return (value: any, name: any) => {
    const fmt = chart.format === "currency" ? "currency" : chart.format === "percent" ? "percent" : "number";
    return [formatValue(value, fmt, chart.currency), typeof name === "string" ? name : String(name)];
  };
}

export function KpiCard({ kpi }: { kpi: Kpi }) {
  const display =
    kpi.format === "currency"
      ? formatCurrency(kpi.value, kpi.currency)
      : kpi.format === "percent"
        ? `${formatNumber(kpi.value, 2)}%`
        : formatNumber(kpi.value, Number.isInteger(kpi.value) ? 0 : 2);
  return (
    <div className="card p-4" title={kpi.description}>
      <div className="text-xs font-medium text-ink-500">{kpi.label}</div>
      <div className="mt-1 truncate text-xl font-bold tracking-tight text-ink-900 sm:text-2xl">{display}</div>
      {kpi.description && <div className="mt-1 line-clamp-2 text-[11px] text-ink-400">{kpi.description}</div>}
    </div>
  );
}

function DataTable({ columns, rows, formatter }: { columns: { key: string; label: string; format?: string }[]; rows: any[]; formatter?: (v: any, col: any) => string }) {
  return (
    <div className="max-h-80 overflow-auto rounded-lg border border-ink-100">
      <table className="table-base">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="hover:bg-ink-50/60">
              {columns.map((c) => (
                <td key={c.key} className="tabular-nums">
                  {formatter ? formatter(r[c.key], c) : formatValue(r[c.key], c.format)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Heatmap({ spec }: { spec: ChartSpec }) {
  const columns: string[] = spec.data?.columns || [];
  const labels: string[] = spec.data?.labels || columns;
  const matrix: number[][] = spec.data?.matrix || [];
  if (!columns.length) return null;
  const cell = (v: number) => {
    if (v === null || v === undefined || Number.isNaN(v)) return "#f1f5f9";
    const intensity = Math.min(1, Math.abs(v));
    return v >= 0 ? `rgba(59,98,246,${0.08 + intensity * 0.82})` : `rgba(239,68,68,${0.08 + intensity * 0.82})`;
  };
  return (
    <div className="overflow-auto">
      <table className="text-xs">
        <thead>
          <tr>
            <th className="p-1.5"></th>
            {labels.map((l, i) => (
              <th key={i} className="max-w-[90px] truncate px-1.5 py-1 text-center font-medium text-ink-500" title={l}>
                {l}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {matrix.map((row, i) => (
            <tr key={i}>
              <td className="max-w-[110px] truncate pr-2 text-right font-medium text-ink-600" title={labels[i]}>
                {labels[i]}
              </td>
              {row.map((v, j) => (
                <td key={j} className="p-0.5">
                  <div
                    className="flex h-8 min-w-[46px] items-center justify-center rounded text-[11px] font-semibold tabular-nums"
                    style={{ background: cell(v), color: Math.abs(v) > 0.55 ? "white" : "#334155" }}
                    title={`${labels[i]} × ${labels[j]}: ${v}`}
                  >
                    {v === null || v === undefined ? "—" : Number(v).toFixed(2)}
                  </div>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function BoxPlot({ spec }: { spec: ChartSpec }) {
  // Simple custom SVG box plot rendered from {min,q1,median,q3,max,outliers} rows.
  const rows: any[] = spec.data || [];
  if (!rows.length) return null;
  const allVals = rows.flatMap((r) => [r.min, r.max, r.median]).filter((v) => typeof v === "number");
  const lo = Math.min(...allVals);
  const hi = Math.max(...allVals);
  const pad = (hi - lo) * 0.08 || 1;
  const min = lo - pad;
  const max = hi + pad;
  const width = 640;
  const height = 260;
  const left = 56;
  const right = 16;
  const top = 16;
  const bottom = 36;
  const plotW = width - left - right;
  const plotH = height - top - bottom;
  const y = (v: number) => top + plotH - ((v - min) / (max - min)) * plotH;
  const step = plotW / rows.length;
  const ticks = Array.from({ length: 5 }, (_, i) => min + ((max - min) * i) / 4);
  return (
    <div className="w-full overflow-x-auto">
      <svg viewBox={`0 0 ${width} ${height}`} className="h-64 w-full min-w-[420px]">
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={left} x2={width - right} y1={y(t)} y2={y(t)} stroke="#e2e8f0" />
            <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="10" fill="#64748b">
              {shortNumber(t)}
            </text>
          </g>
        ))}
        {rows.map((r, i) => {
          const cx = left + step * i + step / 2;
          const bw = Math.min(46, step * 0.5);
          const topY = y(r.q3);
          const bottomY = y(r.q1);
          const medY = y(r.median);
          return (
            <g key={i}>
              <line x1={cx} x2={cx} y1={y(r.max)} y2={y(r.min)} stroke="#64748b" strokeWidth="1.5" />
              <line x1={cx - bw / 3} x2={cx + bw / 3} y1={y(r.max)} y2={y(r.max)} stroke="#64748b" strokeWidth="1.5" />
              <line x1={cx - bw / 3} x2={cx + bw / 3} y1={y(r.min)} y2={y(r.min)} stroke="#64748b" strokeWidth="1.5" />
              <rect x={cx - bw / 2} y={topY} width={bw} height={Math.max(2, bottomY - topY)} fill="#dce7ff" stroke="#3b62f6" strokeWidth="1.5" rx="2" />
              <line x1={cx - bw / 2} x2={cx + bw / 2} y1={medY} y2={medY} stroke="#2745db" strokeWidth="2.5" />
              <text x={cx} y={height - 12} textAnchor="middle" fontSize="10" fill="#475569">
                {String(r.name).slice(0, 14)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function ChartView({ spec, height = 300 }: { spec: ChartSpec; height?: number }) {
  const data: any[] = Array.isArray(spec.data) ? spec.data : [];
  const series = spec.series || [{ key: spec.y_key || "value", label: spec.y_label || "Value" }];
  const xKey = spec.x_key || "name";
  const fmt = spec.format === "currency" ? "currency" : spec.format === "percent" ? "percent" : "number";

  if (spec.type === "heatmap") return <Heatmap spec={spec} />;
  if (spec.type === "box") return <BoxPlot spec={spec} />;
  if (spec.type === "table") {
    return <DataTable columns={spec.columns || []} rows={data} formatter={(v, c) => formatValue(v, c.format, c.format === "currency" ? spec.currency : null)} />;
  }
  if (spec.type === "pivot") {
    return <DataTable columns={spec.columns || []} rows={data} formatter={(v, c) => (c.key === "period" ? String(v ?? "") : formatValue(v, fmt, spec.currency))} />;
  }
  if (spec.type === "donut") {
    return (
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie data={data} dataKey="value" nameKey="name" innerRadius="52%" outerRadius="80%" paddingAngle={2} strokeWidth={1}>
              {data.map((_, i) => (
                <Cell key={i} fill={COLORS[i % COLORS.length]} />
              ))}
            </Pie>
            <Tooltip formatter={tooltipFormatter(spec)} />
            <Legend verticalAlign="bottom" iconType="circle" wrapperStyle={{ fontSize: 11 }} />
          </PieChart>
        </ResponsiveContainer>
      </div>
    );
  }
  if (spec.type === "histogram") {
    return (
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 26 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e8ecf3" />
            <XAxis dataKey={xKey} tick={{ fontSize: 10, fill: "#64748b" }} angle={-25} textAnchor="end" interval="preserveStartEnd" height={46} />
            <YAxis tick={{ fontSize: 10, fill: "#64748b" }} tickFormatter={shortNumber} width={42} />
            <Tooltip formatter={(v, n) => [formatNumber(Number(v)), String(n)]} />
            <Bar dataKey="count" name="Records" fill={COLORS[0]} radius={[3, 3, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    );
  }
  if (spec.type === "scatter") {
    return (
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 8, right: 16, left: 4, bottom: 18 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e8ecf3" />
            <XAxis type="number" dataKey="x" name={spec.x_label || "x"} tick={{ fontSize: 10, fill: "#64748b" }} tickFormatter={shortNumber} />
            <YAxis type="number" dataKey="y" name={spec.y_label || "y"} tick={{ fontSize: 10, fill: "#64748b" }} tickFormatter={shortNumber} width={48} />
            <ZAxis range={[18, 18]} />
            <Tooltip formatter={(v) => shortNumber(Number(v))} labelFormatter={() => ""} />
            <Scatter data={data} fill={COLORS[0]} fillOpacity={0.55} />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    );
  }
  if (spec.type === "hbar") {
    return (
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 20, left: 8, bottom: 4 }}>
            <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e8ecf3" />
            <XAxis type="number" tick={{ fontSize: 10, fill: "#64748b" }} tickFormatter={shortNumber} />
            <YAxis type="category" dataKey={xKey} width={120} tick={{ fontSize: 10, fill: "#475569" }} tickFormatter={(v) => String(v).slice(0, 18)} />
            <Tooltip formatter={tooltipFormatter(spec)} />
            <Bar dataKey={series[0]?.key || "value"} name={series[0]?.label || "Value"} fill={COLORS[0]} radius={[0, 3, 3, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    );
  }
  if (spec.type === "line" || spec.type === "area") {
    const ChartComp = spec.type === "line" ? LineChart : AreaChart;
    return (
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ChartComp data={data} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e8ecf3" />
            <XAxis dataKey={xKey} tick={{ fontSize: 10, fill: "#64748b" }} />
            <YAxis tick={{ fontSize: 10, fill: "#64748b" }} tickFormatter={shortNumber} width={48} />
            <Tooltip formatter={tooltipFormatter(spec)} />
            {series.length > 1 && <Legend iconType="circle" wrapperStyle={{ fontSize: 11 }} />}
            {series.map((s, i) =>
              spec.type === "line" ? (
                <Line key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={COLORS[i % COLORS.length]} strokeWidth={2.2} dot={data.length <= 14 ? { r: 2.5 } : false} activeDot={{ r: 4 }} connectNulls />
              ) : (
                <Area key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={COLORS[i % COLORS.length]} strokeWidth={2} fill={COLORS[i % COLORS.length]} fillOpacity={0.14} connectNulls />
              ),
            )}
          </ChartComp>
        </ResponsiveContainer>
      </div>
    );
  }
  // default: bar
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 12 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e8ecf3" />
          <XAxis dataKey={xKey} tick={{ fontSize: 10, fill: "#64748b" }} interval={0} angle={data.length > 8 ? -25 : 0} textAnchor={data.length > 8 ? "end" : "middle"} height={data.length > 8 ? 54 : 30} tickFormatter={(v) => String(v).slice(0, 14)} />
          <YAxis tick={{ fontSize: 10, fill: "#64748b" }} tickFormatter={shortNumber} width={48} />
          <Tooltip formatter={tooltipFormatter(spec)} />
          {series.map((s, i) => (
            <Bar key={s.key} dataKey={s.key} name={s.label} fill={COLORS[i % COLORS.length]} radius={[3, 3, 0, 0]} />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function ChartCard({ spec }: { spec: ChartSpec }) {
  return (
    <div className="card p-4">
      <div className="mb-2">
        <h3 className="text-sm font-semibold text-ink-900">{spec.title}</h3>
        {spec.subtitle && <p className="mt-0.5 text-xs text-ink-500">{spec.subtitle}</p>}
      </div>
      <ChartView spec={spec} />
    </div>
  );
}

export function KpiGrid({ kpis }: { kpis: Kpi[] }) {
  if (!kpis.length) return null;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      {kpis.map((k) => (
        <KpiCard key={k.key} kpi={k} />
      ))}
    </div>
  );
}
