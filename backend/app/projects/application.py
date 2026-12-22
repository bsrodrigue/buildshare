from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.libs.errors import AppError, ErrorCode
from app.models.project import Project, ProjectInvitation, UserProjectProfile
from app.models.user import User
from app.notifications.delivery import notification_create
from app.projects.domain import authorize_removal


def project_list(db: Session, *, limit: int, offset: int, user: User) -> list[tuple[Project, str]]:
    stmt = (
        select(Project, UserProjectProfile.role)
        .join(UserProjectProfile)
        .where(UserProjectProfile.user_id == user.id)
        .distinct()
        .order_by(Project.id)
    )
    return [(p, role) for p, role in db.execute(stmt.limit(limit).offset(offset))]


def lock_project(db: Session, project_id: int) -> None:
    # SQLite serializes writes but ignores SELECT FOR UPDATE.
    if db.get_bind().dialect.name == "sqlite":
        db.execute(
            update(Project).where(Project.id == project_id).values(updated_at=Project.updated_at)
        )
    else:
        db.execute(select(Project.id).where(Project.id == project_id).with_for_update())


def project_find(db: Session, *, project_id: int) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise AppError("Projet non trouvé.", ErrorCode.PROJECT_NOT_FOUND)
    return project


def project_get(db: Session, *, user: User, project_id: int) -> Project:
    stmt = (
        select(Project)
        .join(UserProjectProfile)
        .where(Project.id == project_id, UserProjectProfile.user_id == user.id)
    )
    project = db.execute(stmt).scalar_one_or_none()
    if not project:
        raise AppError("Projet non trouvé.", ErrorCode.PROJECT_NOT_FOUND)
    return project


def project_create(db: Session, *, title: str, description: str, user: User) -> Project:
    project = Project(title=title, description=description)
    db.add(project)
    db.flush()

    profile = UserProjectProfile(
        user_id=user.id, project_id=project.id, role=UserProjectProfile.Role.ADMIN
    )
    db.add(profile)
    db.flush()

    return project


def project_update(
    db: Session, *, project: Project, title: str, description: str, user: User
) -> Project:
    check_is_project_admin(db, user=user, project=project)

    project.title = title
    project.description = description
    db.flush()

    return project


def project_delete(db: Session, *, project: Project, user: User) -> None:
    check_is_project_admin(db, user=user, project=project)
    db.delete(project)
    db.flush()


def invitation_find(
    db: Session, *, invitation_id: UUID, missing_ok: bool = False
) -> ProjectInvitation | None:
    invitation = db.get(ProjectInvitation, invitation_id)
    if not invitation and not missing_ok:
        raise AppError("Invitation non trouvée.", ErrorCode.RESOURCE_NOT_FOUND)
    return invitation


def invitation_list_pending(
    db: Session, *, limit: int, offset: int, user: User
) -> list[ProjectInvitation]:
    stmt = (
        select(ProjectInvitation)
        .options(joinedload(ProjectInvitation.inviter), joinedload(ProjectInvitation.project))
        .order_by(ProjectInvitation.id)
        .where(ProjectInvitation.email == user.email, ProjectInvitation.status == "PENDING")
    )
    return list(db.execute(stmt.limit(limit).offset(offset)).scalars().all())


def invitation_respond(db: Session, *, user: User, invitation_id: UUID, action: str) -> str:
    invitation = invitation_find(db, invitation_id=invitation_id)
    if not invitation:
        raise AppError("Invitation non trouvée.", ErrorCode.RESOURCE_NOT_FOUND)
    if action == "accept":
        invitation_accept(db, invitation=invitation, user=user)
        return "accepted"
    if action == "reject":
        invitation_reject(db, invitation=invitation, user=user)
        return "rejected"
    raise AppError("Action non valide.", ErrorCode.VALIDATION_ERROR)


def project_member_list(
    db: Session, *, limit: int, offset: int, user: User, project_id: int
) -> list[UserProjectProfile]:
    project = project_get(db, user=user, project_id=project_id)
    stmt = (
        select(UserProjectProfile)
        .options(joinedload(UserProjectProfile.user))
        .where(UserProjectProfile.project_id == project.id)
        .order_by(UserProjectProfile.id)
    )
    return list(db.execute(stmt.limit(limit).offset(offset)).scalars().all())


