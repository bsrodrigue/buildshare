from sqlalchemy import select
from sqlalchemy.orm import Session

from app.distribution.application import artifact_create, release_create
from app.distribution.domain import Candidates, has_build
from app.distribution.metadata import AndroidMetadata
from app.libs.errors import AppError
from app.models.binary import Application, Artifact, Release
from app.models.user import User
from app.projects.application import lock_project


def candidates(
    db: Session, project_id: int, package: str, signature: str | None
) -> tuple[dict[int, Application], Candidates]:
    apps = {
        a.id: a
        for a in db.scalars(
            select(Application).where(
                Application.project_id == project_id, Application.app_id == package
            )
        )
    }
    return apps, Candidates.compare({key: a.app_signature for key, a in apps.items()}, signature)


def release_by_version(db: Session, app_id: int, version_code: int) -> Release | None:
    return db.scalar(
        select(Release).where(
            Release.application_id == app_id, Release.version_code == version_code
        )
    )


def register_build(
    db: Session,
    *,
    project_id: int,
    user: User,
    metadata: AndroidMetadata,
    key: str,
    resolution: dict,
    title: str | None,
    description: str | None,
) -> tuple[Application, Release, Artifact]:
    lock_project(db, project_id)
    apps, choice = candidates(db, project_id, metadata.package_name, metadata.signature_hash)
    target = choice.resolve(resolution.get("action"), resolution.get("application_id"))
    if target is None:
        app = Application(
            project_id=project_id,
            app_id=metadata.package_name,
            title=title or resolution.get("title") or metadata.app_label or metadata.package_name,
            description=description or resolution.get("description") or "",
            tag=resolution.get("tag"),
        )
        db.add(app)
    else:
        app = apps[target]
        if "tag" in resolution:
            app.tag = resolution["tag"]
    app.app_signature = metadata.signature_hash
    app.is_debuggable = metadata.is_debuggable or bool(app.is_debuggable)
    db.flush()
    release = release_by_version(db, app.id, metadata.version_code)
    if release is None:
        release = release_create(
            db,
            application=app,
            version_code=metadata.version_code,
            version_id=metadata.version_name,
            release_notes="",
            user=user,
        )
    if has_build([a.hash for a in release.artifacts], metadata.file_hash):
        raise AppError("Duplicate APK for this release.")
    artifact = artifact_create(
        db,
        release=release,
        file_path=key,
        hash=metadata.file_hash,
        architecture=metadata.architecture,
        size=metadata.file_size,
        user=user,
    )
    return app, release, artifact
