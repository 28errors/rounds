from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.models.patrol import Checkpoint, Route, RouteCheckpoint, Round, Scan, Site
from app.routers.patrol import router as patrol_router


@pytest.fixture(name="api")
def api_fixture(make_app):
    with TestClient(make_app(patrol_router)) as test_client:
        yield test_client


@pytest.fixture(name="seed")
def seed_fixture(db):
    def factory():
        site = Site(name="Harbor Yard")
        db.add(site)
        db.commit()
        checkpoints = [Checkpoint(site_id=site.id, name=f"Post {i}") for i in (1, 2, 3)]
        db.add_all(checkpoints)
        db.commit()
        route = Route(site_id=site.id, name="Dock Walk", interval_minutes=30, grace_minutes=5)
        db.add(route)
        db.commit()
        for position, checkpoint in enumerate(checkpoints, start=1):
            db.add(
                RouteCheckpoint(
                    route_id=route.id, checkpoint_id=checkpoint.id, position=position
                )
            )
        db.commit()
        return route, checkpoints

    return factory


def add_round(db, route, guard, status="in_progress", offset_minutes=0, scan_points=()) -> Round:
    started_at = datetime.now(timezone.utc) + timedelta(minutes=offset_minutes)
    round_ = Round(
        route_id=route.id,
        guard_id=guard.id,
        started_at=started_at,
        due_by=started_at + timedelta(minutes=30),
        status=status,
    )
    db.add(round_)
    db.commit()
    db.refresh(round_)
    for index, checkpoint in enumerate(scan_points):
        db.add(
            Scan(
                round_id=round_.id,
                checkpoint_id=checkpoint.id,
                scanned_at=started_at + timedelta(seconds=30 * (index + 1)),
                client_id=uuid4().hex,
            )
        )
    db.commit()
    return round_


def test_active_round_returns_round_with_ordered_scans(api, db, seed, make_user, auth_headers):
    route, checkpoints = seed()
    guard = make_user("guard")
    round_ = add_round(db, route, guard, scan_points=checkpoints[:2])

    resp = api.get("/rounds/active", headers=auth_headers(guard))
    assert resp.status_code == 200
    body = resp.json()["round"]
    assert body["id"] == str(round_.id)
    assert body["guard_id"] == str(guard.id)
    assert body["status"] == "in_progress"
    assert [scan["checkpoint_id"] for scan in body["scans"]] == [
        str(c.id) for c in checkpoints[:2]
    ]
    scanned = [scan["scanned_at"] for scan in body["scans"]]
    assert scanned == sorted(scanned)
    assert set(body) == {
        "id",
        "route_id",
        "guard_id",
        "started_at",
        "due_by",
        "completed_at",
        "status",
        "scans",
    }


def test_active_round_null_when_only_finished_round(api, db, seed, make_user, auth_headers):
    route, _ = seed()
    guard = make_user("guard")
    add_round(db, route, guard, status="completed")

    resp = api.get("/rounds/active", headers=auth_headers(guard))
    assert resp.status_code == 200
    assert resp.json() == {"round": None}


def test_active_round_never_leaks_other_guard(api, db, seed, make_user, auth_headers):
    route, _ = seed()
    guard_a = make_user("guard")
    guard_b = make_user("guard")
    round_b = add_round(db, route, guard_b)

    resp = api.get("/rounds/active", headers=auth_headers(guard_a))
    assert resp.status_code == 200
    assert resp.json() == {"round": None}
    assert str(round_b.id) not in resp.text


def test_active_round_auth_boundaries(api, make_user, auth_headers):
    assert api.get("/rounds/active").status_code == 401
    supervisor = make_user("supervisor")
    assert api.get("/rounds/active", headers=auth_headers(supervisor)).status_code == 403


def test_list_rounds_orders_filters_and_counts(api, db, seed, make_user, auth_headers):
    route, checkpoints = seed()
    guard_a = make_user("guard")
    guard_b = make_user("guard")
    older = add_round(db, route, guard_a, offset_minutes=-20, scan_points=checkpoints[:2])
    newer = add_round(db, route, guard_b, offset_minutes=-5, scan_points=checkpoints[:1])
    finished = add_round(db, route, guard_a, status="completed", offset_minutes=-40)

    supervisor = make_user("supervisor")
    headers = auth_headers(supervisor)
    resp = api.get("/rounds", headers=headers)
    assert resp.status_code == 200
    ids = [item["id"] for item in resp.json()]
    assert ids == [str(newer.id), str(older.id), str(finished.id)]

    by_id = {item["id"]: item for item in resp.json()}
    assert by_id[str(older.id)]["guard_name"] == guard_a.name
    assert by_id[str(newer.id)]["guard_name"] == guard_b.name
    assert by_id[str(older.id)]["scan_count"] == 2
    assert by_id[str(newer.id)]["scan_count"] == 1
    assert by_id[str(finished.id)]["scan_count"] == 0
    assert by_id[str(finished.id)]["status"] == "completed"

    active = api.get("/rounds", params={"status": "in_progress"}, headers=headers)
    assert active.status_code == 200
    assert [item["id"] for item in active.json()] == [str(newer.id), str(older.id)]

    bad = api.get("/rounds", params={"status": "paused"}, headers=headers)
    assert bad.status_code == 422
    assert bad.json() == {"detail": "invalid_status"}


def test_list_rounds_auth_boundaries(api, make_user, auth_headers):
    assert api.get("/rounds").status_code == 401
    guard = make_user("guard")
    assert api.get("/rounds", headers=auth_headers(guard)).status_code == 403
