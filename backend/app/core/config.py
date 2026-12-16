from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Runtime configuration. Every value can be set with an environment variable."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "DataFusion AI"
    environment: str = "development"
    debug: bool = False

    data_dir: Path = BACKEND_DIR / "data"
    database_url: str = ""
    secret_key: str = "change-me-in-production-use-a-long-random-string"
    access_token_expire_minutes: int = 60 * 24 * 7
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"

    max_upload_mb: int = 512
    csv_chunk_rows: int = 50_000
    max_analysis_rows: int = 1_000_000
    max_forecast_horizon: int = 24
    min_forecast_periods: int = 8
    preview_rows: int = 50
    analysis_preview_rows: int = 100
    worker_threads: int = 2
    job_timeout_seconds: int = 1800
    rate_limit_per_minute: int = 240
    login_rate_limit_per_minute: int = 20

    admin_email: str = ""
    admin_password: str = ""
    admin_name: str = "Platform Admin"

    # Storage: local (default) or s3 (S3-compatible object storage)
    storage_backend: str = "local"
    s3_endpoint_url: str = ""
    s3_bucket: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_region: str = "us-east-1"

    # Optional AI provider (OpenAI-compatible). The platform works without it.
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    ai_timeout_seconds: int = 25

    @property
    def upload_dir(self) -> Path:
        return Path(self.data_dir) / "uploads"

    @property
    def artifact_dir(self) -> Path:
        return Path(self.data_dir) / "artifacts"

    @property
    def tmp_dir(self) -> Path:
        return Path(self.data_dir) / "tmp"

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(Path(self.data_dir) / 'datafusion.db').as_posix()}"

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def ensure_dirs(self) -> None:
        for folder in (self.data_dir, self.upload_dir, self.artifact_dir, self.tmp_dir):
            Path(folder).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
