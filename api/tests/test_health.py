from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.core.db import get_redis, get_session


def test_healthz_ok(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_ok(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"db": "ok", "redis": "ok"}


def test_readyz_reports_redis_failure(make_app):
    class BrokenRedis:
        def ping(self):
            raise ConnectionError("redis down")

    application = make_app()
    application.dependency_overrides[get_redis] = lambda: BrokenRedis()
    with TestClient(application) as test_client:
        response = test_client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"db": "ok", "redis": "error"}


def test_readyz_reports_db_failure(make_app):
    class BrokenSession:
        def execute(self, *args, **kwargs):
            raise RuntimeError("db down")

    application = make_app(APIRouter())
    application.dependency_overrides[get_session] = lambda: BrokenSession()
    with TestClient(application) as test_client:
        response = test_client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"db": "error", "redis": "ok"}
