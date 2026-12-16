# Deployment guide

## Production checklist

1. **Set a strong `SECRET_KEY`** — for example `python -c "import secrets; print(secrets.token_urlsafe(48))"`. The default is for development only.
2. **Set `ENVIRONMENT=production`** and **`DEBUG=false`**.
3. **Set `ADMIN_EMAIL` and a strong `ADMIN_PASSWORD`** to seed the first administrator. Remove `ADMIN_PASSWORD` from the environment after the account exists if you prefer.
4. **Choose storage** — mount a persistent volume for `DATA_DIR` or configure S3-compatible storage.
5. **Choose the database** — SQLite is fine for small single-node use; use PostgreSQL for production concurrency (`DATABASE_URL=postgresql+psycopg://...`, install `requirements-optional.txt`).
6. **Configure `CORS_ORIGINS`** to your real frontend origin(s) if the frontend runs on a different host.
7. **Terminate TLS** at a reverse proxy (Nginx, Caddy, a cloud load balancer) and forward to port 8000.
8. **Back up** the database and `DATA_DIR` (or S3 bucket).

## Docker Compose

`docker-compose.yml` builds one application image that contains the API, the built frontend and Tesseract. Data is stored in the `datafusion_data` volume at `/data`.

```bash
cp .env.example .env    # edit SECRET_KEY, ADMIN_EMAIL, ADMIN_PASSWORD
docker compose up -d --build
docker compose logs -f app
```

Open `http://localhost:8000`.

Notes:

- The bundled PostgreSQL service is behind the `postgres` profile. Start it with `docker compose --profile postgres up -d --build`, add `psycopg[binary]` to the pip install step in `backend/Dockerfile` (or build with `requirements-optional.txt`), and set `DATABASE_URL` for the `app` service.
- The compose file includes suggested CPU and memory limits (2 CPUs, 4 GB). Adjust to your workload and server.
- Docker was not available on the development machine, so the Docker files were written but not run there. Check the first `docker compose up --build` on a Docker host.

## Manual deployment (single server)

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# Frontend
cd ../frontend && npm ci && npm run build
# Run API + UI on one port
cd ../backend
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Put Nginx or Caddy in front for HTTPS. Example Nginx location:

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    client_max_body_size 512M;
    proxy_read_timeout 300s;
}
```

Keep `client_max_body_size` at or above `MAX_UPLOAD_MB`.

## Resource sizing

| Resource | Guidance |
| --- | --- |
| Upload size | `MAX_UPLOAD_MB` caps a single file. Nginx `client_max_body_size` must match or exceed it. |
| Large files | Extraction is chunked (`CSV_CHUNK_ROWS`, default 50,000). Peak memory depends on widest row and pandas/Arrow copies. 4 GB is a reasonable starting point for files in the hundreds of MB. |
| Analysis | `MAX_ANALYSIS_ROWS` (default 1,000,000) caps the rows loaded for dashboards and reports. When a dataset is larger, the UI and report state that results use the sample. |
| Workers | `WORKER_THREADS` (default 2) controls concurrent ETL jobs. Raise it only if CPU and memory allow. |
| Job timeout | `JOB_TIMEOUT_SECONDS` (default 1800). |
| Rate limits | `RATE_LIMIT_PER_MINUTE` (default 240) and `LOGIN_RATE_LIMIT_PER_MINUTE` (default 20) per client address. |

## Scaling notes

The default job queue is in-process and recovered on startup from queued jobs in the database. Run **one** API process per data volume when using the in-process queue, so jobs are not processed twice and rate limits stay consistent. For multi-node deployments:

- Move the job queue to a shared broker (for example Redis + Celery; `requirements-optional.txt` includes the drivers) and run the same pipeline function in workers.
- Use PostgreSQL for shared state and S3-compatible storage for shared files.
- Keep DuckDB work per job; each job reads and writes its own dataset files.

These are extension paths; the shipped deployment is single-node.

## Monitoring and operations

- `GET /api/health` returns status, version, storage backend, AI configuration and supported formats.
- Admin panel → overview shows user, dataset, job, storage, API usage, error counts and disk usage.
- Audit log entries are stored in `audit_logs`; application and ETL errors in `error_logs`.
- Logs are written to standard output (`docker compose logs` or the process manager log).

## Backups and upgrades

- Back up the SQLite/PostgreSQL database and the `DATA_DIR` volume (or S3 bucket) together.
- To upgrade: deploy the new code, rebuild the frontend, and restart. Tables are created on startup when missing.
