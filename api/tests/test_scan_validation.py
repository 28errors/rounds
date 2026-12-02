from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.models.patrol import Checkpoint, Route, RouteCheckpoint, Scan, Site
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
        "scanned_at": (scanned_at or datetime.now(timezone.utc)).isoformat(),
        "client_id": client_id or uuid4().hex,
    }


def start_round(api, route, headers) -> str:
    resp = api.post("/rounds", json={"route_id": str(route.id)}, headers=headers)
    assert resp.status_code == 201
    return resp.json()["id"]


def test_checkpoint_not_on_route(api, db, seed, make_user, auth_headers):
    site, route, _ = seed()
    stray = Checkpoint(site_id=site.id, name="Yard Gate")
    db.add(stray)
    db.commit()
    other_route = Route(site_id=site.id, name="Yard", interval_minutes=15, grace_minutes=2)
    db.add(other_route)
    db.commit()
    db.add(RouteCheckpoint(route_id=other_route.id, checkpoint_id=stray.id, position=1))
    db.commit()

    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)

    resp = api.post(f"/rounds/{round_id}/scans", json=scan_payload(stray.id), headers=headers)
    assert resp.status_code == 422
    assert resp.json() == {"detail": "checkpoint_not_on_route"}


def test_duplicate_within_window_is_ignored(api, db, seed, make_user, auth_headers, fake_redis):
    _, route, checkpoints = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)

    first = api.post(
        f"/rounds/{round_id}/scans", json=scan_payload(checkpoints[0].id), headers=headers
    )
    assert first.status_code == 201
    first_at = datetime.fromisoformat(first.json()["scanned_at"])

    second = api.post(
        f"/rounds/{round_id}/scans",
        json=scan_payload(checkpoints[0].id, scanned_at=first_at + timedelta(seconds=30)),
        headers=headers,
    )
    assert second.status_code == 200
    assert second.json() == {"status": "duplicate_ignored", "scan_id": first.json()["id"]}
    assert len(db.exec(select(Scan)).all()) == 1
    assert [entry[1]["event"] for entry in fake_redis.xrange("rounds:events")] == [
        "round.started",
        "checkpoint.scanned",
    ]


def test_out_of_order_scan_is_flagged(api, seed, make_user, auth_headers):
    _, route, checkpoints = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)

    later = api.post(
        f"/rounds/{round_id}/scans", json=scan_payload(checkpoints[1].id), headers=headers
    )
    assert later.status_code == 201
    assert later.json()["flags"] == []

    earlier = api.post(
        f"/rounds/{round_id}/scans", json=scan_payload(checkpoints[0].id), headers=headers
    )
    assert earlier.status_code == 201
    assert earlier.json()["flags"] == ["out_of_order"]


def test_clock_skew_is_flagged(api, seed, make_user, auth_headers):
    _, route, checkpoints = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)

    resp = api.post(
        f"/rounds/{round_id}/scans",
        json=scan_payload(
            checkpoints[0].id, scanned_at=datetime.now(timezone.utc) - timedelta(minutes=10)
        ),
        headers=headers,
    )
    assert resp.status_code == 201
    assert resp.json()["flags"] == ["clock_skew"]


def test_client_id_replay_returns_original(api, db, seed, make_user, auth_headers, fake_redis):
    _, route, checkpoints = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)
    payload = scan_payload(checkpoints[0].id)

    first = api.post(f"/rounds/{round_id}/scans", json=payload, headers=headers)
    assert first.status_code == 201
    replay = api.post(f"/rounds/{round_id}/scans", json=payload, headers=headers)
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert replay.headers["Idempotent-Replay"] == "true"
    assert len(db.exec(select(Scan)).all()) == 1
    assert len(fake_redis.xrange("rounds:events")) == 2


def test_scan_after_complete_conflicts(api, seed, make_user, auth_headers):
    _, route, checkpoints = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)
    assert api.post(f"/rounds/{round_id}/complete", headers=headers).status_code == 200

    resp = api.post(
        f"/rounds/{round_id}/scans", json=scan_payload(checkpoints[0].id), headers=headers
    )
    assert resp.status_code == 409
    assert resp.json() == {"detail": "round_not_active"}
