import { Link } from "react-router-dom";
import {
  Sparkles,
  UploadCloud,
  ShieldCheck,
  BarChart3,
  Lightbulb,
  TrendingUp,
  FileText,
  GitMerge,
  CheckCircle2,
  ArrowRight,
  Database,
  Cpu,
  Layers,
} from "lucide-react";

const FEATURES = [
  {
    icon: UploadCloud,
    title: "Upload any format",
    text: "CSV, Excel, JSON, XML, PDF, Word, HTML, Parquet, Avro, ORC, SQL dumps, SQLite and scanned images.",
  },
  {
    icon: Cpu,
    title: "Universal ETL engine",
    text: "Content-based format detection, cleaning, de-duplication, type and meaning inference, with a transparent quality score.",
  },
  {
    icon: BarChart3,
    title: "Automatic visualizations",
    text: "KPI cards and the right charts are chosen from the shape of your data. No manual chart setup.",
  },
  {
    icon: Lightbulb,
    title: "Evidence-based insights",
    text: "Every insight cites the calculated numbers behind it. Works without an external AI provider.",
  },
  {
    icon: TrendingUp,
    title: "Forecasting",
    text: "Monthly forecasts with holdout accuracy metrics and confidence bands. The model is selected by measured error.",
  },
  {
    icon: FileText,
    title: "Reports & history",
    text: "Export PDF, Excel, CSV or JSON reports. Saved analyses stay in your history for later review.",
  },
  {
    icon: GitMerge,
    title: "Join and merge datasets",
    text: "The engine suggests joins and unions between your datasets by matching identifiers and columns.",
  },
  {
    icon: ShieldCheck,
    title: "Private by design",
    text: "Each user's data is isolated. Administrators see usage metadata, not private dataset contents.",
  },
];

const STEPS = [
  { n: "01", title: "Upload", text: "Drop a file. The engine inspects it, detects the real format and asks which sheet or table to use when there is a choice." },
  { n: "02", title: "Process", text: "The ETL pipeline extracts raw data, cleans it, removes duplicates, profiles every column and loads a ready-to-query Parquet file." },
  { n: "03", title: "Analyse", text: "Open ready dashboards, analytics, insights and forecasts. Generate a report when you need to share results." },
];

export default function Landing() {
  return (
    <div className="min-h-screen bg-white">
      <header className="sticky top-0 z-20 border-b border-ink-100 bg-white/85 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-700 text-white">
              <Sparkles className="h-5 w-5" />
            </div>
            <span className="text-lg font-bold tracking-tight text-ink-900">DataFusion AI</span>
          </div>
          <div className="flex items-center gap-2">
            <a href="/api/docs" target="_blank" rel="noreferrer" className="btn-ghost hidden text-sm sm:inline-flex">
              API Docs
            </a>
            <Link to="/login" className="btn-ghost text-sm">
              Log in
            </Link>
            <Link to="/register" className="btn-primary text-sm">
              Get started <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        </div>
      </header>

      <section className="relative overflow-hidden">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_top,rgba(59,98,246,0.12),transparent_55%)]" />
        <div className="relative mx-auto max-w-6xl px-4 pb-20 pt-16 text-center sm:px-6 sm:pt-24">
          <div className="mx-auto mb-5 inline-flex items-center gap-2 rounded-full border border-brand-200 bg-brand-50 px-3 py-1 text-xs font-medium text-brand-700">
            <Sparkles className="h-3.5 w-3.5" /> Universal automated ETL & analytics
          </div>
          <h1 className="mx-auto max-w-3xl text-4xl font-extrabold leading-tight tracking-tight text-ink-950 sm:text-5xl">
            From messy file to <span className="text-brand-600">clear decisions</span> in one upload
          </h1>
          <p className="mx-auto mt-5 max-w-2xl text-base text-ink-500 sm:text-lg">
            DataFusion AI detects the real format of your file, extracts and cleans the data, scores quality, then builds dashboards, insights, forecasts and reports automatically.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <Link to="/register" className="btn-primary px-5 py-2.5 text-base">
              Create free account <ArrowRight className="h-4 w-4" />
            </Link>
            <Link to="/login" className="btn-secondary px-5 py-2.5 text-base">
              Sign in
            </Link>
          </div>
          <div className="mt-12 flex flex-wrap items-center justify-center gap-x-6 gap-y-2 text-xs text-ink-500">
            {["No manual column mapping", "Raw data always kept", "Transparent quality score", "Works without an AI key"].map((t) => (
              <span key={t} className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="h-4 w-4 text-emerald-500" /> {t}
              </span>
            ))}
          </div>
        </div>
      </section>

      <section className="border-y border-ink-100 bg-ink-50/60 py-16">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <h2 className="text-center text-2xl font-bold tracking-tight text-ink-900">Everything after the upload is automatic</h2>
          <p className="mx-auto mt-2 max-w-2xl text-center text-sm text-ink-500">One pipeline covers extraction, cleaning, analysis and reporting.</p>
          <div className="mt-10 grid gap-6 md:grid-cols-3">
            {STEPS.map((s) => (
              <div key={s.n} className="card p-6">
                <div className="text-xs font-bold tracking-widest text-brand-600">{s.n}</div>
                <h3 className="mt-2 text-lg font-semibold text-ink-900">{s.title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-ink-500">{s.text}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="py-16">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="flex items-center justify-center gap-2 text-sm font-semibold text-brand-700">
            <Layers className="h-4 w-4" /> Platform capabilities
          </div>
          <h2 className="mt-2 text-center text-2xl font-bold tracking-tight text-ink-900">Built for real, messy data</h2>
          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map((f) => (
              <div key={f.title} className="card p-5">
                <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
                  <f.icon className="h-4.5 w-4.5" />
                </div>
                <h3 className="text-sm font-semibold text-ink-900">{f.title}</h3>
                <p className="mt-1 text-xs leading-relaxed text-ink-500">{f.text}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="border-t border-ink-100 bg-ink-950 py-16 text-white">
        <div className="mx-auto flex max-w-6xl flex-col items-center gap-6 px-4 text-center sm:px-6">
          <Database className="h-8 w-8 text-brand-400" />
          <h2 className="max-w-2xl text-2xl font-bold tracking-tight">Ready to see what your data says?</h2>
          <p className="max-w-xl text-sm text-ink-300">Create an account and upload your first file. You get a quality report, dashboard, insights and a ready report.</p>
          <Link to="/register" className="btn-primary px-5 py-2.5 text-base">
            Start now <ArrowRight className="h-4 w-4" />
          </Link>
          <p className="text-xs text-ink-500">© {new Date().getFullYear()} DataFusion AI</p>
        </div>
      </section>
    </div>
  );
}
