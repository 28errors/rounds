from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from sqlmodel import select

from app.core.security import require_role
from app.models.audit import AuditLog
from app.models.user import User
from app.routers.auth import router as auth_router


def _client(make_app) -> TestClient:
    return TestClient(make_app(auth_router))


def test_login_success(make_app, make_user):
    user = make_user(password="Passw0rd!")
    client = _client(make_app)

    response = client.post("/auth/login", json={"email": user.email, "password": "Passw0rd!"})

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"] == {
        "id": str(user.id),
        "name": user.name,
        "email": user.email,
        "role": user.role,
    }
    assert "password_hash" not in response.text

    cookie = response.headers["set-cookie"].lower()
    assert "refresh_token=" in cookie
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=lax" in cookie
    assert "path=/auth" in cookie


def test_login_normalizes_email(make_app, make_user):
    user = make_user()
    client = _client(make_app)

    response = client.post(
        "/auth/login", json={"email": f"  {user.email.upper()} ", "password": "Passw0rd!"}
    )

    assert response.status_code == 200


def test_login_wrong_password(make_app, make_user):
    user = make_user()
    client = _client(make_app)

    response = client.post("/auth/login", json={"email": user.email, "password": "wrong-pass"})

    assert response.status_code == 401
    assert response.json() == {"detail": "invalid_credentials"}


def test_login_unknown_email_matches_wrong_password(make_app, make_user):
    user = make_user()
    client = _client(make_app)

    known = client.post("/auth/login", json={"email": user.email, "password": "wrong-pass"})
    unknown = client.post(
        "/auth/login", json={"email": "nobody@example.invalid", "password": "wrong-pass"}
    )

    assert unknown.status_code == 401
    assert unknown.json()["detail"] == known.json()["detail"] == "invalid_credentials"


def test_me_requires_token(make_app, make_user, auth_headers):
    user = make_user()
    client = _client(make_app)

    ok = client.get("/auth/me", headers=auth_headers(user))
    assert ok.status_code == 200
    assert ok.json() == {
        "id": str(user.id),
        "name": user.name,
        "email": user.email,
        "role": user.role,
    }

    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_role_guard(make_app, make_user, auth_headers):
    guarded = APIRouter(prefix="/probe")

    @guarded.get("/supervisor-only")
    def supervisor_only(user: User = Depends(require_role("supervisor"))) -> dict[str, str]:
        return {"id": str(user.id)}

    client = TestClient(make_app(guarded))
    guard = make_user(role="guard")
    supervisor = make_user(role="supervisor")

    assert client.get("/probe/supervisor-only", headers=auth_headers(guard)).status_code == 403
    assert client.get("/probe/supervisor-only", headers=auth_headers(supervisor)).status_code == 200


def test_login_audit_rows(make_app, make_user, db):
    user = make_user()
    client = _client(make_app)

    client.post("/auth/login", json={"email": user.email, "password": "Passw0rd!"})
    client.post("/auth/login", json={"email": user.email, "password": "wrong-pass"})

    success = db.exec(select(AuditLog).where(AuditLog.action == "login.success")).all()
    failed = db.exec(select(AuditLog).where(AuditLog.action == "login.failed")).all()

    assert len(success) == 1
    assert success[0].entity == "user"
    assert success[0].entity_id == user.id
    assert len(failed) == 1
    assert failed[0].details["email"] == user.email
    assert "password" not in failed[0].details
