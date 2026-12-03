from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from redis import Redis
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.audit import add_audit
from app.core.db import get_redis, get_session, utcnow
from app.core.events import publish
from app.core.security import get_current_user, require_role
from app.models import Alarm, Incident, IncidentNote, Site, User

router = APIRouter(tags=["incidents"])

SUPERVISOR_ROLES = ("supervisor", "admin")


class IncidentCreate(BaseModel):
    site_id: UUID
    category: str = Field(min_length=1, max_length=100)
    severity: str = Field(min_length=1, max_length=100)
    occurred_at: datetime
    body: str = Field(min_length=1, max_length=2000)
    client_id: str = Field(min_length=8, max_length=64)


class IncidentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    site_id: UUID
    reporter_id: UUID
    category: str
    severity: str
    occurred_at: datetime
    body: str
    client_id: str
    created_at: datetime


class NoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    author_id: UUID
    body: str
    created_at: datetime


class NoteCreated(NoteRead):
    incident_id: UUID


class IncidentDetail(IncidentRead):
    notes: list[NoteRead]


class NoteCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class AlarmCreate(BaseModel):
    site_id: UUID
    level: str = Field(min_length=1, max_length=50)
    category: str | None = Field(default=None, max_length=100)


class AlarmRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    site_id: UUID
    raised_by: UUID | None
    level: str
    category: str | None
    raised_at: datetime
    acknowledged_by: UUID | None
    acknowledged_at: datetime | None
    status: str


def _require_site(session: Session, site_id: UUID) -> None:
    if session.get(Site, site_id) is None:
        raise HTTPException(status_code=404, detail="site_not_found")


@router.post("/incidents", response_model=IncidentRead, status_code=201)
def create_incident(
    payload: IncidentCreate,
    response: Response,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    redis: Redis = Depends(get_redis),
) -> Incident:
    _require_site(session, payload.site_id)
    existing = session.exec(
        select(Incident).where(Incident.client_id == payload.client_id)
    ).first()
    if existing is not None:
        response.status_code = 200
        response.headers["Idempotent-Replay"] = "true"
        return existing
    incident = Incident(reporter_id=user.id, **payload.model_dump())
    session.add(incident)
    try:
        session.commit()
    except IntegrityError:
        # Two concurrent requests with the same client_id: the loser replays.
        session.rollback()
        winner = session.exec(
            select(Incident).where(Incident.client_id == payload.client_id)
        ).first()
        if winner is None:
            raise
        response.status_code = 200
        response.headers["Idempotent-Replay"] = "true"
        return winner
    session.refresh(incident)
    publish(
        redis,
        "incident.created",
        {
            "incident_id": incident.id,
            "site_id": incident.site_id,
            "reporter_id": incident.reporter_id,
            "category": incident.category,
            "severity": incident.severity,
            "occurred_at": incident.occurred_at,
        },
    )
    return incident


@router.get("/incidents", response_model=list[IncidentRead])
def list_incidents(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[Incident]:
    query = select(Incident).order_by(Incident.created_at.desc())
    if user.role not in SUPERVISOR_ROLES:
        query = query.where(Incident.reporter_id == user.id)
    return list(session.exec(query).all())


@router.get("/incidents/{incident_id}", response_model=IncidentDetail)
def get_incident(
    incident_id: UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> IncidentDetail:
    incident = session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident_not_found")
    if user.role not in SUPERVISOR_ROLES and incident.reporter_id != user.id:
        raise HTTPException(status_code=404, detail="incident_not_found")
    notes = session.exec(
        select(IncidentNote)
        .where(IncidentNote.incident_id == incident.id)
        .order_by(IncidentNote.created_at.asc())
    ).all()
    return IncidentDetail(
        **IncidentRead.model_validate(incident).model_dump(),
        notes=[NoteRead.model_validate(note) for note in notes],
    )


@router.post(
    "/incidents/{incident_id}/notes", response_model=NoteCreated, status_code=201
)
def add_incident_note(
    incident_id: UUID,
    payload: NoteCreate,
    user: User = Depends(require_role(*SUPERVISOR_ROLES)),
    session: Session = Depends(get_session),
) -> IncidentNote:
    if session.get(Incident, incident_id) is None:
        raise HTTPException(status_code=404, detail="incident_not_found")
    note = IncidentNote(incident_id=incident_id, author_id=user.id, body=payload.body)
    session.add(note)
    session.commit()
    session.refresh(note)
    return note


@router.post("/alarms", response_model=AlarmRead, status_code=201)
def raise_alarm(
    payload: AlarmCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    redis: Redis = Depends(get_redis),
) -> Alarm:
    _require_site(session, payload.site_id)
    alarm = Alarm(
        site_id=payload.site_id,
        raised_by=user.id,
        level=payload.level,
        category=payload.category,
        raised_at=utcnow(),
        status="raised",
    )
    session.add(alarm)
    session.commit()
    session.refresh(alarm)
    publish(
        redis,
        "alarm.raised",
        {
            "alarm_id": alarm.id,
            "site_id": alarm.site_id,
            "level": alarm.level,
            "raised_by": alarm.raised_by,
        },
    )
    return alarm


@router.get("/alarms", response_model=list[AlarmRead])
def list_alarms(
    user: User = Depends(require_role(*SUPERVISOR_ROLES)),
    session: Session = Depends(get_session),
) -> list[Alarm]:
    return list(session.exec(select(Alarm).order_by(Alarm.raised_at.desc())).all())


@router.post("/alarms/{alarm_id}/ack", response_model=AlarmRead)
def acknowledge_alarm(
    alarm_id: UUID,
    user: User = Depends(require_role(*SUPERVISOR_ROLES)),
    session: Session = Depends(get_session),
    redis: Redis = Depends(get_redis),
) -> Alarm:
    alarm = session.get(Alarm, alarm_id)
    if alarm is None:
        raise HTTPException(status_code=404, detail="alarm_not_found")
    acknowledged_at = utcnow()
    # First ack wins: the WHERE clause is the lock, so a second supervisor updates no rows
    # and lands in the audit trail instead of overwriting the first acknowledgement.
    result = session.exec(
        sa.update(Alarm)
        .where(Alarm.id == alarm_id, Alarm.acknowledged_by.is_(None))
        .values(
            acknowledged_by=user.id,
            acknowledged_at=acknowledged_at,
            status="acknowledged",
        )
    )
    if result.rowcount == 0:
        add_audit(
            session,
            actor_id=user.id,
            action="alarm.ack_lost",
            entity="alarm",
            entity_id=alarm_id,
            details={"actor": str(user.id)},
        )
        session.commit()
        raise HTTPException(status_code=409, detail="already_acknowledged")
    session.commit()
    session.refresh(alarm)
    publish(
        redis,
        "alarm.acknowledged",
        {
            "alarm_id": alarm.id,
            "acknowledged_by": alarm.acknowledged_by,
            "acknowledged_at": alarm.acknowledged_at,
        },
    )
    return alarm
