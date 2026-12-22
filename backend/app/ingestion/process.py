from pathlib import Path
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.distribution.catalog import register_build
from app.distribution.metadata import AndroidMetadata
from app.ingestion.application import BINARY_PROCESSING, job_authorize_processing
from app.ingestion.contracts import ApkParser
from app.ingestion.files import staged_apk
from app.ingestion.lifecycle import TaskJobFlow
from app.libs.errors import AppError
from app.libs.storage import StorageBackend
from app.models.task_job import TaskJob


def publish(
    db: Session,
    job: TaskJob,
    metadata: AndroidMetadata,
    path: Path,
    storage: StorageBackend,
    resolution: dict,
    title: str | None,
    description: str | None,
) -> None:
    project_id = job.input_data["project_id"]
    key = f"artifacts/{project_id}/{job.id}/{metadata.file_hash}.apk"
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
    with path.open("rb") as source:
        storage.upload(source, key)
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
    resolution: dict,
    title: str | None = None,
    description: str | None = None,
) -> None:
    try:
        with sessions.begin() as db:
            job = db.get(TaskJob, job_id, with_for_update=True)
            if not job or job.type != BINARY_PROCESSING or job.status != "PENDING":
                return
            job_authorize_processing(db, user=job.user, job_id=job_id)
            flow = TaskJobFlow(job)
            flow.start()
            with staged_apk(storage, job.input_data["r2_path"]) as path:
                publish(
                    db,
                    job,
                    parser.parse_metadata(path),
                    path,
                    storage,
                    resolution,
                    title,
                    description,
                )
                flow.finish()
    except Exception as exc:
        with sessions.begin() as db:
            job = db.get(TaskJob, job_id, with_for_update=True)
            if job and job.type == BINARY_PROCESSING and job.status == "PENDING":
                TaskJobFlow(job).fail(
                    str(exc) if isinstance(exc, AppError) else "APK processing failed."
                )
        raise
