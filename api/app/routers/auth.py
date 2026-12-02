import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from redis import Redis
from sqlmodel import Session, select

from app.core.audit import add_audit
from app.core.config import get_settings
from app.core.db import get_redis, get_session, utcnow
from app.core.rate_limit import check_login_rate
from app.core.security import create_access_token, get_current_user, verify_password
from app.models.user import RefreshSession, User

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class UserRead(BaseModel):
    id: UUID
    name: str
    email: str
    role: str

    @classmethod
    def from_user(cls, user: User) -> "UserRead":
        return cls(id=user.id, name=user.name, email=user.email, role=user.role)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _set_refresh_cookie(response: Response, token: str, days: int) -> None:
    response.set_cookie(
        "refresh_token",
        token,
        max_age=days * 86400,
        path="/auth",
        httponly=True,
        secure=get_settings().cookie_secure,
        samesite="lax",
    )


def _rotate(
    session: Session,
    user_id: UUID,
    session_id: UUID,
    rotated_from: UUID | None,
    days: int,
) -> str:
    secret = secrets.token_urlsafe(32)
    session.add(
        RefreshSession(
            user_id=user_id,
            session_id=session_id,
            token_hash=_hash_token(secret),
            rotated_from=rotated_from,
            expires_at=utcnow() + timedelta(days=days),
        )
    )
    session.flush()
    return secret


def _revoke_chain(session: Session, session_id: UUID) -> None:
    now = utcnow()
    rows = session.exec(select(RefreshSession).where(RefreshSession.session_id == session_id)).all()
    for row in rows:
        if row.revoked_at is None:
            row.revoked_at = now
            session.add(row)


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    redis: Redis = Depends(get_redis),
) -> TokenResponse:
    settings = get_settings()
    email = payload.email.strip().lower()
    ip = _client_ip(request)

    if not check_login_rate(redis, email, ip, settings.login_rate_limit_per_minute):
        add_audit(
            session,
            None,
            "login.rate_limited",
            entity="user",
            entity_id=None,
            details={"email": email, "ip": ip},
        )
        session.commit()
        raise HTTPException(status_code=429, detail="too_many_attempts")

    user = session.exec(select(User).where(User.email == email)).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        add_audit(
            session,
            None,
            "login.failed",
            entity="user",
            entity_id=None,
            details={"email": email, "ip": ip},
        )
        session.commit()
        raise HTTPException(status_code=401, detail="invalid_credentials")

    access_token = create_access_token(user)
    secret = _rotate(session, user.id, uuid4(), None, settings.refresh_session_days)
    add_audit(
        session,
        user.id,
        "login.success",
        entity="user",
        entity_id=user.id,
        details={"ip": ip},
    )
    session.commit()
    _set_refresh_cookie(response, secret, settings.refresh_session_days)
    return TokenResponse(access_token=access_token, user=UserRead.from_user(user))


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> TokenResponse:
    settings = get_settings()
    presented = request.cookies.get("refresh_token")
    if not presented:
        raise HTTPException(status_code=401, detail="missing_refresh_token")

    row = session.exec(
        select(RefreshSession).where(RefreshSession.token_hash == _hash_token(presented))
    ).first()
    if row is None:
        raise HTTPException(status_code=401, detail="invalid_refresh_token")

    if row.revoked_at is not None or row.consumed_at is not None:
        _revoke_chain(session, row.session_id)
        add_audit(
            session,
            row.user_id,
            "refresh.reuse_detected",
            entity="user",
            entity_id=row.user_id,
        )
        session.commit()
        raise HTTPException(status_code=401, detail="refresh_reuse_detected")

    if _aware(row.expires_at) < utcnow():
        raise HTTPException(status_code=401, detail="refresh_expired")

    user = session.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="invalid_refresh_token")

    row.consumed_at = utcnow()
    session.add(row)
    secret = _rotate(session, row.user_id, row.session_id, row.id, settings.refresh_session_days)
    session.commit()
    _set_refresh_cookie(response, secret, settings.refresh_session_days)
    return TokenResponse(access_token=create_access_token(user), user=UserRead.from_user(user))


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Response:
    presented = request.cookies.get("refresh_token")
    if presented:
        row = session.exec(
            select(RefreshSession).where(RefreshSession.token_hash == _hash_token(presented))
        ).first()
        if row is not None:
            _revoke_chain(session, row.session_id)
    add_audit(session, user.id, "logout", entity="user", entity_id=user.id)
    session.commit()
    return Response(status_code=204)


@router.get("/me", response_model=UserRead)
def me(user: User = Depends(get_current_user)) -> UserRead:
    return UserRead.from_user(user)
