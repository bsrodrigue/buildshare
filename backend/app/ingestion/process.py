from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.distribution.catalog import register_build
from app.distribution.metadata import AndroidMetadata
from app.ingestion.application import BINARY_PROCESSING
from app.ingestion.contracts import ApkParser
from app.ingestion.files import read_apk, staged_apk
from app.ingestion.lifecycle import TaskJobFlow
from app.libs.errors import AppError, ErrorCode
from app.libs.reliability import RetryableError, transient
from app.libs.storage import StorageBackend
from app.models.task_job import TaskJob
from app.projects.application import check_is_project_admin, project_find


def publish(
    db: Session,
    job: TaskJob,
    metadata: AndroidMetadata,
    key: str,
    resolution: dict,
    title: str | None,
    description: str | None,
) -> None:
    project_id = job.input_data["project_id"]

    app, release, artifact = register_build(
        db,
        project_id=project_id,
        user=job.user,
        metadata=metadata,
        key=key,
        resolution=resolution,
        title=title,
        description=description,
    )

    job.output_data = dict(
        package_name=metadata.package_name,
        version_code=metadata.version_code,
        version_name=metadata.version_name,
        hash=metadata.file_hash,
        architecture=metadata.architecture,
        apk_label=metadata.app_label,
        signature=metadata.signature_hash,
        is_debuggable=metadata.is_debuggable,
        application_id=str(app.id),
        application_title=app.title,
        release_id=str(release.id),
        artifact_id=str(artifact.id),
    )


def process(
    sessions: sessionmaker[Session],
    storage: StorageBackend,
    parser: ApkParser,
    job_id: UUID,
) -> None:
    now = datetime.now(UTC)
    with sessions.begin() as db:
        job = db.scalar(
            update(TaskJob)
            .where(
                TaskJob.id == job_id,
                TaskJob.type == BINARY_PROCESSING,
                TaskJob.status.in_(("QUEUED", "RETRYING")),
            )
            .values(status="STARTED", started_at=now, expires_at=now + timedelta(minutes=16))
            .returning(TaskJob)
        )
        if not job:
            return
        data = job.input_data
        attempt = data.get("attempt", 0) + 1
        job.input_data = {**data, "attempt": attempt}
        command = data["command"]
        key = f"artifacts/{data['project_id']}/{job_id}/{data['hash']}.apk"

    def owned(db: Session) -> TaskJob | None:
        return db.scalar(
            update(TaskJob)
            .where(
                TaskJob.id == job_id,
                TaskJob.status == "STARTED",
                TaskJob.input_data["attempt"].as_integer() == attempt,
            )
            .values(expires_at=None)
            .returning(TaskJob)
        )

    try:
        with staged_apk(storage, data["r2_path"]) as path:
            metadata = read_apk(parser, path)
            if metadata.file_hash != data["hash"]:
                raise AppError("APK changed after review. Upload again.", ErrorCode.STALE_UPLOAD)
            with path.open("rb") as source:
                storage.upload(source, key)
        with sessions.begin() as db:
            active = owned(db)
            if not active:
                return
            project = project_find(db, project_id=data["project_id"])
            check_is_project_admin(db, user=active.user, project=project)
            publish(db, active, metadata, key, **command)
            TaskJobFlow(active).finish()
            active.error_message = ""
    except Exception as exc:
        temporary = transient(exc)
        retry = temporary and attempt < 4
        with sessions.begin() as db:
            failed = owned(db)
            if not failed:
                return
            error: AppError
            if temporary:
                error = (
                    RetryableError()
                    if retry
                    else RetryableError(
                        "Temporary failure persisted after four attempts. Upload again."
                    )
                )
            elif isinstance(exc, AppError):
                error = exc
            else:
                error = AppError(
                    "Processing failed. Check the APK or contact the server administrator.",
                    ErrorCode.INTERNAL,
                )
            failed.output_data = {
                "code": error.code,
                "retryable": retry,
                "request_id": data.get("request_id"),
            }
            if retry:
                failed.status = "RETRYING"
                failed.error_message = error.message
                failed.expires_at = datetime.now(UTC) + timedelta(minutes=3)
            else:
                TaskJobFlow(failed).fail(error.message)
        if retry:
            raise RetryableError() from exc
        raise
