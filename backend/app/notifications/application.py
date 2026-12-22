from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.libs.errors import AppError, ErrorCode
from app.models.notification import Notification
from app.models.user import User
from app.projects.application import pending_invitations


def notification_list(db: Session, *, limit: int, offset: int, user: User) -> list[Notification]:
    stmt = (
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc(), Notification.id)
    )
    return list(db.execute(stmt.limit(limit).offset(offset)).scalars().all())


def actionable_ids(db: Session, notifications: list[Notification]) -> set[UUID]:
    invites = {
        n.id: UUID(n.payload["invitation_id"])
        for n in notifications
        if n.type == "PROJECT_INVITATION" and n.payload and n.payload.get("invitation_id")
    }
    pending = pending_invitations(db, list(invites.values()))
    return {key for key, value in invites.items() if value in pending}


def notification_mark_as_read(db: Session, *, user: User, notification_id: UUID) -> Notification:
    notification = db.execute(
        select(Notification).where(
            Notification.id == notification_id, Notification.user_id == user.id
        )
    ).scalar_one_or_none()
    if not notification:
        raise AppError("Notification non trouvée.", ErrorCode.RESOURCE_NOT_FOUND)
    notification.read_at = datetime.now(UTC)
    db.flush()
    return notification


def notification_bulk_mark_as_read(db: Session, *, user: User, notification_ids: list[UUID]) -> int:
    stmt = (
        update(Notification)
        .where(
            Notification.user_id == user.id,
            Notification.id.in_(notification_ids),
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    return len(db.scalars(stmt.returning(Notification.id)).all())
