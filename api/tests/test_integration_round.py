"""Cross-router integration journey (parent-owned).

Login -> round -> scans (with idempotent replay) -> complete -> incident -> alarm
raise/ack. All three routers mounted on ONE app via the conftest factory. The refresh
cookie is driven by hand because a Secure cookie over the plain-http test client is
unreliable in a cookie jar.
"""
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlmodel import select

from app.core.db import utcnow
from app.models import Checkpoint, Route, RouteCheckpoint, Scan, Site
from app.models.audit import AuditLog
from app.routers import auth, incidents, patrol

PASSWORD = "Passw0rd!"


def _seed_route(db) -> tuple[Site, Route, list[Checkpoint]]:
    site = Site(name="Integration Plaza")
    db.add(site)
    db.commit()
    db.refresh(site)
    route = Route(site_id=site.id, name="Evening Sweep", interval_minutes=60, grace_minutes=15)
    db.add(route)
    db.commit()
    db.refresh(route)
    checkpoints = []
    for position, name in enumerate(("Main Entrance", "Loading Dock"), start=1):
        checkpoint = Checkpoint(site_id=site.id, name=name)
        db.add(checkpoint)
        db.commit()
        db.refresh(checkpoint)
        db.add(RouteCheckpoint(route_id=route.id, checkpoint_id=checkpoint.id, position=position))
        db.commit()
        checkpoints.append(checkpoint)
    return site, route, checkpoints


def test_guard_and_supervisor_journey(make_app, make_user, db, fake_redis):
    client = TestClient(make_app(auth.router, patrol.router, incidents.router))

    guard = make_user(role="guard", password=PASSWORD)
    supervisor = make_user(role="supervisor", password=PASSWORD)
    site, route, checkpoints = _seed_route(db)

    # guard logs in and receives a rotating refresh cookie
    login = client.post("/auth/login", json={"email": guard.email, "password": PASSWORD})
    assert login.status_code == 200
    guard_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    refresh_cookie = login.headers["set-cookie"].split(";")[0]
    assert refresh_cookie.startswith("refresh_token=")

    # start a round, scan both checkpoints, replay one scan idempotently
    started = client.post("/rounds", json={"route_id": str(route.id)}, headers=guard_headers)
    assert started.status_code == 201
    round_id = started.json()["id"]
    assert started.json()["due_by"] > started.json()["started_at"]

    first_scan = {
        "checkpoint_id": str(checkpoints[0].id),
        "scanned_at": utcnow().isoformat(),
        "client_id": uuid4().hex,
    }
    created = client.post(f"/rounds/{round_id}/scans", json=first_scan, headers=guard_headers)
    assert created.status_code == 201
    replayed = client.post(f"/rounds/{round_id}/scans", json=first_scan, headers=guard_headers)
    assert replayed.status_code == 200
    assert replayed.headers["idempotent-replay"] == "true"
    assert replayed.json() == created.json()

    second_scan = {
        "checkpoint_id": str(checkpoints[1].id),
        "scanned_at": utcnow().isoformat(),
        "client_id": uuid4().hex,
    }
    assert (
        client.post(f"/rounds/{round_id}/scans", json=second_scan, headers=guard_headers).status_code
        == 201
    )
    assert len(db.exec(select(Scan)).all()) == 2  # the replay created nothing

    completed = client.post(f"/rounds/{round_id}/complete", headers=guard_headers)
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"

    # guard files an incident and raises an alarm
    incident = client.post(
        "/incidents",
        json={
            "site_id": str(site.id),
            "category": "damage",
            "severity": "low",
            "occurred_at": utcnow().isoformat(),
            "body": "Broken window latch at the loading dock.",
            "client_id": uuid4().hex,
        },
        headers=guard_headers,
    )
    assert incident.status_code == 201
    alarm = client.post(
        "/alarms", json={"site_id": str(site.id), "level": "warning"}, headers=guard_headers
    )
    assert alarm.status_code == 201
    alarm_id = alarm.json()["id"]

    # supervisor takes over: sees the incident, notes it, acks the alarm
    sup_login = client.post("/auth/login", json={"email": supervisor.email, "password": PASSWORD})
    sup_headers = {"Authorization": f"Bearer {sup_login.json()['access_token']}"}
    listed = client.get("/incidents", headers=sup_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    incident_id = listed.json()[0]["id"]
    note = client.post(
        f"/incidents/{incident_id}/notes",
        json={"body": "Investigated and closed."},
        headers=sup_headers,
    )
    assert note.status_code == 201
    assert client.post(f"/alarms/{alarm_id}/ack", headers=sup_headers).status_code == 200
    assert client.post(f"/alarms/{alarm_id}/ack", headers=sup_headers).status_code == 409

    # guard still sees their own incident, now with the supervisor's note
    detail = client.get(f"/incidents/{incident_id}", headers=guard_headers)
    assert detail.status_code == 200
    assert len(detail.json()["notes"]) == 1

    # refresh rotation + reuse detection through the mounted auth router
    rotated = client.post("/auth/refresh", headers={"Cookie": refresh_cookie})
    assert rotated.status_code == 200
    new_cookie = rotated.headers["set-cookie"].split(";")[0]
    assert new_cookie != refresh_cookie
    assert client.post("/auth/refresh", headers={"Cookie": refresh_cookie}).status_code == 401
    assert client.post("/auth/refresh", headers={"Cookie": new_cookie}).status_code == 401

    # the journey left exactly the expected events, in order
    entries = fake_redis.xrange("rounds:events")
    names = [fields["event"] for _, fields in entries]
    assert names == [
        "round.started",
        "checkpoint.scanned",
        "checkpoint.scanned",
        "round.completed",
        "incident.created",
        "alarm.raised",
        "alarm.acknowledged",
    ]

    # and an audit trail exists
    actions = {row.action for row in db.exec(select(AuditLog)).all()}
    assert "login.success" in actions
