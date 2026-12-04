import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.models.patrol import Checkpoint, Round, Route, RouteCheckpoint, Site
from app.routers.patrol import router as patrol_router


@pytest.fixture(name="api")
def api_fixture(make_app):
    with TestClient(make_app(patrol_router)) as test_client:
        yield test_client


@pytest.fixture(name="seed")
def seed_fixture(db):
    def factory():
        site = Site(name="North Docks")
        db.add(site)
        db.commit()
        checkpoints = [Checkpoint(site_id=site.id, name=f"Gate {i}") for i in (1, 2, 3)]
        db.add_all(checkpoints)
        db.commit()
        route = Route(site_id=site.id, name="Perimeter", interval_minutes=30, grace_minutes=5)
        db.add(route)
        db.commit()
        for position, checkpoint in enumerate(checkpoints, start=1):
            db.add(
                RouteCheckpoint(
                    route_id=route.id, checkpoint_id=checkpoint.id, position=position
                )
            )
        db.commit()
        return site, route, checkpoints

    return factory


def scan_payload(checkpoint_id, scanned_at=None, client_id=None) -> dict:
    return {
        "checkpoint_id": str(checkpoint_id),
        "scanned_at": (scanned_at or datetime.now(UTC)).isoformat(),
        "client_id": client_id or uuid4().hex,
    }


def event_names(fake_redis) -> list[str]:
    return [entry[1]["event"] for entry in fake_redis.xrange("rounds:events")]


def test_scripted_round(api, db, seed, make_user, auth_headers, fake_redis):
    site, route, checkpoints = seed()
    guard = make_user("guard")
    headers = auth_headers(guard)

    start = api.post("/rounds", json={"route_id": str(route.id)}, headers=headers)
    assert start.status_code == 201
    body = start.json()
    started_at = datetime.fromisoformat(body["started_at"])
    assert datetime.fromisoformat(body["due_by"]) - started_at == timedelta(minutes=30)
    assert body["guard_id"] == str(guard.id)
    assert body["route_id"] == str(route.id)
    assert body["status"] == "in_progress"
    round_id = body["id"]

    for checkpoint in checkpoints[:2]:
        resp = api.post(
            f"/rounds/{round_id}/scans",
            json=scan_payload(checkpoint.id),
            headers=headers,
        )
        assert resp.status_code == 201
        assert resp.json()["flags"] == []

    done = api.post(f"/rounds/{round_id}/complete", headers=headers)
    assert done.status_code == 200
    assert done.json()["status"] == "completed"
    assert done.json()["completed_at"] is not None

    detail = api.get(f"/rounds/{round_id}", headers=headers)
    assert detail.status_code == 200
    scans = detail.json()["scans"]
    assert [scan["checkpoint_id"] for scan in scans] == [str(c.id) for c in checkpoints[:2]]
    assert [scan["scanned_at"] for scan in scans] == sorted(scan["scanned_at"] for scan in scans)

    entries = fake_redis.xrange("rounds:events")
    assert [entry[1]["event"] for entry in entries] == [
        "round.started",
        "checkpoint.scanned",
        "checkpoint.scanned",
        "round.completed",
    ]
    started_payload = json.loads(entries[0][1]["payload"])
    assert started_payload["site_id"] == str(site.id)
    assert started_payload["interval_minutes"] == 30
    assert started_payload["grace_minutes"] == 5
    assert json.loads(entries[3][1]["payload"])["round_id"] == round_id


def test_sites_and_routes(api, db, seed, make_user, auth_headers):
    site, route, checkpoints = seed()
    db.add(Site(name="Airport Annex"))
    db.commit()
    headers = auth_headers(make_user("guard"))

    sites = api.get("/sites", headers=headers)
    assert sites.status_code == 200
    assert [s["name"] for s in sites.json()] == ["Airport Annex", "North Docks"]
    assert str(site.id) in [s["id"] for s in sites.json()]

    routes = api.get(f"/sites/{site.id}/routes", headers=headers)
    assert routes.status_code == 200
    assert routes.json() == [
        {
            "id": str(route.id),
            "name": "Perimeter",
            "interval_minutes": 30,
            "grace_minutes": 5,
            "checkpoints": [
                {"id": str(c.id), "name": c.name, "position": position}
                for position, c in enumerate(checkpoints, start=1)
            ],
        }
    ]

    assert api.get(f"/sites/{uuid4()}/routes", headers=headers).json() == {
        "detail": "site_not_found"
    }


def test_auth_boundaries(api, db, seed, make_user, auth_headers, fake_redis):
    site, route, _ = seed()
    guard = make_user("guard")
    other_guard = make_user("guard")
    supervisor = make_user("supervisor")

    assert api.get("/sites").status_code == 401
    assert api.get(f"/sites/{site.id}/routes").status_code == 401
    assert api.post("/rounds", json={"route_id": str(route.id)}).status_code == 401

    forbidden = api.post("/rounds", json={"route_id": str(route.id)}, headers=auth_headers(supervisor))
    assert forbidden.status_code == 403

    started = api.post("/rounds", json={"route_id": str(route.id)}, headers=auth_headers(guard))
    round_id = started.json()["id"]
    assert api.get(f"/rounds/{round_id}", headers=auth_headers(other_guard)).status_code == 404
    assert api.get(f"/rounds/{round_id}", headers=auth_headers(supervisor)).status_code == 200
    assert api.get(f"/rounds/{round_id}", headers=auth_headers(guard)).status_code == 200

    assert db.exec(select(Round)).all()[0].guard_id == guard.id

def test_dev_tokens_hidden_when_disabled(api, seed, make_user, auth_headers, monkeypatch):
    from app.core.config import get_settings

    seed()
    guard = make_user("guard")
    round_ = api.post("/rounds", json={"route_id": str(seed()[1].id)}, headers=auth_headers(guard))
    monkeypatch.setattr(get_settings(), "dev_scan_helpers", False)
    response = api.get(f"/dev/rounds/{round_.json()['id']}/tokens", headers=auth_headers(guard))
    assert response.status_code == 404


def test_dev_tokens_lists_route_checkpoints(api, seed, make_user, auth_headers, monkeypatch):
    from app.core.config import get_settings

    _, route, checkpoints = seed()
    guard = make_user("guard")
    started = api.post("/rounds", json={"route_id": str(route.id)}, headers=auth_headers(guard))
    round_id = started.json()["id"]

    monkeypatch.setattr(get_settings(), "dev_scan_helpers", True)
    response = api.get(f"/dev/rounds/{round_id}/tokens", headers=auth_headers(guard))
    assert response.status_code == 200
    rows = response.json()
    assert [row["position"] for row in rows] == [1, 2, 3]
    assert [row["qr_token"] for row in rows] == [cp.qr_token for cp in checkpoints]
    assert all(row["scanned"] is False for row in rows)

    first = rows[0]["qr_token"]
    scan = api.post(
        f"/rounds/{round_id}/scan-token",
        json={
            "qr_token": first,
            "scanned_at": datetime.now(UTC).isoformat(),
            "client_id": uuid4().hex,
        },
        headers=auth_headers(guard),
    )
    assert scan.status_code == 201

    after = api.get(f"/dev/rounds/{round_id}/tokens", headers=auth_headers(guard)).json()
    assert after[0]["scanned"] is True
