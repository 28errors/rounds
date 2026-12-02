import hashlib
from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlmodel import select

from app.core.db import utcnow
from app.models.user import RefreshSession
from app.routers.auth import router as auth_router


def _token(response) -> str:
    return response.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]


def _client(make_app) -> TestClient:
    return TestClient(make_app(auth_router))


def _refresh(client: TestClient, token: str):
    client.cookies.clear()
    return client.post("/auth/refresh", headers={"Cookie": f"refresh_token={token}"})


def _login(client: TestClient, email: str, password: str = "Passw0rd!"):
    return client.post("/auth/login", json={"email": email, "password": password})


def test_refresh_rotates_and_revokes_chain_on_reuse(make_app, make_user, db):
    user = make_user()
    client = _client(make_app)

    first = _login(client, user.email)
    assert first.status_code == 200
    old_token = _token(first)

    second = _refresh(client, old_token)
    assert second.status_code == 200
    new_token = _token(second)
    assert new_token != old_token
    assert second.json()["user"]["id"] == str(user.id)

    replay = _refresh(client, old_token)
    assert replay.status_code == 401
    assert replay.json() == {"detail": "refresh_reuse_detected"}

    after_replay = _refresh(client, new_token)
    assert after_replay.status_code == 401

    rows = db.exec(select(RefreshSession).where(RefreshSession.user_id == user.id)).all()
    assert len(rows) == 2
    assert {row.session_id for row in rows} == {rows[0].session_id}
    assert all(row.revoked_at is not None for row in rows)


def test_refresh_missing_and_unknown_token(make_app, make_user):
    make_user()
    client = _client(make_app)

    client.cookies.clear()
    missing = client.post("/auth/refresh")
    assert missing.status_code == 401
    assert missing.json() == {"detail": "missing_refresh_token"}

    unknown = _refresh(client, "not-a-real-token")
    assert unknown.status_code == 401
    assert unknown.json() == {"detail": "invalid_refresh_token"}


def test_refresh_expired_row(make_app, make_user, db):
    user = make_user()
    client = _client(make_app)

    secret = "expired-secret"
    db.add(
        RefreshSession(
            user_id=user.id,
            session_id=uuid4(),
            token_hash=hashlib.sha256(secret.encode()).hexdigest(),
            expires_at=utcnow() - timedelta(days=1),
        )
    )
    db.commit()

    response = _refresh(client, secret)

    assert response.status_code == 401
    assert response.json() == {"detail": "refresh_expired"}


def test_logout_revokes_session_cookie(make_app, make_user):
    user = make_user()
    client = _client(make_app)

    login = _login(client, user.email)
    token = _token(login)
    access = login.json()["access_token"]

    client.cookies.clear()
    logout = client.post(
        "/auth/logout",
        headers={"Authorization": f"Bearer {access}", "Cookie": f"refresh_token={token}"},
    )
    assert logout.status_code == 204

    after = _refresh(client, token)
    assert after.status_code == 401


def test_logout_requires_access_token(make_app, make_user):
    user = make_user()
    client = _client(make_app)

    login = _login(client, user.email)
    client.cookies.clear()
    response = client.post(
        "/auth/logout", headers={"Cookie": f"refresh_token={_token(login)}"}
    )

    assert response.status_code == 401


def test_login_rate_limit(make_app, make_user, fake_redis):
    user = make_user()
    client = _client(make_app)

    for _ in range(5):
        assert _login(client, user.email, "wrong-pass").status_code == 401

    sixth = _login(client, user.email, "wrong-pass")
    assert sixth.status_code == 429
    assert sixth.json() == {"detail": "too_many_attempts"}
    assert fake_redis.get(f"login:rate:{user.email}:testclient") == "6"

    allowed = _login(client, user.email)
    assert allowed.status_code == 429
