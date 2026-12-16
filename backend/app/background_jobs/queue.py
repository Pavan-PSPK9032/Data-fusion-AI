"""In-process background job queue for ETL workloads.

The queue uses a bounded thread pool and a database-backed job table. For multi-node
deployments, replace this module with a Celery/Redis worker that calls the same
`run_pipeline` function.
"""
from __future__ import annotations

import gc
import logging
import threading
import time
import traceback
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.errors import JobCancelled
from app.etl.pipeline import run_pipeline
from app.models import Dataset, ETLJob, ErrorLog

logger = logging.getLogger("datafusion.jobs")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class JobQueue:
    def __init__(self) -> None:
        self._executor: ThreadPoolExecutor | None = None
        self._lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._futures: dict[str, Future] = {}

    def _ensure_executor(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=max(1, settings.worker_threads), thread_name_prefix="etl-worker")
        return self._executor

    def submit(self, job_id: str, dataset_id: str, user_id: str) -> None:
        with self._lock:
            if job_id in self._cancel_events:
                return
            event = threading.Event()
            self._cancel_events[job_id] = event
            executor = self._ensure_executor()
            future = executor.submit(self._run, job_id, dataset_id, user_id, event)
            self._futures[job_id] = future
            future.add_done_callback(lambda _f, jid=job_id: self._cleanup(jid))

    def _cleanup(self, job_id: str) -> None:
        with self._lock:
            self._cancel_events.pop(job_id, None)
            self._futures.pop(job_id, None)

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            event = self._cancel_events.get(job_id)
            if event is not None:
                event.set()
                return True
            return False

    def is_queued_or_running(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._cancel_events

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for future in self._futures.values() if not future.done())

    def wait(self, job_id: str, timeout: float = 60.0) -> bool:
        """Wait for a job to finish. Used by tests and scripts."""
        with self._lock:
            future = self._futures.get(job_id)
        if future is None:
            return True
        try:
            future.result(timeout=timeout)
            return True
        except Exception:
            return False

    def shutdown(self) -> None:
        with self._lock:
            executor = self._executor
            self._executor = None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=False)

    def _run(self, job_id: str, dataset_id: str, user_id: str, event: threading.Event) -> None:
        db = SessionLocal()
        started_perf = time.perf_counter()
        try:
            job = db.get(ETLJob, job_id)
            dataset = db.get(Dataset, dataset_id)
            if job is None or dataset is None:
                logger.warning("Job %s skipped: dataset record no longer exists.", job_id)
                return
            if job.status in ("completed", "failed", "cancelled"):
                return
            started_at = _utcnow()
            job.started_at = started_at
            job.finished_at = None
            job.error = None
            deadline = started_perf + settings.job_timeout_seconds

            def check_cancel() -> None:
                if event.is_set():
                    raise JobCancelled("The job was cancelled by the user.")
                if time.perf_counter() > deadline:
                    raise JobCancelled(f"The job exceeded the {settings.job_timeout_seconds} second time limit. Split the file or raise JOB_TIMEOUT_SECONDS.")

            def progress(*, stage: str, progress: int, message: str | None = None, **fields) -> None:
                check_cancel()
                job.stage = stage
                job.progress = max(0, min(100, int(progress)))
                for key, value in fields.items():
                    if hasattr(job, key) and value is not None:
                        setattr(job, key, value)
                if message:
                    logs = list(job.logs_json or [])
                    logs.append({"step": stage, "detail": message, "at": _utcnow().isoformat()})
                    job.logs_json = logs[-100:]
                db.commit()

            if event.is_set():
                check_cancel()
            job.status = "running"
            job.stage = "starting"
            job.progress = 2
            job.started_at = started_at
            dataset.status = "processing"
            dataset.error = None
            db.commit()

            options = dict(dataset.extraction_options or {})
            if dataset.source != "upload":
                raise JobCancelled("Only uploaded files can be processed by the ETL pipeline.")
            result = run_pipeline(
                dataset_id=dataset.id,
                user_id=user_id,
                storage_key=dataset.storage_key,
                fmt=dataset.format,
                options=options,
                progress=progress,
                check_cancel=check_cancel,
                job_id=job_id,
            )

            finished_at = _utcnow()
            job.status = "completed"
            job.stage = "completed"
            job.progress = 100
            job.rows_extracted = int(result["rows_extracted"])
            job.rows_loaded = int(result["rows_loaded"])
            job.invalid_records = int(result["invalid_records"])
            job.duplicate_records = int(result["duplicate_records"])
            job.duration_ms = int(result["duration_ms"])
            job.finished_at = finished_at
            job.error = None
            job.logs_json = (result.get("logs", []) + result.get("transform_log", []))[-200:]

            dataset.status = "ready"
            dataset.error = None
            dataset.row_count = int(result["rows_loaded"])
            dataset.column_count = len(result["schema"]["columns"])
            dataset.schema_json = result["schema"]
            dataset.quality_json = result["quality"]
            dataset.preview_json = result["preview"]
            dataset.parquet_path = result["parquet_key"]
            dataset.raw_parquet_dir = result["raw_parquet_key"]
            dataset.document_text = result.get("document_text") or ""
            dataset.extraction_meta = {**result.get("extraction_meta", {}), "limitations": result.get("limitations", [])}
            dataset.updated_at = finished_at
            db.commit()
            logger.info("Job %s completed: %s rows loaded.", job_id, result["rows_loaded"])
        except JobCancelled as exc:
            db.rollback()
            try:
                job = db.get(ETLJob, job_id)
                dataset = db.get(Dataset, dataset_id)
                finished_at = _utcnow()
                if job is not None and job.status not in ("completed",):
                    job.status = "cancelled"
                    job.stage = "cancelled"
                    job.error = str(exc)
                    job.finished_at = finished_at
                    job.duration_ms = int((time.perf_counter() - started_perf) * 1000)
                    job.logs_json = list(job.logs_json or []) + [{"step": "cancelled", "detail": str(exc), "at": finished_at.isoformat()}]
                if dataset is not None and dataset.status == "processing":
                    dataset.status = "cancelled"
                    dataset.error = str(exc)
                db.commit()
            except Exception:
                db.rollback()
                logger.exception("Could not persist cancellation for job %s", job_id)
        except Exception as exc:  # noqa: BLE001 - all failures must be reported to the job record
            message = str(exc) or exc.__class__.__name__
            tb_text = traceback.format_exc()
            # Log the text only. Retaining a live exception traceback can keep file handles open on Windows.
            logger.error("Job %s failed: %s", job_id, message)
            if settings.debug:
                logger.error("Traceback for job %s:\n%s", job_id, tb_text)
            db.rollback()
            try:
                job = db.get(ETLJob, job_id)
                dataset = db.get(Dataset, dataset_id)
                finished_at = _utcnow()
                if job is not None:
                    job.status = "failed"
                    job.stage = "failed"
                    job.error = message
                    job.finished_at = finished_at
                    job.duration_ms = int((time.perf_counter() - started_perf) * 1000)
                    job.progress = min(99, int(job.progress or 0))
                    job.logs_json = list(job.logs_json or []) + [{"step": "failed", "detail": message, "at": finished_at.isoformat()}]
                if dataset is not None:
                    dataset.status = "failed"
                    dataset.error = message
                    dataset.updated_at = finished_at
                db.add(ErrorLog(user_id=user_id, source="etl", message=message, details_json={"job_id": job_id, "dataset_id": dataset_id, "traceback": tb_text[-4000:] if settings.debug else ""}))
                db.commit()
            except Exception:
                db.rollback()
                logger.exception("Could not persist failure for job %s", job_id)
        finally:
            db.close()
            gc.collect()

    def recover_pending_jobs(self) -> int:
        """Re-submit queued jobs and mark interrupted running jobs as failed on startup."""
        db = SessionLocal()
        try:
            running = db.query(ETLJob).filter(ETLJob.status == "running").all()
            for job in running:
                job.status = "failed"
                job.stage = "interrupted"
                job.error = "The server restarted while this job was running. Use Retry to process the dataset again."
                job.finished_at = _utcnow()
                dataset = db.get(Dataset, job.dataset_id)
                if dataset is not None and dataset.status == "processing":
                    dataset.status = "failed"
                    dataset.error = job.error
            db.commit()
            queued = db.query(ETLJob).filter(ETLJob.status == "queued").all()
            count = 0
            for job in queued:
                self.submit(job.id, job.dataset_id, job.user_id)
                count += 1
            return count
        finally:
            db.close()


job_queue = JobQueue()
