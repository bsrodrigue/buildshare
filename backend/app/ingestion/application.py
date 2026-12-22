from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import BinaryIO

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.libs.errors import AppError, ErrorCode
from app.libs.storage import StorageBackend
from app.models.task_job import TaskJob
from app.models.user import User
from app.projects.application import check_is_project_admin, project_find

BINARY_PROCESSING = "BINARY_PROCESSING"


def job_find(db: Session, *, user: User, job_id: uuid.UUID) -> TaskJob:
    job = db.execute(
        select(TaskJob).where(
            TaskJob.id == job_id,
            TaskJob.user_id == user.id,
            TaskJob.type == BINARY_PROCESSING,
        )
    ).scalar_one_or_none()
    if not job:
        raise AppError("Tâche non trouvée.", ErrorCode.RESOURCE_NOT_FOUND)
    return job


def job_list(
    db: Session, *, limit: int, offset: int, user: User, project_id: int | None = None
) -> list[TaskJob]:
    stmt = select(TaskJob).where(TaskJob.user_id == user.id)
    if project_id:
        stmt = stmt.where(TaskJob.input_data["project_id"].as_integer() == project_id)
    return list(
        db.execute(stmt.order_by(TaskJob.created_at.desc(), TaskJob.id).limit(limit).offset(offset))
        .scalars()
        .all()
    )


def upload_intent_create(
    db: Session,
    *,
    user: User,
    project_id: int,
    idempotency_key: str | None,
    storage: StorageBackend,
) -> tuple[TaskJob, str | None]:
    idempotency_key = idempotency_key or None
    if idempotency_key:
        db.execute(update(User).where(User.id == user.id).values(updated_at=User.updated_at))
    project = project_find(db, project_id=project_id)
    check_is_project_admin(db, user=user, project=project)

    job = None
    if idempotency_key:
        job = db.execute(
            select(TaskJob).where(
                TaskJob.user_id == user.id,
                TaskJob.type == BINARY_PROCESSING,
                TaskJob.idempotency_key == idempotency_key,
            )
        ).scalar_one_or_none()

    if job and job.input_data.get("project_id") != project_id:
        raise AppError("Upload key already used.")
    if job:
        db.commit()
        url = (
            storage.presigned_upload_url(job.input_data["r2_path"])
            if job.status == "PENDING"
            else None
        )
        return job, url
    job = TaskJob(
        expires_at=datetime.now(UTC) + timedelta(hours=24),
        user_id=user.id,
        type=BINARY_PROCESSING,
        idempotency_key=idempotency_key,
    )
    db.add(job)
    db.flush()

    key = f"uploads/{job.id}.apk"
    job.input_data = {"r2_path": key, "project_id": project_id}
    db.commit()
    return job, storage.presigned_upload_url(key)


def job_upload(
    db: Session, *, user: User, job_id: uuid.UUID, file: BinaryIO, storage: StorageBackend
) -> None:
    job = job_authorize_processing(db, user=user, job_id=job_id)
    key = f"uploads/{job.id}.apk"
    db.commit()
    storage.upload(file, key)


def job_authorize_processing(db: Session, *, user: User, job_id: uuid.UUID) -> TaskJob:
    job = job_find(db, user=user, job_id=job_id)
    project_id = job.input_data.get("project_id")
    if not project_id or job.status != "PENDING":
        raise AppError("Invalid upload job.")
    check_is_project_admin(db, user=user, project=project_find(db, project_id=project_id))
    return job


def enqueue(db: Session, user: User, job_id: uuid.UUID, command: dict, request_id: str) -> bool:
    job = job_find(db, user=user, job_id=job_id)
    check_is_project_admin(
        db, user=user, project=project_find(db, project_id=job.input_data["project_id"])
    )
    if job.status == "PENDING" or not job.input_data.get("hash"):
        raise AppError("Analyze the APK before publishing.", ErrorCode.STALE_UPLOAD)
    claimed = db.scalar(
        update(TaskJob)
        .where(TaskJob.id == job_id, TaskJob.status == "ANALYZED")
        .values(
            status="QUEUED",
            expires_at=datetime.now(UTC) + timedelta(minutes=3),
            input_data={**job.input_data, "command": command, "request_id": request_id},
        )
        .returning(TaskJob.id)
    )
    if not claimed:
        db.refresh(job)
        if (
            job.status in ("QUEUED", "STARTED", "RETRYING", "SUCCESS")
            and job.input_data.get("command") == command
        ):
            return False
        raise AppError("Analyze the APK first or refresh the job.", ErrorCode.STALE_UPLOAD)
    db.commit()
    return True


def cancel(db: Session, user: User, job_id: uuid.UUID) -> None:
    now = datetime.now(UTC)
    changed = db.scalar(
        update(TaskJob)
        .where(
            TaskJob.user_id == user.id,
            TaskJob.id == job_id,
            TaskJob.type == BINARY_PROCESSING,
            TaskJob.status.in_(("PENDING", "ANALYZED", "QUEUED", "STARTED", "RETRYING")),
        )
        .values(status="CANCELLED", finished_at=now, expires_at=None)
        .returning(TaskJob.id)
    )
    if not changed:
        raise AppError("The job is no longer active.", ErrorCode.STALE_UPLOAD)
