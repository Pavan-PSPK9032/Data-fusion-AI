# Setup guide

## Prerequisites

- Python 3.10+ (developed and tested with Python 3.12)
- Node.js 18+ and npm (developed with Node 24 / npm 11)
- Optional: Tesseract OCR for image uploads
- Optional: Docker and Docker Compose for container deployment

## Backend setup

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Git Bash on Windows: source .venv/Scripts/activate
source .venv/bin/activate
pip install -r requirements-dev.txt
```

`requirements.txt` holds runtime packages. `requirements-dev.txt` adds pytest and the `.xls` fixture writer. `requirements-optional.txt` holds PostgreSQL, S3, Redis/Celery, PySpark and PyMongo drivers for optional deployments.

### Environment file

Copy `.env.example` to `.env` in the project root (or `backend/.env`). The backend reads both locations.

For local development you can keep the defaults. To get an administrator account, set:

```
ADMIN_EMAIL=admin@example.com
ADMIN_PASSWORD=a-strong-password
```

The administrator is created (or promoted) on startup.

### Run the API

```bash
cd backend
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- Health check: `GET http://127.0.0.1:8000/api/health`
- Swagger UI: `http://127.0.0.1:8000/api/docs` (use the Authorize button; username is your email)

### Run the tests

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests -q     # Windows
.venv/bin/python -m pytest tests -q             # Linux/macOS
```

Tests use a temporary data directory and raised rate limits so they do not touch development data.

## Frontend setup

```bash
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173`. API calls to `/api` are proxied to `http://127.0.0.1:8000`.

Other commands:

- `npm run typecheck` — TypeScript check
- `npm run build` — production build into `frontend/dist`
- `npm run preview` — serve the production build on port 4173 (also proxies `/api`)

When `frontend/dist` exists, the FastAPI app serves the UI directly at `http://127.0.0.1:8000`, so you can use a single server.

## OCR setup (optional)

Install the Tesseract executable:

- **Windows:** install the UB-Mannheim Tesseract build and add its folder to `PATH`
- **macOS:** `brew install tesseract`
- **Debian/Ubuntu:** `sudo apt-get install tesseract-ocr tesseract-ocr-eng`

The Python wrapper (`pytesseract`) is already in `requirements.txt`. If Tesseract is missing, image uploads return a clear message and all other formats keep working.

## Optional: PostgreSQL

1. `pip install -r requirements-optional.txt`
2. Set `DATABASE_URL=postgresql+psycopg://user:password@host:5432/datafusion`
3. Start the app. Tables are created on startup.

## Optional: S3-compatible storage

1. `pip install -r requirements-optional.txt` (installs `boto3`)
2. Set `STORAGE_BACKEND=s3`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, and `S3_ENDPOINT_URL` / `S3_REGION` as needed

## Optional: AI wording for insights

Set `OPENAI_API_KEY` (and optionally `OPENAI_BASE_URL`, `OPENAI_MODEL`). Without it, insights are generated deterministically and the UI shows that AI wording was not used. With it, the model only rephrases verified insights; numbers are checked against the calculated values.

## Sample data

Use the files in `sample_data/` to try every format. Regenerate them with:

```bash
python sample_data/generate_samples.py
```

## Troubleshooting

| Problem | Solution |
| --- | --- |
| Port 8000 in use | Start uvicorn with another `--port` and update the Vite proxy target in `frontend/vite.config.ts` |
| Login returns 429 | Login rate limit reached; wait a minute or raise `LOGIN_RATE_LIMIT_PER_MINUTE` |
| Upload returns 413 | File exceeds `MAX_UPLOAD_MB`; raise the limit or split the file |
| Image upload says OCR is unavailable | Install Tesseract and make sure it is on `PATH` |
| `.xls` or `.xlsb` file fails clearly | Ensure the binary is a real Excel workbook; content detection uses the file signature |
| Duplicate upload returns 409 | The same content already exists for your user; delete the old dataset or upload a different file |
| Windows file-lock errors in tests | Stop running dev servers before running tests; tests use temporary directories |
