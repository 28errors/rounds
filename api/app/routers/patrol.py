from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from redis import Redis
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.config import get_settings
from app.core.db import get_redis, get_session, utcnow
from app.core.events import publish
from app.core.security import get_current_user, require_role
from app.models.patrol import Checkpoint, Round, Route, RouteCheckpoint, Scan, Site
from app.models.user import User

router = APIRouter(tags=["patrol"])

DUPLICATE_WINDOW_SECONDS = 60
CLOCK_SKEW_SECONDS = 300


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class SiteRead(BaseModel):
    id: UUID
    name: str


class CheckpointRead(BaseModel):
    id: UUID
    name: str
    position: int


class RouteRead(BaseModel):
    id: UUID
    name: str
    interval_minutes: int
    grace_minutes: int
    checkpoints: list[CheckpointRead]


class RoundStart(BaseModel):
    route_id: UUID


class RoundRead(BaseModel):
    id: UUID
    route_id: UUID
    guard_id: UUID
    started_at: datetime
    due_by: datetime
    completed_at: datetime | None = None
    status: str


class ScanCreate(BaseModel):
    checkpoint_id: UUID
    scanned_at: datetime
    client_id: str = Field(min_length=8, max_length=64)


class ScanTokenCreate(BaseModel):
    qr_token: str = Field(min_length=8, max_length=128)
    scanned_at: datetime
    client_id: str = Field(min_length=8, max_length=64)


def _round_or_404(session: Session, round_id: UUID, user: User) -> Round:
    round_ = session.get(Round, round_id)
    if round_ is None or (user.role == "guard" and round_.guard_id != user.id):
        raise HTTPException(status_code=404, detail="round_not_found")
    return round_


def _round_body(round_: Round) -> RoundRead:
    return RoundRead(
        id=round_.id,
        route_id=round_.route_id,
        guard_id=round_.guard_id,
        started_at=_utc(round_.started_at),
        due_by=_utc(round_.due_by),
        completed_at=_utc(round_.completed_at) if round_.completed_at else None,
        status=round_.status,
    )


def _scan_body(scan: Scan) -> dict:
    return {
        "id": str(scan.id),
        "round_id": str(scan.round_id),
        "checkpoint_id": str(scan.checkpoint_id),
        "scanned_at": _utc(scan.scanned_at).isoformat(),
        "received_at": _utc(scan.received_at).isoformat(),
        "client_id": scan.client_id,
        "flags": list(scan.flags),
    }


