from __future__ import annotations

from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.errors import AppErrorRoute
from app.database import get_db
from app.dependencies import get_current_user, get_storage
from app.distribution import application as binary_service
from app.libs.storage import StorageBackend
from app.models.binary import Application, Artifact, Release
from app.models.user import User
from app.projects.application import get_user_role_in_project, project_find
from app.schemas.binary import (
    ApplicationInput,
    ApplicationOut,
    ApplicationUpdateInput,
    ArtifactInput,
    ArtifactOut,
    ReleaseOut,
    ReleasePatchInput,
    ReleaseTagInput,
    ReleaseTagOut,
)

router = APIRouter(prefix="/api/binaries", tags=["binaries"], route_class=AppErrorRoute)

OPEN_BUG_STATUSES = ("OPENED", "REOPENED")


def _missing_param(name: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": "gen_val_001", "message": f"{name} est obligatoire.", "fields": {}},
    )


def _app_out(db: Session, user: User, app: Application, role: str | None = None) -> ApplicationOut:
    latest = binary_service.application_latest_release(app)
    return ApplicationOut(
        id=app.id,
        project=app.project_id,
        project_role=role or get_user_role_in_project(db, user, app.project),
        app_id=app.app_id,
        app_signature=app.app_signature,
        tag=app.tag,
        is_debuggable=app.is_debuggable,
        title=app.title,
        description=app.description,
        created_at=app.created_at,
        latest_release=(
            {"id": latest.id, "version_id": latest.version_id, "created_at": latest.created_at}
            if latest
            else None
        ),
    )


def _release_out(r: Release) -> ReleaseOut:
    return ReleaseOut(
        id=r.id,
        version_code=r.version_code,
        version_id=r.version_id,
        release_notes=r.release_notes,
        created_at=r.created_at,
        artifacts=[_artifact_out(a) for a in r.artifacts],
        bugs_count=len(r.bugs),
        open_bugs_count=sum(b.status in OPEN_BUG_STATUSES for b in r.bugs),
        application=r.application_id,
        tags=[ReleaseTagOut(id=t.id, name=t.name, color=t.color) for t in r.tags],
    )


def _artifact_out(a: Artifact) -> ArtifactOut:
    return ArtifactOut(
        id=a.id,
        file=a.file_path,
        architecture=a.architecture,
        hash=a.hash,
        size=a.size,
        created_at=a.created_at,
    )


# --- Applications ---


@router.get("/applications/", response_model=list[ApplicationOut])
def list_applications(
    project_id: int | None = None,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> list[ApplicationOut]:
    if not project_id:
        raise _missing_param("project_id")
    apps = binary_service.application_list_for_user(
        db, limit=limit, offset=offset, user=user, project_id=project_id
    )
    role = get_user_role_in_project(db, user, apps[0].project) if apps else None
    return [_app_out(db, user, a, role) for a in apps]


@router.post("/applications/", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED)
def create_application(
    data: ApplicationInput,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> ApplicationOut:
    project = project_find(db, project_id=data.project_id)
    app = binary_service.application_create(
        db,
        project=project,
        app_id=data.app_id,
        title=data.title,
        description=data.description,
        app_signature=data.app_signature,
        user=user,
    )
    return _app_out(db, user, app)


@router.get("/applications/{application_id}/", response_model=ApplicationOut)
def get_application(
    application_id: int,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> ApplicationOut:
    app = binary_service.application_get(db, user=user, application_id=application_id)
    return _app_out(db, user, app)


@router.put("/applications/{application_id}/", response_model=ApplicationOut)
def update_application(
    application_id: int,
    data: ApplicationUpdateInput,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> ApplicationOut:
    app = binary_service.application_get(db, user=user, application_id=application_id)
    app = binary_service.application_update(
        db,
        application=app,
        title=data.title if data.title is not None else app.title,
        description=data.description if data.description is not None else app.description,
        user=user,
    )
    return _app_out(db, user, app)


@router.delete("/applications/{application_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(
    application_id: int,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> None:
    app = binary_service.application_get(db, user=user, application_id=application_id)
    binary_service.application_delete(db, application=app, user=user)


# --- Releases ---


@router.get("/releases/", response_model=list[ReleaseOut])
def list_releases(
    application_id: int | None = None,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> list[ReleaseOut]:
    if not application_id:
        raise _missing_param("application_id")
    releases = binary_service.release_list(
        db, limit=limit, offset=offset, user=user, application_id=application_id
    )
    return [_release_out(r) for r in releases]


@router.get("/releases/{release_id}/", response_model=ReleaseOut)
def get_release(
    release_id: int,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> ReleaseOut:
    return _release_out(binary_service.release_get(db, user=user, release_id=release_id))


@router.patch("/releases/{release_id}/", response_model=ReleaseOut)
def patch_release(
    release_id: int,
    data: ReleasePatchInput,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> ReleaseOut:
    if data.tag_ids is not None:
        release = binary_service.release_set_tags(
            db, user=user, release_id=release_id, tag_ids=data.tag_ids
        )
    else:
        release = binary_service.release_get(db, user=user, release_id=release_id)
    return _release_out(release)


# --- Tags ---


@router.get("/projects/{project_id}/tags/", response_model=list[ReleaseTagOut])
def list_tags(
    project_id: int,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> list[ReleaseTagOut]:
    tags = binary_service.release_tag_list(
        db, limit=limit, offset=offset, user=user, project_id=project_id
    )
    return [ReleaseTagOut(id=t.id, name=t.name, color=t.color) for t in tags]


@router.post(
    "/projects/{project_id}/tags/",
    response_model=ReleaseTagOut,
    status_code=status.HTTP_201_CREATED,
)
def create_tag(
    project_id: int,
    data: ReleaseTagInput,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> ReleaseTagOut:
    tag = binary_service.release_tag_create(
        db, user=user, project_id=project_id, name=data.name, color=data.color
    )
    return ReleaseTagOut(id=tag.id, name=tag.name, color=tag.color)


@router.delete("/tags/{tag_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag(
    tag_id: int,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> None:
    binary_service.release_tag_delete(db, user=user, tag_id=tag_id)


# --- Artifacts ---


@router.get("/artifacts/{artifact_id}/download/")
def download_artifact(
    artifact_id: int,
    storage: StorageBackend = Depends(get_storage),
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> StreamingResponse:
    artifact = binary_service.artifact_get(db, user=user, artifact_id=artifact_id)

    db.commit()
    try:
        stream = storage.download(artifact.file_path)
    except (FileNotFoundError, IsADirectoryError) as exc:
        raise HTTPException(status_code=404, detail="APK not found") from exc

    def chunks() -> Iterator[bytes]:
        with stream:
            while chunk := stream.read(65536):
                yield chunk

    return StreamingResponse(
        chunks(),
        media_type="application/vnd.android.package-archive",
        headers={"Content-Disposition": f'attachment; filename="build-{artifact.id}.apk"'},
    )


@router.post("/artifacts/upload/", response_model=ArtifactOut, status_code=status.HTTP_201_CREATED)
def upload_artifact(
    data: ArtifactInput,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> ArtifactOut:
    artifact = binary_service.artifact_upload(
        db,
        user=user,
        application_id=data.application_id,
        version_code=data.version_code,
        version_id=data.version_id,
        release_notes=data.release_notes,
        architecture=data.architecture,
    )
    return _artifact_out(artifact)
