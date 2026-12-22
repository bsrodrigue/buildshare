from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.notification import Notification
from app.models.project import UserProjectProfile


def notify_project_members(
    db: Session,
    *,
    project_id: int,
    type: str,
    title: str,
    body: str = "",
    payload: dict | None = None,
    exclude_user_id: int | None = None,
) -> None:
    stmt = select(UserProjectProfile).where(UserProjectProfile.project_id == project_id)
    members = list(db.execute(stmt).scalars().all())

    notifications = []
    for member in members:
        if exclude_user_id and member.user_id == exclude_user_id:
            continue
        notifications.append(
            Notification(
                user_id=member.user_id,
                type=type,
                title=title,
                body=body,
                payload=payload or {},
            )
        )

    if notifications:
        for n in notifications:
            db.add(n)
        db.flush()


def notification_create(
    db: Session,
    *,
    user_id: int,
    type: str,
    title: str,
    body: str = "",
    payload: dict | None = None,
) -> Notification:
    notification = Notification(
        user_id=user_id,
        type=type,
        title=title,
        body=body,
        payload=payload or {},
    )
    db.add(notification)
    db.flush()
    return notification
