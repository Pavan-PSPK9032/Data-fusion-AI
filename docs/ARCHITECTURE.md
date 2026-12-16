# Architecture

## Overview

DataFusion AI is a single FastAPI application with a React single-page frontend. The backend serves both the REST API (`/api/*`) and the built frontend (`frontend/dist`). Background ETL work runs in an in-process thread pool backed by the `etl_jobs` table, so no external queue is required.

```
Browser (React SPA)
   │  /api/* (JSON, JWT bearer)
   ▼
FastAPI app (middleware: CORS, rate limit, security headers, audit log)
   ├── Auth router        register, login, token, profile, password
   ├── Datasets router    inspect, upload, datasets, rows, quality, profile, schema, jobs
   ├── Analytics router   analytics, visualizations, insights, forecast, history, reports, integrations
   └── Admin router       overview, users, jobs, errors, api usage, config
        │
        ├── Job queue (worker threads) ──► ETL pipeline
        │       extract ─► raw Parquet parts ─► transform ─► staged Parquet ─► load (DuckDB) ─► profile ─► publish
        │
        ├── Storage (local disk or S3-compatible via app/storage.py)
        ├── Database (SQLite by default, PostgreSQL optional)
        └── Analytics / Visualization / Insights / Forecasting / Reporting engines
```

## ETL pipeline

1. **Upload / inspect** (`POST /api/files/inspect`, `POST /api/datasets/upload`)
   - The upload is streamed to a temporary file with a size limit and SHA-256 hash.
   - `app/etl/detect.py` detects the format from binary signatures and content. The extension is only a hint.
   - Spreadsheets list non-empty worksheets. PDFs count tables. JSON/XML/SQL/SQLite list candidate tables.
   - Duplicate content (same SHA-256) for the same user is rejected while an existing dataset is queued, processing or ready.
   - The original file is kept at `uploads/{user}/{dataset}/original/{filename}`.

2. **Extract** (`app/etl/extractors/`)
   - Each extractor writes raw Parquet parts under `artifacts/{user}/{dataset}/raw_parts/`.
   - Large delimited files and Parquet/Avro are processed in chunks (`CSV_CHUNK_ROWS`).
   - Nested JSON/XML/HTML structures are flattened. Document formats extract tables, with text fallback for PDFs without tables and OCR for images.
   - Source options: worksheet name, table index (PDF/DOCX/HTML) or table name (JSON/XML/SQL/SQLite).

3. **Transform** (`app/etl/transformers/`)
   - Type inference (integer, float, boolean, datetime, string) and business-meaning inference (role + semantic type) from column names, values and patterns.
   - Cleaning: currency and number normalisation (including European `1.299,00`), date parsing, whitespace trimming, invalid value handling.
   - Exact duplicate rows are removed (per chunk and globally).
   - Generic columns such as `amount`, `total`, `transaction_value` are marked **ambiguous** and excluded from business metrics until confirmed.
   - Cleaning decisions are recorded in a transformation log and schema metadata.

4. **Load**
   - DuckDB merges staged parts into the cleaned dataset at `artifacts/{user}/{dataset}/data.parquet`.

5. **Profile**
   - DuckDB computes per-column stats (count, missing, unique, min/max, mean/median, quantiles, top values).
   - The quality score is a weighted sum: 35% completeness, 25% validity, 20% uniqueness, 20% consistency, with issues and notes.

6. **Publish**
   - Dataset status becomes `ready`. Preview rows, schema, quality report and extraction metadata are stored.

## Analytics and insights

- `app/analytics/engine.py` produces one bundle: descriptive statistics, business metrics, outliers and correlations.
- Business metrics are produced only from reliable columns with their confirmed role and semantic type. Profit is derived only when revenue and cost are compatible (no mixed currencies).
- Visualizations (`app/visualization/engine.py`) pick KPI cards and chart types from the data shape.
- Insights (`app/analytics/insights.py`) are deterministic and cite their evidence. The optional LLM path rephrases text only; numeric tokens are checked against the calculated values before use.
- Forecasting (`app/analytics/forecasting/engine.py`) aggregates monthly and evaluates linear and Random Forest models on a holdout, selects the lowest RMSE, and reports metrics and widening intervals. It returns `available: false` with a reason when the dataset lacks a date column or enough periods.

## Reports

`app/reporting/generator.py` builds one report payload and renders PDF (ReportLab + matplotlib chart images), XLSX (pandas/openpyxl), CSV and JSON. Report files are stored under `artifacts/{user}/reports/`.

## Data model

Tables in `app/models.py`:

- `users` — account, role (`user`/`admin`), active flag, hashed password
- `datasets` — owner, name, format, size, SHA-256, status, storage keys, schema/quality/preview JSON, extraction options and metadata
- `etl_jobs` — status, stage, progress, counters, duration, error, logs
- `integrations` — join/union definition, result dataset, stats
- `analyses` — saved history entry per dataset and kind (analytics, visualizations, insights, forecast)
- `reports` — title, format, storage path, size
- `audit_logs` — request and action audit trail
- `error_logs` — application and ETL errors for administrators

## Storage layout

```
DATA_DIR/
  datafusion.db                         default SQLite database
  uploads/{user_id}/{dataset_id}/original/{filename}
  artifacts/{user_id}/{dataset_id}/raw_parts/*.parquet
  artifacts/{user_id}/{dataset_id}/staged/*.parquet
  artifacts/{user_id}/{dataset_id}/data.parquet
  artifacts/{user_id}/reports/{report_id}.{ext}
  tmp/                                  temporary uploads and report render files
```

With `STORAGE_BACKEND=s3`, the same logical keys are stored in the configured bucket through `app/storage.py`.

## Security model

- Passwords are hashed with PBKDF2-HMAC-SHA256 and a per-password salt.
- Authentication uses JWT bearer tokens (HS256) with expiry.
- Every dataset, job, report, analysis and integration query is scoped to the authenticated user ID.
- Uploads are validated by content, size and duplicate hash before processing. File names are sanitised.
- Rate limits apply per client address (global API and stricter login limit).
- Responses include security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`).
- Admin endpoints expose platform and account metadata only; they do not return private dataset contents, rows or report files.
- Audit log entries record API requests and key actions.
