from __future__ import annotations

import uuid

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.distribution.catalog import candidates, release_by_version
from app.distribution.domain import has_build
from app.ingestion.application import job_find
from app.ingestion.contracts import AnalysisResult, ApkParser, AppConflictInfo
from app.ingestion.files import read_apk, staged_apk
from app.libs.errors import AppError, ErrorCode
from app.libs.storage import StorageBackend
from app.models.task_job import TaskJob
from app.models.user import User
from app.projects.application import check_is_project_admin, project_find


def binary_analyze(
    db: Session, *, user: User, job_id: uuid.UUID, storage: StorageBackend, parser: ApkParser
) -> AnalysisResult:
    job = job_find(db, user=user, job_id=job_id)
    project_id = job.input_data.get("project_id")
    r2_path = job.input_data.get("r2_path")
    if not project_id or not r2_path:
        raise AppError("Job input data incomplete.", ErrorCode.VALIDATION_ERROR)

    project = project_find(db, project_id=project_id)
    check_is_project_admin(db, user=user, project=project)

    if job.status not in ("PENDING", "ANALYZED"):
        raise AppError("Upload already queued.")
    db.commit()
    with staged_apk(storage, r2_path) as path:
        metadata = read_apk(parser, path)

    if job.input_data.get("hash", metadata.file_hash) != metadata.file_hash:
        raise AppError("APK changed. Start a new upload.", ErrorCode.STALE_UPLOAD)
    if job.status == "PENDING":
        changed = db.scalar(
            update(TaskJob)
            .where(TaskJob.id == job.id, TaskJob.status == "PENDING")
            .values(status="ANALYZED", input_data={**job.input_data, "hash": metadata.file_hash})
            .returning(TaskJob.id)
        )
        if not changed:
            raise AppError("Upload changed. Refresh the job.", ErrorCode.STALE_UPLOAD)
    apps, choice = candidates(db, project_id, metadata.package_name, metadata.signature_hash)

    def info(key: int) -> AppConflictInfo:
        app = apps[key]
        return AppConflictInfo(
            app_id=key, title=app.title, app_signature=app.app_signature, tag=app.tag
        )

    matching_app = info(choice.matching) if choice.matching is not None else None
    sibling_apps = [info(key) for key in choice.siblings]
    app_id_exists = bool(apps)
    signature_matches = bool(matching_app) if apps else None

    version_code_exists = False
    architecture_exists = False
    hash_exists = False

    if choice.matching is not None:
        existing_release = release_by_version(db, choice.matching, metadata.version_code)
        if existing_release:
            version_code_exists = True
            artifacts = existing_release.artifacts
            architecture_exists = any(a.architecture == metadata.architecture for a in artifacts)
            hash_exists = has_build([a.hash for a in artifacts], metadata.file_hash)

    decisions_needed: list[str] = []
    if choice.conflict:
        decisions_needed.append("app_conflict_signature")
    if version_code_exists and hash_exists:
        decisions_needed.append("artifact_duplicate")

    return AnalysisResult(
        job_id=job.id,
        package_name=metadata.package_name,
        version_code=metadata.version_code,
        version_name=metadata.version_name,
        architecture=metadata.architecture,
        hash=metadata.file_hash,
        signature=metadata.signature_hash,
        is_debuggable=metadata.is_debuggable,
        file_size=metadata.file_size,
        app_id_exists=app_id_exists,
        signature_matches=signature_matches,
        existing_app=matching_app,
        sibling_apps=sibling_apps,
        version_code_exists=version_code_exists,
        architecture_exists=architecture_exists,
        hash_exists=hash_exists,
        decisions_needed=decisions_needed,
    )