def invitation_send(
    db: Session, *, project: Project, inviter: User, email: str, role: str
) -> ProjectInvitation:
    lock_project(db, project.id)
    check_is_project_admin(db, user=inviter, project=project)
    if role not in UserProjectProfile.Role.CHOICES:
        raise AppError("Invalid role.")
    existing_member = db.execute(
        select(UserProjectProfile)
        .join(User)
        .where(
            UserProjectProfile.project_id == project.id,
            User.email == email,
        )
    ).scalar_one_or_none()
    if existing_member:
        raise AppError("L'utilisateur est déjà membre de ce projet.")

    existing_invitation = db.execute(
        select(ProjectInvitation).where(
            ProjectInvitation.project_id == project.id,
            ProjectInvitation.email == email,
            ProjectInvitation.status == "PENDING",
        )
    ).scalar_one_or_none()
    if existing_invitation:
        raise AppError("Une invitation est déjà en attente pour cet email.")

    invitation = ProjectInvitation(
        project_id=project.id,
        inviter_id=inviter.id,
        email=email,
        role=role,
    )
    db.add(invitation)
    db.flush()

    invited_user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if invited_user:
        notification_create(
            db,
            user_id=invited_user.id,
            type="PROJECT_INVITATION",
            title=f"Invitation au projet {project.title}",
            body=f"{inviter.email} vous a invité à rejoindre le projet {project.title}.",
            payload={"invitation_id": str(invitation.id), "project_title": project.title},
        )

    return invitation


def decide(db: Session, invitation: ProjectInvitation, user: User, status: str) -> None:
    if invitation.email != user.email:
        raise AppError("This invitation belongs to another account.")
    lock_project(db, invitation.project_id)
    changed = db.scalar(
        update(ProjectInvitation)
        .where(
            ProjectInvitation.id == invitation.id,
            ProjectInvitation.status == "PENDING",
            ProjectInvitation.email == user.email,
        )
        .values(status=status)
        .returning(ProjectInvitation.id)
    )
    if changed is None:
        raise AppError("Invitation already handled.")


def invitation_accept(
    db: Session, *, invitation: ProjectInvitation, user: User
) -> UserProjectProfile:
    decide(db, invitation, user, "ACCEPTED")

    existing_profile = db.execute(
        select(UserProjectProfile).where(
            UserProjectProfile.user_id == user.id,
            UserProjectProfile.project_id == invitation.project_id,
        )
    ).scalar_one_or_none()

    if existing_profile:
        existing_profile.role = invitation.role
        db.flush()
        return existing_profile

    profile = UserProjectProfile(
        user_id=user.id,
        project_id=invitation.project_id,
        role=invitation.role,
    )
    db.add(profile)
    db.flush()

    return profile


def invitation_reject(db: Session, *, invitation: ProjectInvitation, user: User) -> None:
    decide(db, invitation, user, "REJECTED")


def project_membership_revoke(db: Session, *, project: Project, user: User, actor: User) -> None:
    authorize_removal(actor.id == user.id, get_user_role_in_project(db, actor, project))

    profile = db.execute(
        select(UserProjectProfile).where(
            UserProjectProfile.project_id == project.id,
            UserProjectProfile.user_id == user.id,
        )
    ).scalar_one_or_none()
    if profile:
        db.delete(profile)
        db.flush()


def get_user_role_in_project(db: Session, user: User, project: Project) -> str | None:
    profile = db.execute(
        select(UserProjectProfile).where(
            UserProjectProfile.user_id == user.id,
            UserProjectProfile.project_id == project.id,
        )
    ).scalar_one_or_none()
    return profile.role if profile else None


def is_project_admin(db: Session, *, user: User, project: Project) -> bool:
    return (
        db.execute(
            select(UserProjectProfile).where(
                UserProjectProfile.user_id == user.id,
                UserProjectProfile.project_id == project.id,
                UserProjectProfile.role == UserProjectProfile.Role.ADMIN,
            )
        ).scalar_one_or_none()
        is not None
    )


def check_is_project_admin(db: Session, *, user: User, project: Project) -> None:
    if not is_project_admin(db, user=user, project=project):
        raise AppError(
            "Seuls les administrateurs peuvent effectuer cette action.",
            ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS,
        )


def is_project_member(db: Session, *, user: User, project: Project) -> bool:
    return (
        db.execute(
            select(UserProjectProfile).where(
                UserProjectProfile.user_id == user.id,
                UserProjectProfile.project_id == project.id,
            )
        ).scalar_one_or_none()
        is not None
    )


def check_is_project_member(db: Session, *, user: User, project: Project) -> None:
    if not is_project_member(db, user=user, project=project):
        raise AppError(
            "Vous n'êtes pas membre de ce projet.",
            ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS,
        )


def pending_invitations(db: Session, ids: list[UUID]) -> set[UUID]:
    if not ids:
        return set()
    return set(
        db.scalars(
            select(ProjectInvitation.id).where(
                ProjectInvitation.id.in_(ids),
                ProjectInvitation.status == "PENDING",
                ProjectInvitation.created_at > datetime.now(UTC) - timedelta(days=8),
            )
        )
    )
