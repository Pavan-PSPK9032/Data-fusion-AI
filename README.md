# DataFusion AI

Universal automated ETL, multi-format data extraction and business analytics platform.

Upload a file. DataFusion AI detects the real format from its content, extracts the data, cleans and de-duplicates it, profiles every column, computes a transparent quality score, then builds dashboards, analytics, evidence-based insights, forecasts and reports automatically.

- **Backend:** Python 3.12, FastAPI, SQLAlchemy, DuckDB, Pandas, PyArrow
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, Recharts, React Query
- **Default storage:** local disk + SQLite (optional S3-compatible storage and PostgreSQL)

---

## Features

| Area | What it does |
| --- | --- |
| Universal ETL | Content-based format detection (extension is only a hint), streaming extraction into raw Parquet parts, cleaning, de-duplication, type/semantic inference, profiling, Parquet loading |
| Formats | CSV, TSV, JSON, JSONL, XML, XLSX, XLS, XLSB, ODS, PDF, DOCX, TXT, HTML, Parquet, Avro, ORC, SQL dumps, SQLite, image OCR (PNG/JPG/TIFF/GIF) |
| Data quality | Weighted score (35% completeness, 25% validity, 20% uniqueness, 20% consistency), per-column gaps, issue list, full transformation log |
| Schema confirmation | Generic columns such as `amount` or `total` are flagged ambiguous and excluded from business metrics until confirmed or changed |
| Analytics | Descriptive statistics, KPIs, time series, growth, category/product/customer/region breakdowns, customer segments, outliers, correlations |
| Visualizations | Auto-selected KPI cards and charts (line, area, bar, horizontal bar, donut, histogram, box, scatter, heatmap, pivot, table) |
| Insights | Deterministic, evidence-based insights. Optional OpenAI-compatible wording that never changes calculated numbers |
| Forecasting | Monthly linear and Random Forest models, holdout metrics, model chosen by lowest holdout RMSE, widening intervals |
| Reports | PDF (with chart images), Excel, CSV and JSON |
| Integrations | Suggested joins/unions based on matching columns and values, preview with fan-out warnings, saved integrated dataset |
| Security | PBKDF2 password hashing, JWT auth, per-user isolation, rate limiting, upload size and content validation, audit log, admin monitoring without private dataset contents |
| Admin | Platform overview, user management, all jobs, API usage, error log, non-secret configuration |

---

## Quick start (local)

Requirements: Python 3.10+ (tested with 3.12), Node.js 18+ (tested with 24), npm.

### 1. Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements-dev.txt
```

Optional environment file: copy `.env.example` from the project root to `.env` and edit it. For local work the defaults are fine; set `ADMIN_EMAIL` and `ADMIN_PASSWORD` to seed an administrator.

Run the API (port 8000):

```bash
cd backend
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- Swagger UI: `http://127.0.0.1:8000/api/docs`
- Health: `http://127.0.0.1:8000/api/health`

### 2. Frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173`. The Vite dev server proxies `/api` to `http://127.0.0.1:8000`.

### 3. Production-style single server

Build the frontend into `frontend/dist`. FastAPI then serves the SPA and the API from one port:

```bash
cd frontend && npm install && npm run build
cd ../backend && uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`.

### 4. Image OCR (optional)

Image files need the Tesseract binary on the server, for example:

- Windows: install the UB-Mannheim Tesseract build and add it to `PATH`
- Debian/Ubuntu: `sudo apt-get install tesseract-ocr tesseract-ocr-eng`

When Tesseract is missing, image uploads fail with a clear message; all other formats still work.

### 5. Sample data

`sample_data/` contains ready test files: `sales_clean.csv`, `messy_sales.csv`, `large_orders_15k.csv`, `customers.json`, `inventory.xlsx/.xls/.ods`, `monthly_report.pdf`, `employees.docx`, `feedback.xml`, `website_visits.html`, `products.parquet`, `products.orc`, `events.avro`, `invoices.sql`, `shipments.sqlite`, `daily_notes.txt`, `expenses.csv`.

Regenerate them with `python sample_data/generate_samples.py`.

---

## Docker

