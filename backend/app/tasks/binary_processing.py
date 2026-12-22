from uuid import UUID

from app.database import SessionLocal
from app.infrastructure.storage import get_storage_backend
from app.ingestion.process import process
from app.tasks.celery_app import celery_app
from libs.android import AndroidBinaryService


@celery_app.task(name="app.tasks.binary_processing.process_apk_task")  # type: ignore[untyped-decorator]
def process_apk_task(
    job_id: str,
    resolution: dict | None = None,
    title: str | None = None,
    description: str | None = None,
) -> None:
    process(
        SessionLocal,
        get_storage_backend(),
        AndroidBinaryService(),
        UUID(job_id),
        resolution or {},
        title,
        description,
    )
