from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.errors import AppErrorRoute
from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.notifications import application as notification_service
from app.schemas.notification import BulkMarkReadInput, CountOut, NotificationOut

router = APIRouter(prefix="/api/notifications", tags=["notifications"], route_class=AppErrorRoute)


@router.get("/", response_model=list[NotificationOut])
def list_notifications(
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> list[NotificationOut]:
    rows = notification_service.notification_list(db, limit=limit, offset=offset, user=user)
    actionable = notification_service.actionable_ids(db, rows)
    return [
        NotificationOut(
            id=n.id,
            type=n.type,
            title=n.title,
            body=n.body,
            payload=n.payload,
            read_at=n.read_at,
            created_at=n.created_at,
            is_actionable=n.id in actionable,
        )
        for n in rows
    ]


@router.post("/{notification_id}/mark_as_read/", status_code=status.HTTP_204_NO_CONTENT)
def mark_as_read(
    notification_id: UUID,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> None:
    notification_service.notification_mark_as_read(db, user=user, notification_id=notification_id)


@router.post("/bulk_mark_as_read/", response_model=CountOut)
def bulk_mark_as_read(
    data: BulkMarkReadInput,
    user: User = Depends(get_current_user, scope="function"),
    db: Session = Depends(get_db, scope="function"),
) -> CountOut:
    count = notification_service.notification_bulk_mark_as_read(
        db, user=user, notification_ids=data.notification_ids
    )
    return CountOut(count=count)
