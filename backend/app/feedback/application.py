from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from app.distribution.application import release_get
from app.feedback.domain import BugReportFlow
from app.libs.errors import AppError, ErrorCode
from app.models.binary import (
    BugMessage,
    BugReport,
    Release,
)
from app.models.user import User
from app.notifications.delivery import notify_project_members
from app.projects.application import check_is_project_admin, check_is_project_member


def bug_create(db: Session, *, user: User, release: Release, description: str) -> BugReport:
    check_is_project_member(db, user=user, project=release.application.project)

    bug = BugReport(
        release_id=release.id,
        reporter_id=user.id,
        description=description,
    )
    db.add(bug)
    db.flush()

    return bug


def bug_message_create(db: Session, *, bug: BugReport, user: User, text: str) -> BugMessage:
    check_is_project_member(db, user=user, project=bug.release.application.project)

    message = BugMessage(
        bug_id=bug.id,
        user_id=user.id,
        text=text,
    )
    db.add(message)
    db.flush()

    limit = 100
    body = f"{user.first_name or user.email}: {text[:limit]}{'...' if len(text) > limit else ''}"
    notify_project_members(
        db,
        project_id=bug.release.application.project_id,
        type="NEW_MESSAGE",
        title=f"Nouveau message sur le Bug {str(bug.id)[:8]}",
        body=body,
        exclude_user_id=user.id,
        payload={
            "application_id": bug.release.application_id,
            "release_id": bug.release_id,
            "bug_id": str(bug.id),
            "message_id": str(message.id),
        },
    )

    return message


def bug_transition(db: Session, *, bug: BugReport, transition_name: str, user: User) -> BugReport:
    if transition_name == "resolve":
        check_is_project_admin(db, user=user, project=bug.release.application.project)
    else:
        check_is_project_member(db, user=user, project=bug.release.application.project)

    original = bug.status
    flow = BugReportFlow(bug)
    transition_fn = {"publish": flow.publish, "resolve": flow.resolve, "reopen": flow.reopen}.get(
        transition_name
    )
    if not transition_fn:
        raise AppError(
            f"Transition '{transition_name}' non trouvée.",
            ErrorCode.VALIDATION_ERROR,
        )

    transition_fn()
    with db.no_autoflush:
        changed = db.scalar(
            update(BugReport)
            .where(BugReport.id == bug.id, BugReport.status == original)
            .values(status=bug.status)
            .returning(BugReport.id)
        )
        db.refresh(bug)
    if changed is None:
        raise AppError("Issue changed. Refresh and try again.")

    if transition_name == "publish":
        body_limit = 100
        body = (
            f"{bug.description[:body_limit]}..."
            if len(bug.description) > body_limit
            else bug.description
        )
        notify_project_members(
            db,
            project_id=bug.release.application.project_id,
            type="NEW_BUG",
            title=f"Nouveau Bug {str(bug.id)[:8]}",
            body=body,
            exclude_user_id=user.id,
            payload={
                "application_id": bug.release.application_id,
                "release_id": bug.release_id,
                "bug_id": str(bug.id),
            },
        )

    return bug


def bug_find(db: Session, *, bug_id: uuid.UUID) -> BugReport:
    bug = db.execute(select(BugReport).where(BugReport.id == bug_id)).scalar_one_or_none()
    if not bug:
        raise AppError("Bug non trouvé.", ErrorCode.RESOURCE_NOT_FOUND)
    return bug


def bug_get(db: Session, *, user: User, bug_id: uuid.UUID) -> BugReport:
    bug = bug_find(db, bug_id=bug_id)
    check_is_project_member(db, user=user, project=bug.release.application.project)
    return bug


def bug_list(
    db: Session, *, limit: int, offset: int, user: User, release_id: int
) -> list[BugReport]:
    release = release_get(db, user=user, release_id=release_id)
    return list(
        db.execute(
            select(BugReport)
            .where(BugReport.release_id == release.id)
            .options(joinedload(BugReport.reporter), selectinload(BugReport.messages))
            .order_by(BugReport.created_at, BugReport.id)
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )


def bug_update(db: Session, *, user: User, bug_id: uuid.UUID, description: str | None) -> BugReport:
    bug = bug_get(db, user=user, bug_id=bug_id)
    if description is not None:
        bug.description = description
        db.flush()
    return bug


def bug_message_list(
    db: Session, *, limit: int, offset: int, user: User, bug_id: uuid.UUID
) -> list[BugMessage]:
    bug = bug_get(db, user=user, bug_id=bug_id)
    stmt = (
        select(BugMessage)
        .where(BugMessage.bug_id == bug.id)
        .options(joinedload(BugMessage.user))
        .order_by(BugMessage.created_at, BugMessage.id)
    )
    return list(db.execute(stmt.limit(limit).offset(offset)).scalars().all())
