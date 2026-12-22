from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.libs.errors import AppError, ErrorCode
from app.models.binary import (
    Application,
    Artifact,
    Release,
    ReleaseTag,
    ReleaseTagAssociation,
)
from app.models.project import Project, UserProjectProfile
from app.models.user import User
from app.notifications.delivery import notify_project_members
from app.projects.application import (
    check_is_project_admin,
    check_is_project_member,
    lock_project,
    project_find,
)


def application_list(
    db: Session, *, limit: int, offset: int, project: Project
) -> list[Application]:
    stmt = (
        select(Application)
        .options(selectinload(Application.releases))
        .where(Application.project_id == project.id)
        .order_by(Application.id)
    )
    return list(db.execute(stmt.limit(limit).offset(offset)).scalars().all())


def application_list_for_user(
    db: Session, *, limit: int, offset: int, user: User, project_id: int
) -> list[Application]:
    project = project_find(db, project_id=project_id)
    check_is_project_member(db, user=user, project=project)
    return application_list(db, project=project, limit=limit, offset=offset)


def application_latest_release(application: Application) -> Release | None:
    return max(application.releases, key=lambda r: r.version_code, default=None)


def application_get(db: Session, *, user: User, application_id: int) -> Application:
    app = db.execute(
        select(Application)
        .join(Project)
        .join(UserProjectProfile)
        .where(
            Application.id == application_id,
            UserProjectProfile.user_id == user.id,
        )
    ).scalar_one_or_none()
    if not app:
        raise AppError("Application non trouvée.", ErrorCode.APP_NOT_FOUND)
    return app


def application_create(
    db: Session,
    *,
    project: Project,
    app_id: str,
    title: str,
    description: str,
    user: User,
    app_signature: str | None = None,
) -> Application:
    check_is_project_admin(db, user=user, project=project)

    lock_project(db, project.id)
    app = Application(
        project_id=project.id,
        app_id=app_id,
        title=title,
        description=description,
        app_signature=app_signature,
    )
    db.add(app)
    db.flush()

    notify_project_members(
        db,
        project_id=project.id,
        type="APPLICATION_CREATED",
        title="Nouvelle application",
        body=f"{user.first_name or user.email} a créé l'application {app.title}.",
        exclude_user_id=user.id,
        payload={"application_id": app.id},
    )

    return app


def application_update(
    db: Session, *, application: Application, title: str, description: str, user: User
) -> Application:
    check_is_project_admin(db, user=user, project=application.project)

    application.title = title
    application.description = description
    db.flush()

    return application


def application_delete(db: Session, *, application: Application, user: User) -> None:
    check_is_project_admin(db, user=user, project=application.project)

    notify_project_members(
        db,
        project_id=application.project_id,
        type="APPLICATION_DELETED",
        title="Application supprimée",
        body=f"{user.first_name or user.email} a supprimé l'application {application.title}.",
        exclude_user_id=user.id,
    )

    db.delete(application)
    db.flush()


def release_create(
    db: Session,
    *,
    application: Application,
    version_code: int,
    version_id: str,
    release_notes: str,
    user: User,
) -> Release:
    check_is_project_admin(db, user=user, project=application.project)

    release = Release(
        application_id=application.id,
        version_code=version_code,
        version_id=version_id,
        release_notes=release_notes,
    )
    db.add(release)
    db.flush()

    notify_project_members(
        db,
        project_id=application.project_id,
        type="NEW_RELEASE",
        title="Nouvelle release disponible",
        body=f"Une nouvelle version ({release.version_id}) de {application.title} est disponible.",
        exclude_user_id=user.id,
        payload={"application_id": application.id, "release_id": release.id},
    )

    return release


def artifact_create(
    db: Session,
    *,
    release: Release,
    file_path: str,
    architecture: str,
    hash: str,
    size: int | None,
    user: User,
) -> Artifact:
    check_is_project_admin(db, user=user, project=release.application.project)

    artifact = Artifact(
        release_id=release.id,
        file_path=file_path,
        architecture=architecture,
        hash=hash,
        size=size,
    )
    db.add(artifact)
    db.flush()

    return artifact


