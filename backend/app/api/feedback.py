from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.errors import AppErrorRoute
from app.database import get_db
from app.dependencies import get_current_user
from app.distribution import application as binary_service
from app.feedback import application as feedback
from app.models.binary import BugMessage, BugReport
from app.models.user import User
from app.schemas.binary import (
    BugMessageInput,
    BugMessageOut,
    BugReportInput,
    BugReportOut,
    BugReportPatchInput,
    UserRef,
)

router = APIRouter(prefix="/api/binaries", tags=["binaries"], route_class=AppErrorRoute)


def _user_ref(u: User) -> UserRef:
    return UserRef(id=u.id, email=u.email, first_name=u.first_name, last_name=u.last_name)


def _bug_out(b: BugReport) -> BugReportOut:
    return BugReportOut(
        id=b.id,
        release=b.release_id,
        reporter=_user_ref(b.reporter) if b.reporter else None,
        description=b.description,
        status=b.status,
        status_display=b.status,
        messages_count=len(b.messages),
        created_at=b.created_at,
    )


def _message_out(m: BugMessage) -> BugMessageOut:
    return BugMessageOut(
        id=m.id, user=_user_ref(m.user) if m.user else None, text=m.text, created_at=m.created_at
    )


# --- Bugs ---


@router.get("/releases/{release_id}/bugs/", response_model=list[BugReportOut])
def list_bugs(
    release_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BugReportOut]:
    return [_bug_out(b) for b in feedback.bug_list(db, user=user, release_id=release_id)]


@router.post(
    "/releases/{release_id}/bugs/", response_model=BugReportOut, status_code=status.HTTP_201_CREATED
)
def create_bug(
    release_id: int,
    data: BugReportInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BugReportOut:
    release = binary_service.release_find(db, release_id=release_id)
    bug = feedback.bug_create(db, user=user, release=release, description=data.description)
    return _bug_out(bug)


@router.get("/bugs/{bug_id}/", response_model=BugReportOut)
def get_bug(
    bug_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BugReportOut:
    return _bug_out(feedback.bug_get(db, user=user, bug_id=bug_id))


@router.patch("/bugs/{bug_id}/", response_model=BugReportOut)
def patch_bug(
    bug_id: uuid.UUID,
    data: BugReportPatchInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BugReportOut:
    bug = feedback.bug_update(db, user=user, bug_id=bug_id, description=data.description)
    return _bug_out(bug)


@router.post("/bugs/{bug_id}/transitions/{transition}/", response_model=BugReportOut)
def transition_bug(
    bug_id: uuid.UUID,
    transition: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BugReportOut:
    bug = feedback.bug_find(db, bug_id=bug_id)
    bug = feedback.bug_transition(db, bug=bug, transition_name=transition, user=user)
    return _bug_out(bug)


@router.get("/bugs/{bug_id}/messages/", response_model=list[BugMessageOut])
def list_bug_messages(
    bug_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BugMessageOut]:
    return [_message_out(m) for m in feedback.bug_message_list(db, user=user, bug_id=bug_id)]


@router.post(
    "/bugs/{bug_id}/messages/", response_model=BugMessageOut, status_code=status.HTTP_201_CREATED
)
def create_bug_message(
    bug_id: uuid.UUID,
    data: BugMessageInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BugMessageOut:
    bug = feedback.bug_find(db, bug_id=bug_id)
    return _message_out(feedback.bug_message_create(db, bug=bug, user=user, text=data.text))
