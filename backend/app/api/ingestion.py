from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from kombu.exceptions import OperationalError
from sqlalchemy.orm import Session

from app.api.errors import AppErrorRoute
from app.database import get_db
from app.dependencies import get_current_user, get_storage
from app.ingestion import application as job_service
from app.ingestion.analysis import binary_analyze
from app.ingestion.contracts import AnalysisResult
from app.libs.storage import StorageBackend
from app.models.user import User
from app.schemas.binary import (
    MessageOut,
    ProcessAPKWithResolution,
    TaskJobOut,
    UploadIntentInput,
    UploadIntentOut,
)
from app.tasks.binary_processing import process_apk_task
from libs.android import AndroidBinaryService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/binaries", tags=["binaries"], route_class=AppErrorRoute)


def _job_uuid(job_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid job ID format.") from None


# --- Upload / processing jobs ---


@router.post("/upload-intent/", response_model=UploadIntentOut, status_code=status.HTTP_201_CREATED)
def create_upload_intent(
    data: UploadIntentInput,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
    storage: StorageBackend = Depends(get_storage),
) -> UploadIntentOut:
    job, upload_url = job_service.upload_intent_create(
        db,
        user=user,
        project_id=data.project_id,
        idempotency_key=data.idempotency_key,
        storage=storage,
    )
    return UploadIntentOut(status=job.status, job_id=job.id, upload_url=upload_url)


@router.post("/upload/{job_id}/", status_code=status.HTTP_204_NO_CONTENT)
def upload_apk_direct(
    job_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
    storage: StorageBackend = Depends(get_storage),
) -> None:
    job_service.job_upload(db, user=user, job_id=_job_uuid(job_id), file=file.file, storage=storage)


@router.post("/analyze-apk/{job_id}/", response_model=AnalysisResult)
def analyze_apk(
    job_id: str,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
    storage: StorageBackend = Depends(get_storage),
) -> AnalysisResult:
    return binary_analyze(
        db, parser=AndroidBinaryService(), user=user, job_id=_job_uuid(job_id), storage=storage
    )


@router.post("/process-apk/", response_model=MessageOut, status_code=status.HTTP_202_ACCEPTED)
def process_apk(
    request: Request,
    data: ProcessAPKWithResolution,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> MessageOut:
    command = dict(
        resolution=data.resolution.model_dump(exclude_unset=True) if data.resolution else {},
        title=data.title,
        description=data.description,
    )
    if job_service.enqueue(db, user, data.job_id, command, request.state.request_id):
        try:
            process_apk_task.delay(job_id=str(data.job_id))
        except OperationalError:
            logger.exception("Queue unavailable, recovery will dispatch job %s", data.job_id)
    return MessageOut(message="Build queued")


@router.post("/jobs/{job_id}/cancel/", status_code=204)
def cancel_job(
    job_id: uuid.UUID,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> None:
    job_service.cancel(db, user, job_id)


@router.get("/jobs/", response_model=list[TaskJobOut])
def list_jobs(
    project_id: int | None = None,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> list[TaskJobOut]:
    return [
        TaskJobOut(
            id=j.id,
            type=j.type,
            status=j.status,
            status_display=j.status,
            error_message=j.error_message,
            input_data={
                k: v for k, v in j.input_data.items() if k in ("project_id", "title", "hash")
            },
            output_data=j.output_data,
            app_title=j.output_data.get("application_title")
            or j.input_data.get("command", {}).get("title")
            or j.input_data.get("title")
            or "",
            started_at=j.started_at,
            finished_at=j.finished_at,
            created_at=j.created_at,
        )
        for j in job_service.job_list(
            db, limit=limit, offset=offset, user=user, project_id=project_id
        )
    ]