def release_tag_list(
    db: Session, *, limit: int, offset: int, user: User, project_id: int
) -> list[ReleaseTag]:
    project = project_find(db, project_id=project_id)
    check_is_project_member(db, user=user, project=project)
    return list(
        db.execute(
            select(ReleaseTag)
            .where(ReleaseTag.project_id == project.id)
            .order_by(ReleaseTag.id)
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )


def release_tag_create(
    db: Session, *, user: User, project_id: int, name: str, color: str
) -> ReleaseTag:
    project = project_find(db, project_id=project_id)
    check_is_project_admin(db, user=user, project=project)
    tag = ReleaseTag(project_id=project.id, name=name, color=color)
    db.add(tag)
    db.flush()
    return tag


def release_tag_delete(db: Session, *, user: User, tag_id: int) -> None:
    tag = db.get(ReleaseTag, tag_id)
    if not tag:
        raise AppError("Tag non trouvé.", ErrorCode.RESOURCE_NOT_FOUND)
    check_is_project_admin(db, user=user, project=tag.project)
    lock_project(db, tag.project_id)
    db.execute(delete(ReleaseTagAssociation).where(ReleaseTagAssociation.releasetag_id == tag.id))
    db.delete(tag)
    db.flush()


def release_find(db: Session, *, release_id: int) -> Release:
    release = db.get(Release, release_id)
    if not release:
        raise AppError("Release non trouvée.", ErrorCode.RESOURCE_NOT_FOUND)
    return release


def release_get(db: Session, *, user: User, release_id: int) -> Release:
    release = release_find(db, release_id=release_id)
    check_is_project_member(db, user=user, project=release.application.project)
    return release


def release_list(
    db: Session, *, limit: int, offset: int, user: User, application_id: int
) -> list[Release]:
    application = db.get(Application, application_id)
    if not application:
        raise AppError("Application non trouvée.", ErrorCode.APP_NOT_FOUND)
    check_is_project_member(db, user=user, project=application.project)
    stmt = (
        select(Release)
        .options(
            selectinload(Release.artifacts), selectinload(Release.tags), selectinload(Release.bugs)
        )
        .where(Release.application_id == application_id)
        .order_by(Release.version_code.desc())
    )
    return list(db.execute(stmt.limit(limit).offset(offset)).scalars().all())


def release_set_tags(db: Session, *, user: User, release_id: int, tag_ids: list[int]) -> Release:
    release = release_find(db, release_id=release_id)
    check_is_project_admin(db, user=user, project=release.application.project)

    lock_project(db, release.application.project_id)
    valid = set(
        db.scalars(
            select(ReleaseTag.id).where(
                ReleaseTag.project_id == release.application.project_id, ReleaseTag.id.in_(tag_ids)
            )
        )
    )
    if len(valid) != len(tag_ids):
        raise AppError("Invalid project tags.")
    db.execute(delete(ReleaseTagAssociation).where(ReleaseTagAssociation.release_id == release.id))
    for tag_id in tag_ids:
        db.add(ReleaseTagAssociation(release_id=release.id, releasetag_id=tag_id))
    db.flush()
    db.expire(release, ["tags"])
    return release


def artifact_upload(
    db: Session,
    *,
    user: User,
    application_id: int,
    version_code: int,
    version_id: str,
    release_notes: str,
    architecture: str,
) -> Artifact:
    application = db.get(Application, application_id)
    if not application:
        raise AppError("Application non trouvée.", ErrorCode.APP_NOT_FOUND)
    check_is_project_admin(db, user=user, project=application.project)

    lock_project(db, application.project_id)
    release = db.execute(
        select(Release).where(
            Release.application_id == application_id, Release.version_code == version_code
        )
    ).scalar_one_or_none()
    if not release:
        release = release_create(
            db,
            application=application,
            version_code=version_code,
            version_id=version_id,
            release_notes=release_notes,
            user=user,
        )

    return artifact_create(
        db,
        release=release,
        file_path="",
        architecture=architecture,
        hash="",
        size=None,
        user=user,
    )


def artifact_get(db: Session, *, user: User, artifact_id: int) -> Artifact:
    artifact = db.get(Artifact, artifact_id)
    if not artifact:
        raise AppError("Artifact non trouvé.", ErrorCode.RESOURCE_NOT_FOUND)
    check_is_project_member(db, user=user, project=artifact.release.application.project)
    return artifact
