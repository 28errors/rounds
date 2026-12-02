from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from redis import Redis
from sqlmodel import Session, select

from app.core.config import get_settings
from app.core.db import get_session, utcnow
from app.core.security import get_current_user
from app.models.notification import Notification
from app.models.user import User

router = APIRouter(tags=["notifications"])

UserRole = Literal["guard", "supervisor", "admin"]


def get_worker_token() -> str:
    return get_settings().worker_token


def require_worker(request: Request, token: str = Depends(get_worker_token)) -> None:
    if not token or request.headers.get("X-Internal-Token") != token:
        raise HTTPException(status_code=401, detail="internal_unauthorized")


class NotificationCreate(BaseModel):
    user_id: UUID
    kind: str = Field(min_length=1, max_length=50)
    body: str = Field(min_length=1, max_length=500)
    entity: str = Field(min_length=1, max_length=50)
    entity_id: UUID | None = None


class NotificationRead(BaseModel):
    id: UUID
    user_id: UUID
    kind: str
    body: str
    entity: str
    entity_id: UUID | None
    created_at: datetime
    read_at: datetime | None


class WorkerUserRead(BaseModel):
    id: UUID
    name: str
    role: str


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _body(notification: Notification) -> NotificationRead:
    return NotificationRead(
        id=notification.id,
        user_id=notification.user_id,
        kind=notification.kind,
        body=notification.body,
        entity=notification.entity,
        entity_id=notification.entity_id,
        created_at=_utc(notification.created_at),
        read_at=_utc(notification.read_at) if notification.read_at else None,
    )


@router.post(
    "/internal/notifications",
    response_model=NotificationRead,
    status_code=201,
    dependencies=[Depends(require_worker)],
)
def create_notification(
    body: NotificationCreate,
    session: Session = Depends(get_session),
) -> NotificationRead:
    if session.get(User, body.user_id) is None:
        raise HTTPException(status_code=404, detail="user_not_found")
    notification = Notification(**body.model_dump())
    session.add(notification)
    session.commit()
    session.refresh(notification)
    return _body(notification)


@router.get(
    "/internal/users",
    response_model=list[WorkerUserRead],
    dependencies=[Depends(require_worker)],
)
def list_users_by_role(role: str, session: Session = Depends(get_session)) -> list[WorkerUserRead]:
    if role not in ("guard", "supervisor", "admin"):
        raise HTTPException(status_code=422, detail="invalid_role")
    users = session.exec(select(User).where(User.role == role).order_by(User.name)).all()
    return [WorkerUserRead(id=user.id, name=user.name, role=user.role) for user in users]


@router.get("/notifications", response_model=list[NotificationRead])
def list_notifications(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[NotificationRead]:
    rows = session.exec(
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
    ).all()
    return [_body(row) for row in rows]


@router.post("/notifications/{notification_id}/read", status_code=204)
def mark_read(
    notification_id: UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> None:
    notification = session.get(Notification, notification_id)
    if notification is None or notification.user_id != user.id:
        raise HTTPException(status_code=404, detail="notification_not_found")
    if notification.read_at is None:
        notification.read_at = utcnow()
        session.add(notification)
        session.commit()
    return None
