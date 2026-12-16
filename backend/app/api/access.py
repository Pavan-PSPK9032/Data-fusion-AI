from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import Dataset, ETLJob, Report, User


def get_owned_dataset(db: Session, user: User, dataset_id: str) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.user_id != user.id:
        # Do not reveal whether another user's dataset exists.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found.")
    return dataset


def require_ready(dataset: Dataset) -> None:
    if dataset.status != "ready" or not dataset.parquet_path:
        message = dataset.error or f"The dataset is '{dataset.status}'. Wait for processing to finish."
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"The dataset is not ready for analysis. {message}")


def get_owned_job(db: Session, user: User, job_id: str) -> ETLJob:
    job = db.get(ETLJob, job_id)
    if job is None or job.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return job


def get_owned_report(db: Session, user: User, report_id: str) -> Report:
    report = db.get(Report, report_id)
    if report is None or report.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    return report
