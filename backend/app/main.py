"""DataFusion AI — FastAPI application entry point."""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import admin, analytics, auth, datasets
from app.background_jobs.queue import job_queue
from app.core.config import PROJECT_DIR, settings
from app.core.database import SessionLocal, init_db
from app.core.security import hash_password
from app.etl.extractors.factory import supported_formats
from app.models import AuditLog, ErrorLog, User

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("datafusion")

APP_VERSION = "1.0.0"
FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"

RATE_LOCK = threading.Lock()
RATE_BUCKETS: dict[str, deque] = defaultdict(deque)
WINDOW_SECONDS = 60.0


def seed_admin() -> None:
    """Create the administrator account from environment variables when configured."""
    if not settings.admin_email or not settings.admin_password:
        return
    db = SessionLocal()
    try:
        email = settings.admin_email.strip().lower()
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            user = User(
                email=email,
                full_name=settings.admin_name or "Platform Admin",
                organization="DataFusion AI",
                password_hash=hash_password(settings.admin_password),
                role="admin",
                is_active=True,
            )
            db.add(user)
            db.commit()
            logger.info("Administrator account created for %s", email)
        elif user.role != "admin":
            user.role = "admin"
            user.is_active = True
            db.commit()
            logger.info("Existing account %s promoted to administrator from environment configuration.", email)
    except Exception:
        db.rollback()
        logger.exception("Administrator seeding failed.")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_admin()
    recovered = job_queue.recover_pending_jobs()
    if recovered:
        logger.info("Re-submitted %d queued ETL job(s) after startup.", recovered)
    if settings.environment.lower() == "production" and settings.secret_key == "change-me-in-production-use-a-long-random-string":
        logger.warning("SECRET_KEY is still the development default. Set a long random SECRET_KEY in production.")
    yield
    job_queue.shutdown()


app = FastAPI(
    title="DataFusion AI API",
    version=APP_VERSION,
    description=(
        "Universal automated ETL, multi-format data processing and intelligent business analytics. "
        "Upload CSV, Excel, JSON, XML, PDF, DOCX, HTML, Parquet, Avro, ORC, SQL, SQLite or scanned images. "
        "The ETL engine detects the format, extracts, cleans, profiles, loads to Parquet and generates analytics, charts, insights, forecasts and reports. "
        "Authenticate with `/api/auth/login` (or the Authorize button; username is your email)."
    ),
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
    openapi_tags=[
        {"name": "Authentication", "description": "Registration, login, profile and password."},
        {"name": "Datasets and ETL", "description": "Inspection, upload, datasets, rows, quality, schema confirmation and jobs."},
        {"name": "Analytics, Reports and Integrations", "description": "Automated analytics, visualizations, insights, forecasts, reports, history and multi-file integration."},
        {"name": "Administration", "description": "Platform monitoring and user management. Does not expose private dataset contents."},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def rate_limit_audit_and_headers(request: Request, call_next):
    path = request.url.path
    is_api = path.startswith("/api")
    now = time.time()
    limit = settings.login_rate_limit_per_minute if path in ("/api/auth/login", "/api/auth/token") else settings.rate_limit_per_minute
    remaining = None
    rate_headers = {}
    if is_api and request.method != "OPTIONS" and path not in ("/api/health", "/api/openapi.json", "/api/docs", "/api/redoc"):
        bucket_key = f"{_client_ip(request)}:{'login' if path in ('/api/auth/login', '/api/auth/token') else 'api'}"
        with RATE_LOCK:
            bucket = RATE_BUCKETS[bucket_key]
            while bucket and bucket[0] <= now - WINDOW_SECONDS:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(WINDOW_SECONDS - (now - bucket[0])) + 1)
                return JSONResponse(
                    status_code=429,
                    content={"detail": f"Too many requests. The limit is {limit} requests per minute. Try again in {retry_after} seconds."},
                    headers={"Retry-After": str(retry_after), "X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": "0"},
                )
            bucket.append(now)
            remaining = max(0, limit - len(bucket))
            # Keep memory bounded when many client addresses are seen.
            if len(RATE_BUCKETS) > 5000:
                for key in [k for k, q in RATE_BUCKETS.items() if not q or q[-1] <= now - WINDOW_SECONDS][:1000]:
                    RATE_BUCKETS.pop(key, None)
        rate_headers = {"X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": str(remaining)}

    start = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["X-Process-Time-Ms"] = f"{duration_ms:.1f}"
    for key, value in rate_headers.items():
        response.headers[key] = value

    if is_api and request.method != "OPTIONS" and path not in ("/api/health", "/api/openapi.json", "/api/docs", "/api/redoc"):
        try:
            route = request.scope.get("route")
            template = getattr(route, "path", path)
            db = SessionLocal()
            try:
                db.add(
                    AuditLog(
                        user_id=getattr(request.state, "user_id", None),
                        action=f"{request.method} {template}",
                        resource=template,
                        resource_id=None,
                        details_json={"query_keys": sorted(list(request.query_params.keys()))[:10]},
                        ip_address=_client_ip(request),
                        path=path,
                        status_code=response.status_code,
                        duration_ms=round(duration_ms, 2),
                    )
                )
                db.commit()
            finally:
                db.close()
        except Exception:
            logger.exception("Could not write API audit log entry.")
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(_request: Request, exc: StarletteHTTPException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=getattr(exc, "headers", None))


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    try:
        db = SessionLocal()
        try:
            db.add(ErrorLog(user_id=getattr(request.state, "user_id", None), source="api", message=str(exc) or exc.__class__.__name__, details_json={"path": request.url.path, "method": request.method}))
            db.commit()
        finally:
            db.close()
    except Exception:
        logger.exception("Could not persist error log entry.")
    return JSONResponse(status_code=500, content={"detail": "An unexpected server error occurred. The error was logged. Please try again or contact an administrator."})


app.include_router(auth.router)
app.include_router(datasets.router)
app.include_router(analytics.router)
app.include_router(admin.router)


@app.get("/api/health", tags=["System"], summary="Health check and public capabilities")
def health():
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": APP_VERSION,
        "ai_configured": bool(settings.openai_api_key),
        "supported_formats": supported_formats(),
        "max_upload_mb": settings.max_upload_mb,
        "storage_backend": settings.storage_backend,
        "environment": settings.environment,
    }


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_frontend(full_path: str):
    if full_path.startswith("api/") or full_path == "api":
        raise HTTPException(status_code=404, detail="API endpoint not found.")
    index_file = FRONTEND_DIST / "index.html"
    if not index_file.exists():
        return JSONResponse(
            status_code=200,
            content={"message": "DataFusion AI API is running. The frontend has not been built yet. Run 'npm install && npm run build' in the frontend folder, or use the Vite dev server on port 5173.", "docs": "/api/docs"},
        )
    if full_path:
        candidate = (FRONTEND_DIST / full_path).resolve()
        dist_resolved = FRONTEND_DIST.resolve()
        if dist_resolved in candidate.parents and candidate.is_file():
            return FileResponse(str(candidate))
    return FileResponse(str(index_file))
