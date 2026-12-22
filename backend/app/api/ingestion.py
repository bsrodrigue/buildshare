from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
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
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> UploadIntentOut:
    job, upload_url = job_service.upload_intent_create(
        db,
        user=user,
        project_id=data.project_id,
        idempotency_key=data.idempotency_key,
        storage=storage,
    )
    return UploadIntentOut(job_id=job.id, upload_url=upload_url)


@router.post("/upload/{job_id}/", status_code=status.HTTP_204_NO_CONTENT)
def upload_apk_direct(
    job_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> None:
    job_service.job_upload(db, user=user, job_id=_job_uuid(job_id), file=file.file, storage=storage)


@router.post("/analyze-apk/{job_id}/", response_model=AnalysisResult)
def analyze_apk(
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> AnalysisResult:
    return binary_analyze(
        db, parser=AndroidBinaryService(), user=user, job_id=_job_uuid(job_id), storage=storage
    )


@router.post("/process-apk/", response_model=MessageOut, status_code=status.HTTP_202_ACCEPTED)
def process_apk(
    data: ProcessAPKWithResolution,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageOut:
    job = job_service.job_authorize_processing(db, user=user, job_id=data.job_id)
    process_apk_task.delay(
        job_id=str(job.id),
        resolution=data.resolution.model_dump(exclude_unset=True) if data.resolution else {},
        title=data.title,
        description=data.description,
    )
    return MessageOut(message="Tâche démarrée")


@router.get("/jobs/", response_model=list[TaskJobOut])
def list_jobs(
    project_id: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TaskJobOut]:
    return [
        TaskJobOut(
            id=j.id,
            type=j.type,
            status=j.status,
            status_display=j.status,
            error_message=j.error_message,
            input_data=j.input_data,
            output_data=j.output_data,
            app_title=j.output_data.get("application_title") or j.input_data.get("title") or "",
            started_at=j.started_at,
            finished_at=j.finished_at,
            created_at=j.created_at,
        )
        for j in job_service.job_list(db, user=user, project_id=project_id)
    ]
