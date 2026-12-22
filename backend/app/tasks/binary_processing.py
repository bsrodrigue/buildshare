import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update

from app.database import SessionLocal
from app.infrastructure.storage import get_storage_backend
from app.ingestion.application import BINARY_PROCESSING
from app.ingestion.process import process
from app.libs.reliability import RetryableError, transient
from app.models.task_job import TaskJob
from app.tasks.celery_app import celery_app
from libs.android import AndroidBinaryService


@celery_app.task(
    name="app.tasks.binary_processing.process_apk_task",
    autoretry_for=(RetryableError,),
    retry_backoff=3,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=3,
    soft_time_limit=840,
    time_limit=900,
)  # type: ignore[untyped-decorator]
def process_apk_task(job_id: str) -> None:
    try:
        process(
            SessionLocal,
            get_storage_backend(),
            AndroidBinaryService(),
            UUID(job_id),
        )
    except Exception as exc:
        if transient(exc):
            raise RetryableError() from exc
        raise


@celery_app.task(ignore_result=True)  # type: ignore[untyped-decorator]
def recover_jobs() -> None:
    now = datetime.now(UTC)
    active = TaskJob.status.in_(("PENDING", "ANALYZED", "STARTED", "QUEUED", "RETRYING"))
    with SessionLocal.begin() as db:
        expired = list(
            db.scalars(
                select(TaskJob.id)
                .where(TaskJob.type == BINARY_PROCESSING, active, TaskJob.expires_at <= now)
                .limit(100)
            )
        )
    for job_id in expired:
        with SessionLocal.begin() as db:
            job = db.scalar(
                update(TaskJob)
                .where(TaskJob.id == job_id, active, TaskJob.expires_at <= now)
                .values(expires_at=now + timedelta(minutes=3))
                .returning(TaskJob)
            )
            if not job:
                continue
            if job.status in ("PENDING", "ANALYZED") or job.input_data.get("attempt", 0) >= 4:
                job.status = "EXPIRED" if job.status in ("PENDING", "ANALYZED") else "FAILURE"
                job.error_message = "Processing deadline exceeded. Upload again."
                job.output_data = {
                    "code": "deadline_exceeded",
                    "retryable": False,
                    "request_id": job.input_data.get("request_id"),
                }
                job.finished_at = now
                job.expires_at = None
                continue
            job.status = "QUEUED"
        process_apk_task.delay(job_id=str(job_id))
    with SessionLocal() as db:
        terminal = list(
            db.scalars(
                select(TaskJob)
                .where(
                    TaskJob.type == BINARY_PROCESSING,
                    TaskJob.finished_at < now - timedelta(days=1),
                    TaskJob.input_data["cleaned"].as_boolean().is_(None),
                )
                .limit(100)
            )
        )
    storage = get_storage_backend()
    for item in terminal:
        try:
            storage.delete(f"uploads/{item.id}.apk")
            if item.status != "SUCCESS" and item.input_data.get("hash"):
                storage.delete(
                    f"artifacts/{item.input_data['project_id']}/{item.id}/{item.input_data['hash']}.apk"
                )
            with SessionLocal.begin() as db:
                db.execute(
                    update(TaskJob)
                    .where(TaskJob.id == item.id)
                    .values(input_data={**item.input_data, "cleaned": True})
                )
        except Exception:
            logging.exception("Cleanup failed for %s", item.id)
