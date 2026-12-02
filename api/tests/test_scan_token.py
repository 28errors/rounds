import json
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


def token_payload(qr_token, scanned_at=None, client_id=None) -> dict:
    return {
        "qr_token": qr_token,
        "scanned_at": (scanned_at or datetime.now(timezone.utc)).isoformat(),
        "client_id": client_id or uuid4().hex,
    }


def start_round(api, route, headers) -> str:
    resp = api.post("/rounds", json={"route_id": str(route.id)}, headers=headers)
    assert resp.status_code == 201
    return resp.json()["id"]


def test_scan_by_token_creates_scan(api, db, seed, make_user, auth_headers, fake_redis):
    _, route, checkpoints = seed()
    guard = make_user("guard")
    headers = auth_headers(guard)
    round_id = start_round(api, route, headers)
    payload = token_payload(checkpoints[0].qr_token)

    resp = api.post(f"/rounds/{round_id}/scan-token", json=payload, headers=headers)
    assert resp.status_code == 201
    body = resp.json()
    assert set(body) == {
        "id",
        "round_id",
        "checkpoint_id",
        "scanned_at",
        "received_at",
        "client_id",
        "flags",
    }
    assert body["round_id"] == round_id
    assert body["checkpoint_id"] == str(checkpoints[0].id)
    assert body["client_id"] == payload["client_id"]
    assert body["flags"] == []

    entries = [entry[1] for entry in fake_redis.xrange("rounds:events")]
    assert [entry["event"] for entry in entries] == ["round.started", "checkpoint.scanned"]
    event = json.loads(entries[1]["payload"])
    assert event["scan_id"] == body["id"]
    assert event["round_id"] == round_id
    assert event["checkpoint_id"] == str(checkpoints[0].id)
    assert event["guard_id"] == str(guard.id)
    assert event["scanned_at"] == body["scanned_at"]
    assert event["flags"] == []


def test_unknown_token_is_404(api, seed, make_user, auth_headers):
    _, route, _ = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)

    resp = api.post(
        f"/rounds/{round_id}/scan-token", json=token_payload("no-such-token"), headers=headers
    )
    assert resp.status_code == 404
    assert resp.json() == {"detail": "unknown_token"}


def test_token_on_other_route_is_422(api, db, seed, make_user, auth_headers):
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

    resp = api.post(
        f"/rounds/{round_id}/scan-token", json=token_payload(stray.qr_token), headers=headers
    )
    assert resp.status_code == 422
    assert resp.json() == {"detail": "checkpoint_not_on_route"}


def test_client_id_replay_returns_original(api, db, seed, make_user, auth_headers, fake_redis):
    _, route, checkpoints = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)
    payload = token_payload(checkpoints[0].qr_token)

    first = api.post(f"/rounds/{round_id}/scan-token", json=payload, headers=headers)
    assert first.status_code == 201
    replay = api.post(f"/rounds/{round_id}/scan-token", json=payload, headers=headers)
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert replay.headers["Idempotent-Replay"] == "true"
    assert len(db.exec(select(Scan)).all()) == 1
    assert len(fake_redis.xrange("rounds:events")) == 2


def test_duplicate_within_window_is_ignored(api, db, seed, make_user, auth_headers):
    _, route, checkpoints = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)

    first = api.post(
        f"/rounds/{round_id}/scan-token",
        json=token_payload(checkpoints[0].qr_token),
        headers=headers,
    )
    assert first.status_code == 201
    first_at = datetime.fromisoformat(first.json()["scanned_at"])

    second = api.post(
        f"/rounds/{round_id}/scan-token",
        json=token_payload(checkpoints[0].qr_token, scanned_at=first_at + timedelta(seconds=30)),
        headers=headers,
    )
    assert second.status_code == 200
    assert second.json() == {"status": "duplicate_ignored", "scan_id": first.json()["id"]}
    assert len(db.exec(select(Scan)).all()) == 1


def test_out_of_order_scan_is_flagged(api, seed, make_user, auth_headers):
    _, route, checkpoints = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)

    later = api.post(
        f"/rounds/{round_id}/scan-token",
        json=token_payload(checkpoints[1].qr_token),
        headers=headers,
    )
    assert later.status_code == 201
    assert later.json()["flags"] == []

    earlier = api.post(
        f"/rounds/{round_id}/scan-token",
        json=token_payload(checkpoints[0].qr_token),
        headers=headers,
    )
    assert earlier.status_code == 201
    assert earlier.json()["flags"] == ["out_of_order"]


def test_auth_boundaries(api, seed, make_user, auth_headers):
    _, route, checkpoints = seed()
    headers = auth_headers(make_user("guard"))
    round_id = start_round(api, route, headers)
    payload = token_payload(checkpoints[0].qr_token)

    other_guard = auth_headers(make_user("guard"))
    assert (
        api.post(f"/rounds/{round_id}/scan-token", json=payload, headers=other_guard).status_code
        == 404
    )
    assert api.post(f"/rounds/{round_id}/scan-token", json=payload).status_code == 401