@router.get("/sites", response_model=list[SiteRead])
def list_sites(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[Site]:
    return list(session.exec(select(Site).order_by(Site.name)).all())


@router.get("/sites/{site_id}/routes", response_model=list[RouteRead])
def list_site_routes(
    site_id: UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[RouteRead]:
    if session.get(Site, site_id) is None:
        raise HTTPException(status_code=404, detail="site_not_found")
    routes = session.exec(
        select(Route).where(Route.site_id == site_id).order_by(Route.name)
    ).all()
    result: list[RouteRead] = []
    for route in routes:
        rows = session.exec(
            select(RouteCheckpoint, Checkpoint)
            .join(Checkpoint, Checkpoint.id == RouteCheckpoint.checkpoint_id)
            .where(RouteCheckpoint.route_id == route.id)
            .order_by(RouteCheckpoint.position)
        ).all()
        result.append(
            RouteRead(
                id=route.id,
                name=route.name,
                interval_minutes=route.interval_minutes,
                grace_minutes=route.grace_minutes,
                checkpoints=[
                    CheckpointRead(id=checkpoint.id, name=checkpoint.name, position=link.position)
                    for link, checkpoint in rows
                ],
            )
        )
    return result


@router.post("/rounds", response_model=RoundRead, status_code=201)
def start_round(
    body: RoundStart,
    session: Session = Depends(get_session),
    redis_client: Redis = Depends(get_redis),
    user: User = Depends(require_role("guard")),
) -> RoundRead:
    route = session.get(Route, body.route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="route_not_found")
    started_at = utcnow()
    round_ = Round(
        route_id=route.id,
        guard_id=user.id,
        started_at=started_at,
        due_by=started_at + timedelta(minutes=route.interval_minutes),
        status="in_progress",
    )
    session.add(round_)
    session.commit()
    session.refresh(round_)
    links = session.exec(
        select(RouteCheckpoint)
        .where(RouteCheckpoint.route_id == route.id)
        .order_by(RouteCheckpoint.position)
    ).all()
    publish(
        redis_client,
        "round.started",
        {
            "round_id": str(round_.id),
            "route_id": str(route.id),
            "site_id": str(route.site_id),
            "guard_id": str(user.id),
            "interval_minutes": route.interval_minutes,
            "grace_minutes": route.grace_minutes,
            "due_at": _utc(round_.due_by).isoformat(),
            "checkpoints": [
                {"id": str(link.checkpoint_id), "position": link.position} for link in links
            ],
        },
    )
    return _round_body(round_)


ROUND_STATUSES = ("in_progress", "completed", "missed")


@router.get("/rounds/active")
def get_active_round(
    session: Session = Depends(get_session),
    user: User = Depends(require_role("guard")),
) -> dict:
    round_ = session.exec(
        select(Round)
        .where(Round.guard_id == user.id, Round.status == "in_progress")
        .order_by(Round.started_at.desc())
    ).first()
    if round_ is None:
        return {"round": None}
    scans = session.exec(
        select(Scan).where(Scan.round_id == round_.id).order_by(Scan.scanned_at)
    ).all()
    body = _round_body(round_).model_dump(mode="json")
    body["scans"] = [
        {
            "id": str(scan.id),
            "checkpoint_id": str(scan.checkpoint_id),
            "scanned_at": _utc(scan.scanned_at).isoformat(),
            "flags": list(scan.flags),
        }
        for scan in scans
    ]
    return {"round": body}


@router.get("/rounds")
def list_rounds(
    status: str | None = None,
    session: Session = Depends(get_session),
    user: User = Depends(require_role("supervisor", "admin")),
) -> list[dict]:
    if status is not None and status not in ROUND_STATUSES:
        raise HTTPException(status_code=422, detail="invalid_status")
    statement = select(Round).order_by(Round.started_at.desc())
    if status is not None:
        statement = statement.where(Round.status == status)
    rounds = list(session.exec(statement).all())

    counts: dict[UUID, int] = {}
    names: dict[UUID, str] = {}
    if rounds:
        rows = session.exec(
            select(Scan.round_id, func.count(Scan.id))
            .where(Scan.round_id.in_([round_.id for round_ in rounds]))
            .group_by(Scan.round_id)
        ).all()
        counts = {round_id: count for round_id, count in rows}
        guard_ids = {round_.guard_id for round_ in rounds}
        guards = session.exec(select(User).where(User.id.in_(guard_ids))).all()
        names = {guard.id: guard.name for guard in guards}

    items: list[dict] = []
    for round_ in rounds:
        item = _round_body(round_).model_dump(mode="json")
        item["guard_name"] = names.get(round_.guard_id)
        item["scan_count"] = counts.get(round_.id, 0)
        items.append(item)
    return items


@router.get("/rounds/{round_id}")
def get_round(
    round_id: UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    round_ = _round_or_404(session, round_id, user)
    scans = session.exec(
        select(Scan).where(Scan.round_id == round_.id).order_by(Scan.scanned_at)
    ).all()
    body = _round_body(round_).model_dump(mode="json")
    body["scans"] = [
        {
            "id": str(scan.id),
            "checkpoint_id": str(scan.checkpoint_id),
            "scanned_at": _utc(scan.scanned_at).isoformat(),
            "flags": list(scan.flags),
        }
        for scan in scans
    ]
    return body


def _checkpoint_or_404(session: Session, checkpoint_id: UUID) -> Checkpoint:
    checkpoint = session.get(Checkpoint, checkpoint_id)
    if checkpoint is None:
        raise HTTPException(status_code=404, detail="checkpoint_not_found")
    return checkpoint


def _checkpoint_by_token(session: Session, qr_token: str) -> Checkpoint:
    checkpoint = session.exec(select(Checkpoint).where(Checkpoint.qr_token == qr_token)).first()
    if checkpoint is None:
        raise HTTPException(status_code=404, detail="unknown_token")
    return checkpoint


def _record_scan(
    session: Session,
    redis_client: Redis,
    response: Response,
    round_: Round,
    resolve_checkpoint: Callable[[], Checkpoint],
    scanned_at: datetime,
    client_id: str,
) -> dict:
    replay = session.exec(select(Scan).where(Scan.client_id == client_id)).first()
    if replay is not None:
        response.status_code = 200
        response.headers["Idempotent-Replay"] = "true"
        return _scan_body(replay)

    if round_.status != "in_progress":
        raise HTTPException(status_code=409, detail="round_not_active")

    checkpoint = resolve_checkpoint()
    link = session.exec(
        select(RouteCheckpoint).where(
            RouteCheckpoint.route_id == round_.route_id,
            RouteCheckpoint.checkpoint_id == checkpoint.id,
        )
    ).first()
    if link is None:
        raise HTTPException(status_code=422, detail="checkpoint_not_on_route")

    scanned_at = _utc(scanned_at)
    existing = session.exec(select(Scan).where(Scan.round_id == round_.id)).all()

    for scan in existing:
        if scan.checkpoint_id != checkpoint.id:
            continue
        delta = abs((_utc(scan.scanned_at) - scanned_at).total_seconds())
        if delta <= DUPLICATE_WINDOW_SECONDS:
            response.status_code = 200
            return {"status": "duplicate_ignored", "scan_id": str(scan.id)}

    positions = {
        row.checkpoint_id: row.position
        for row in session.exec(
            select(RouteCheckpoint).where(RouteCheckpoint.route_id == round_.route_id)
        ).all()
    }
    flags: list[str] = []
    if any(positions.get(scan.checkpoint_id, 0) > link.position for scan in existing):
        flags.append("out_of_order")
    if abs((scanned_at - utcnow()).total_seconds()) > CLOCK_SKEW_SECONDS:
        flags.append("clock_skew")

    scan = Scan(
        round_id=round_.id,
        checkpoint_id=checkpoint.id,
        scanned_at=scanned_at,
        client_id=client_id,
        flags=flags,
    )
    session.add(scan)
    try:
        session.commit()
    except IntegrityError:
        # same client_id twice: the loser replays the first response
        session.rollback()
        winner = session.exec(select(Scan).where(Scan.client_id == client_id)).first()
        if winner is None:
            raise
        response.status_code = 200
        response.headers["Idempotent-Replay"] = "true"
        return _scan_body(winner)
    session.refresh(scan)
    publish(
        redis_client,
        "checkpoint.scanned",
        {
            "scan_id": str(scan.id),
            "round_id": str(round_.id),
            "checkpoint_id": str(scan.checkpoint_id),
            "guard_id": str(round_.guard_id),
            "scanned_at": _utc(scan.scanned_at).isoformat(),
            "flags": list(scan.flags),
        },
    )
    return _scan_body(scan)


@router.get("/dev/rounds/{round_id}/tokens")
def dev_round_tokens(
    round_id: UUID,
    session: Session = Depends(get_session),
    user: User = Depends(require_role("guard")),
) -> list[dict]:
    if not get_settings().dev_scan_helpers:
        raise HTTPException(status_code=404, detail="not_found")
    round_ = _round_or_404(session, round_id, user)
    rows = session.exec(
        select(RouteCheckpoint, Checkpoint)
        .join(Checkpoint, Checkpoint.id == RouteCheckpoint.checkpoint_id)
        .where(RouteCheckpoint.route_id == round_.route_id)
        .order_by(RouteCheckpoint.position)
    ).all()
    scanned = {
        scan.checkpoint_id
        for scan in session.exec(select(Scan).where(Scan.round_id == round_.id)).all()
    }
    return [
        {
            "id": str(checkpoint.id),
            "name": checkpoint.name,
            "position": link.position,
            "qr_token": checkpoint.qr_token,
            "scanned": checkpoint.id in scanned,
        }
        for link, checkpoint in rows
    ]


@router.post("/rounds/{round_id}/scans", response_model=None, status_code=201)
def create_scan(
    round_id: UUID,
    body: ScanCreate,
    response: Response,
    session: Session = Depends(get_session),
    redis_client: Redis = Depends(get_redis),
    user: User = Depends(require_role("guard")),
) -> dict:
    round_ = _round_or_404(session, round_id, user)
    return _record_scan(
        session,
        redis_client,
        response,
        round_,
        lambda: _checkpoint_or_404(session, body.checkpoint_id),
        body.scanned_at,
        body.client_id,
    )


@router.post("/rounds/{round_id}/scan-token", response_model=None, status_code=201)
def create_scan_by_token(
    round_id: UUID,
    body: ScanTokenCreate,
    response: Response,
    session: Session = Depends(get_session),
    redis_client: Redis = Depends(get_redis),
    user: User = Depends(require_role("guard")),
) -> dict:
    round_ = _round_or_404(session, round_id, user)
    return _record_scan(
        session,
        redis_client,
        response,
        round_,
        lambda: _checkpoint_by_token(session, body.qr_token),
        body.scanned_at,
        body.client_id,
    )


@router.post("/rounds/{round_id}/complete", response_model=RoundRead)
def complete_round(
    round_id: UUID,
    session: Session = Depends(get_session),
    redis_client: Redis = Depends(get_redis),
    user: User = Depends(require_role("guard")),
) -> RoundRead:
    round_ = _round_or_404(session, round_id, user)
    if round_.status != "in_progress":
        raise HTTPException(status_code=409, detail="round_not_active")
    round_.completed_at = utcnow()
    round_.status = "completed"
    session.add(round_)
    session.commit()
    session.refresh(round_)
    publish(
        redis_client,
        "round.completed",
        {
            "round_id": str(round_.id),
            "route_id": str(round_.route_id),
            "guard_id": str(round_.guard_id),
            "completed_at": _utc(round_.completed_at).isoformat(),
        },
    )
    return _round_body(round_)
