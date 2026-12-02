import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.models.patrol import Checkpoint, Route, RouteCheckpoint, Site
from app.routers.notifications import get_worker_token
from app.routers.notifications import router as notifications_router
from app.routers.patrol import router as patrol_router

INTERNAL = {"X-Internal-Token": "test-worker-token"}


@pytest.fixture(name="api")
def api_fixture(make_app):
    with TestClient(make_app(patrol_router, notifications_router)) as test_client:
        yield test_client


@pytest.fixture(name="internal")
def internal_fixture(make_app):
    application = make_app(patrol_router, notifications_router)
    application.dependency_overrides[get_worker_token] = lambda: "test-worker-token"
    with TestClient(application) as test_client:
        yield test_client


def payload(user, body="Round missed", kind="round_missed", entity="round", entity_id=None) -> dict:
    return {
        "user_id": str(user.id),
        "kind": kind,
        "body": body,
        "entity": entity,
        "entity_id": str(entity_id) if entity_id else None,
    }


def test_internal_auth_boundary(api, internal, make_user):
    user = make_user("supervisor")

    assert api.post("/internal/notifications", json=payload(user), headers=INTERNAL).status_code == 401
    assert internal.post("/internal/notifications", json=payload(user)).status_code == 401
    assert (
        internal.post(
            "/internal/notifications",
            json=payload(user),
            headers={"X-Internal-Token": "wrong"},
        ).status_code
        == 401
    )
    assert internal.post("/internal/notifications", json=payload(user), headers=INTERNAL).status_code == 201
    assert internal.get("/internal/users", params={"role": "supervisor"}).status_code == 401


def test_create_notification(internal, make_user):
    user = make_user("supervisor")
    entity_id = uuid4()

    created = internal.post(
        "/internal/notifications",
        json=payload(user, body="Checkpoints skipped", kind="round_missed", entity_id=entity_id),
        headers=INTERNAL,
    )
    assert created.status_code == 201
    body = created.json()
    assert set(body) == {
        "id",
        "user_id",
        "kind",
        "body",
        "entity",
        "entity_id",
        "created_at",
        "read_at",
    }
    assert body["user_id"] == str(user.id)
    assert body["kind"] == "round_missed"
    assert body["body"] == "Checkpoints skipped"
    assert body["entity"] == "round"
    assert body["entity_id"] == str(entity_id)
    assert body["read_at"] is None

    missing = internal.post(
        "/internal/notifications",
        json=payload(user) | {"user_id": str(uuid4())},
        headers=INTERNAL,
    )
    assert missing.status_code == 404
    assert missing.json() == {"detail": "user_not_found"}


def test_internal_users_by_role(internal, make_user, db):
    zara = make_user("supervisor")
    zara.name = "Zara Voss"
    amir = make_user("supervisor")
    amir.name = "Amir Haddad"
    guard = make_user("guard")
    guard.name = "A Guard"
    db.commit()

    resp = internal.get("/internal/users", params={"role": "supervisor"}, headers=INTERNAL)
    assert resp.status_code == 200
    assert resp.json() == [
        {"id": str(amir.id), "name": "Amir Haddad", "role": "supervisor"},
        {"id": str(zara.id), "name": "Zara Voss", "role": "supervisor"},
    ]

    invalid = internal.get("/internal/users", params={"role": "boss"}, headers=INTERNAL)
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "invalid_role"}


def test_notifications_are_per_user(internal, make_user, auth_headers):
    alice = make_user("guard")
    bob = make_user("guard")

    assert internal.post("/internal/notifications", json=payload(alice, "older"), headers=INTERNAL).status_code == 201
    assert internal.post("/internal/notifications", json=payload(alice, "newer"), headers=INTERNAL).status_code == 201
    assert internal.post("/internal/notifications", json=payload(bob, "bob only"), headers=INTERNAL).status_code == 201

    alice_list = internal.get("/notifications", headers=auth_headers(alice))
    assert alice_list.status_code == 200
    assert [item["body"] for item in alice_list.json()] == ["newer", "older"]

    bob_list = internal.get("/notifications", headers=auth_headers(bob))
    assert [item["body"] for item in bob_list.json()] == ["bob only"]

    assert internal.get("/notifications").status_code == 401


def test_read_flow(internal, make_user, auth_headers):
    owner = make_user("guard")
    other = make_user("guard")
    created = internal.post("/internal/notifications", json=payload(owner), headers=INTERNAL)
    notification_id = created.json()["id"]

    assert (
        internal.post(f"/notifications/{notification_id}/read", headers=auth_headers(other)).status_code
        == 404
    )
    assert internal.post(f"/notifications/{uuid4()}/read", headers=auth_headers(owner)).status_code == 404
    assert internal.post(f"/notifications/{notification_id}/read").status_code == 401

    assert internal.post(f"/notifications/{notification_id}/read", headers=auth_headers(owner)).status_code == 204
    assert internal.post(f"/notifications/{notification_id}/read", headers=auth_headers(owner)).status_code == 204

    listed = internal.get("/notifications", headers=auth_headers(owner)).json()
    assert listed[0]["read_at"] is not None


@pytest.fixture(name="route_seed")
def route_seed_fixture(db):
    def factory():
        site = Site(name="Harbor Yard")
        db.add(site)
        db.commit()
        checkpoints = [Checkpoint(site_id=site.id, name=f"Post {i}") for i in (1, 2, 3)]
        db.add_all(checkpoints)
        db.commit()
        route = Route(site_id=site.id, name="Dock Loop", interval_minutes=45, grace_minutes=10)
        db.add(route)
        db.commit()
        for checkpoint, position in zip(checkpoints, (2, 3, 1)):
            db.add(RouteCheckpoint(route_id=route.id, checkpoint_id=checkpoint.id, position=position))
        db.commit()
        return site, route, checkpoints

    return factory


def test_round_started_carries_checkpoints(api, route_seed, make_user, auth_headers, fake_redis):
    _, route, checkpoints = route_seed()

    started = api.post("/rounds", json={"route_id": str(route.id)}, headers=auth_headers(make_user("guard")))
    assert started.status_code == 201

    entries = fake_redis.xrange("rounds:events")
    assert [entry[1]["event"] for entry in entries] == ["round.started"]
    event = json.loads(entries[0][1]["payload"])
    assert event["route_id"] == str(route.id)
    expected = [
        {"id": str(checkpoint.id), "position": position}
        for checkpoint, position in sorted(
            zip(checkpoints, (2, 3, 1)), key=lambda pair: pair[1]
        )
    ]
    assert event["checkpoints"] == expected
