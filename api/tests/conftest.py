import os
from uuid import uuid4

os.environ.setdefault("JWT_SECRET", "test-secret")

import fakeredis
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.db import get_redis, get_session
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import User


@pytest.fixture(name="engine")
def engine_fixture():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    SQLModel.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(name="db")
def db_fixture(engine):
    with Session(engine) as session:
        yield session


@pytest.fixture(name="fake_redis")
def fake_redis_fixture():
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture(name="make_app")
def make_app_fixture(db, fake_redis):
    def factory(*routers: APIRouter) -> FastAPI:
        application = create_app(routers)
        application.dependency_overrides[get_session] = lambda: db
        application.dependency_overrides[get_redis] = lambda: fake_redis
        return application

    return factory


@pytest.fixture(name="client")
def client_fixture(make_app):
    with TestClient(make_app()) as test_client:
        yield test_client


@pytest.fixture(name="make_user")
def make_user_fixture(db):
    def factory(role: str = "guard", password: str = "Passw0rd!") -> User:
        user = User(
            name="Test User",
            email=f"{uuid4().hex}@example.invalid",
            password_hash=hash_password(password),
            role=role,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    return factory


@pytest.fixture(name="auth_headers")
def auth_headers_fixture():
    def factory(user: User) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(user)}"}

    return factory
