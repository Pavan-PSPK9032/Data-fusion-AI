from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
SAMPLE_DIR = ROOT / "sample_data"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="datafusion_test_"))
os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATA_DIR": str(TEST_DATA_DIR),
        "DATABASE_URL": f"sqlite:///{(TEST_DATA_DIR / 'test.db').as_posix()}",
        "SECRET_KEY": "test-secret-key-that-is-long-enough-for-tests-only-0123456789",
        "MAX_UPLOAD_MB": "2",
        "CSV_CHUNK_ROWS": "1000",
        "MAX_ANALYSIS_ROWS": "50000",
        "WORKER_THREADS": "2",
        "RATE_LIMIT_PER_MINUTE": "5000",
        "LOGIN_RATE_LIMIT_PER_MINUTE": "500",
        "ADMIN_EMAIL": "admin@example.com",
        "ADMIN_PASSWORD": "AdminPass123!",
        "OPENAI_API_KEY": "",
        "STORAGE_BACKEND": "local",
    }
)

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def sample_dir() -> Path:
    return SAMPLE_DIR


def make_email(prefix: str = "user") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}@example.com"


def register_user(client: TestClient, prefix: str = "user", full_name: str = "Test User") -> dict:
    email = make_email(prefix)
    password = "Password123!"
    response = client.post("/api/auth/register", json={"email": email, "password": password, "full_name": full_name, "organization": "Test Co"})
    assert response.status_code == 201, response.text
    data = response.json()
    return {"email": email, "password": password, "token": data["access_token"], "user": data["user"], "headers": {"Authorization": f"Bearer {data['access_token']}"}}


def login(client: TestClient, email: str, password: str) -> dict:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    data = response.json()
    return {"token": data["access_token"], "user": data["user"], "headers": {"Authorization": f"Bearer {data['access_token']}"}}


def wait_for_job(client: TestClient, headers: dict, job_id: str, timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        response = client.get(f"/api/jobs/{job_id}", headers=headers)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in ("completed", "failed", "cancelled"):
            time.sleep(0.05)  # let the worker close its files before tests delete or re-read them
            return last
        time.sleep(0.12)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s. Last state: {last}")


def upload_bytes(client: TestClient, headers: dict, filename: str, content: bytes, data: dict | None = None, wait: bool = True, timeout: float = 90.0) -> dict:
    form = dict(data or {})
    files = {"file": (filename, content, "application/octet-stream")}
    response = client.post("/api/datasets/upload", headers=headers, files=files, data=form)
    if response.status_code != 202:
        return {"response": response}
    payload = response.json()
    if not wait:
        return {"response": response, **payload}
    job = wait_for_job(client, headers, payload["job"]["id"], timeout=timeout)
    dataset = client.get(f"/api/datasets/{payload['dataset']['id']}", headers=headers)
    assert dataset.status_code == 200, dataset.text
    return {"response": response, "job": job, "dataset": dataset.json()}


def upload_sample(client: TestClient, headers: dict, filename: str, wait: bool = True, data: dict | None = None, timeout: float = 90.0) -> dict:
    content = (SAMPLE_DIR / filename).read_bytes()
    return upload_bytes(client, headers, filename, content, data=data, wait=wait, timeout=timeout)


def upload_and_require_ready(client: TestClient, headers: dict, filename: str, data: dict | None = None, timeout: float = 90.0) -> dict:
    result = upload_sample(client, headers, filename, data=data, timeout=timeout)
    assert "job" in result, result.get("response").text if result.get("response") is not None else result
    assert result["job"]["status"] == "completed", result["job"].get("error")
    assert result["dataset"]["status"] == "ready"
    return result


def run_pipeline_bytes(name: str, content: bytes, options: dict | None = None, fmt: str | None = None) -> tuple[object, dict]:
    """Run the ETL pipeline directly against stored bytes (bypasses the HTTP queue)."""
    from app.etl.detect import detect_format
    from app.etl.pipeline import run_pipeline
    from app.storage import storage

    temp_dir = Path(tempfile.mkdtemp(prefix="df_direct_"))
    path = temp_dir / name
    path.write_bytes(content)
    detection = detect_format(path, name)
    use_fmt = fmt or detection.format
    uid = uuid.uuid4().hex
    key = f"uploads/etl-tests/{uid}/original/{name}"
    storage.save_bytes(key, content)
    result = run_pipeline(
        dataset_id=f"ds-{uid}",
        user_id="etl-tests",
        storage_key=key,
        fmt=use_fmt,
        options=options or {},
        progress=lambda **_kwargs: None,
        check_cancel=lambda: None,
        job_id=uid,
    )
    shutil.rmtree(temp_dir, ignore_errors=True)
    return detection, result