Docker configs are included in `backend/Dockerfile` and `docker-compose.yml`. Docker was not available on the build machine, so these files were not executed during development.

```bash
cp .env.example .env          # set SECRET_KEY and admin credentials
docker compose up -d --build
```

Open `http://localhost:8000`.

The container image builds the frontend, installs Tesseract, runs the API as a non-root user and stores data in the `datafusion_data` volume (`/data`).

Optional PostgreSQL profile:

```bash
docker compose --profile postgres up -d --build
```

Then set `DATABASE_URL=postgresql+psycopg://datafusion:datafusion@db:5432/datafusion` for the `app` service and install `backend/requirements-optional.txt` in the image (or add `psycopg[binary]` to the pip install line in the Dockerfile).

---

## Configuration

All settings are environment variables (see `.env.example`). Key values:

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | development value | JWT signing key. **Change in production.** |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | empty | Seeds an administrator at startup when both are set |
| `DATABASE_URL` | SQLite in `DATA_DIR` | Use PostgreSQL with `postgresql+psycopg://...` |
| `DATA_DIR` | `backend/data` | Uploads, artifacts, temporary files and the default SQLite file |
| `MAX_UPLOAD_MB` | `512` | Upload size limit |
| `CSV_CHUNK_ROWS` | `50000` | Streaming chunk size for large files |
| `MAX_ANALYSIS_ROWS` | `1000000` | Row sample limit for analytics (reported when active) |
| `WORKER_THREADS` | `2` | In-process ETL worker threads |
| `JOB_TIMEOUT_SECONDS` | `1800` | Per-job timeout |
| `RATE_LIMIT_PER_MINUTE` | `240` | API requests per minute per client |
| `LOGIN_RATE_LIMIT_PER_MINUTE` | `20` | Login attempts per minute per client |
| `STORAGE_BACKEND` | `local` | `local` or `s3` (requires `boto3` and S3 settings) |
| `OPENAI_API_KEY` | empty | Optional AI wording for insights; platform works without it |

---

## Tests

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests -q          # Windows
.venv/bin/python -m pytest tests -q                  # Linux/macOS
```

The test suite covers the ETL pipeline on every sample format, quality scoring, ambiguous column confirmation, analytics, visualizations, forecasting, reports, integrations, API flows, authentication, isolation, rate limits and admin monitoring.

Frontend type check and build:

```bash
cd frontend
npm run typecheck
npm run build
```

---

## Project structure

```
backend/
  app/
    api/            FastAPI routers (auth, datasets, analytics, admin)
    analytics/      statistics, business metrics, anomalies, forecasting, insights
    background_jobs/ in-process job queue
    core/           config, database, security, dependencies, errors
    etl/            detect, extractors, transformers, loaders, profiling, pipeline
    integrations/   join/union suggestion, preview and execution
    reporting/      PDF, XLSX, CSV, JSON report renderers
    visualization/  automatic chart selection
    main.py         app entry, middleware, SPA serving
  tests/            pytest suite and fixtures
  scripts/
  requirements*.txt
frontend/
  src/
    components/     UI primitives, layout, chart renderer, dataset selector
    context/        authentication state
    lib/            API client, types, formatting helpers
    pages/          Landing, Login, Register, Overview, Upload, Datasets, DatasetDetail,
                    Jobs, Integrations, Visualizations, Analytics, Insights, Forecast,
                    Reports, History, Settings, Admin
sample_data/        sample datasets in every supported format
docs/               architecture, setup and deployment notes
```

---

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — components, data flow, storage layout, quality score, security model
- [docs/SETUP.md](docs/SETUP.md) — detailed local setup, optional services, troubleshooting
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — production checklist, Docker, PostgreSQL, S3, scaling and limits

## Known limitations

- Processing runs in an in-process thread pool. For multi-node scale, see `docs/DEPLOYMENT.md`.
- Currency conversion is not performed; mixed currencies are never combined automatically in profit calculations.
- XLSB extraction is implemented with `pyxlsb` but has no automated fixture test (no sample writer available).
- Image OCR depends on the external Tesseract binary.
- The optional AI wording path needs an OpenAI-compatible API key and was not tested against a live provider on the build machine.
