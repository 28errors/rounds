from fastapi.testclient import TestClient
from sqlmodel import select

from app.models import Incident, Site
from app.routers.incidents import router as incidents_router

EVENTS = "rounds:events"


def make_site(db, name: str = "Harbor Gate") -> Site:
    site = Site(name=name)
    db.add(site)
    db.commit()
    db.refresh(site)
    return site


def incident_payload(site_id, client_id: str = "client-1", **overrides) -> dict:
    data = {
        "site_id": str(site_id),
        "category": "trespass",
        "severity": "high",
        "occurred_at": "2026-01-05T22:15:00+00:00",
        "body": "Person observed near loading dock",
        "client_id": client_id,
    }
    data.update(overrides)
    return data


def api_client(make_app):
    return TestClient(make_app(incidents_router))


def events_named(fake_redis, name: str) -> list[dict]:
    return [entry["event"] for _id, entry in fake_redis.xrange(EVENTS) if entry["event"] == name]


def test_create_incident_returns_201_and_publishes(make_app, db, make_user, auth_headers, fake_redis):
    site = make_site(db)
    guard = make_user("guard")
    with api_client(make_app) as client:
        response = client.post("/incidents", json=incident_payload(site.id), headers=auth_headers(guard))

    assert response.status_code == 201
    body = response.json()
    assert body["site_id"] == str(site.id)
    assert body["reporter_id"] == str(guard.id)
    assert body["category"] == "trespass"
    assert body["severity"] == "high"
    assert body["body"] == "Person observed near loading dock"
    assert body["client_id"] == "client-1"
    assert set(body) == {
        "id",
        "site_id",
        "reporter_id",
        "category",
        "severity",
        "occurred_at",
        "body",
        "client_id",
        "created_at",
    }
    assert len(db.exec(select(Incident)).all()) == 1
    assert events_named(fake_redis, "incident.created") == ["incident.created"]


def test_replay_same_client_id(make_app, db, make_user, auth_headers, fake_redis):
    site = make_site(db)
    guard = make_user("guard")
    headers = auth_headers(guard)
    with api_client(make_app) as client:
        first = client.post("/incidents", json=incident_payload(site.id), headers=headers)
        second = client.post("/incidents", json=incident_payload(site.id), headers=headers)

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.headers["Idempotent-Replay"] == "true"
    assert second.json() == first.json()
    assert len(db.exec(select(Incident)).all()) == 1
    assert len(events_named(fake_redis, "incident.created")) == 1


def test_guard_list_scoped_supervisor_sees_all(
    make_app, db, make_user, auth_headers
):
    site = make_site(db)
    guard_a = make_user("guard")
    guard_b = make_user("guard")
    supervisor = make_user("supervisor")
    with api_client(make_app) as client:
        created_a = client.post(
            "/incidents",
            json=incident_payload(site.id, client_id="client-a"),
            headers=auth_headers(guard_a),
        ).json()
        client.post(
            "/incidents",
            json=incident_payload(site.id, client_id="client-b"),
            headers=auth_headers(guard_b),
        )
        guard_view = client.get("/incidents", headers=auth_headers(guard_a))
        supervisor_view = client.get("/incidents", headers=auth_headers(supervisor))
        forbidden_detail = client.get(
            f"/incidents/{created_a['id']}", headers=auth_headers(guard_b)
        )
        own_detail = client.get(
            f"/incidents/{created_a['id']}", headers=auth_headers(guard_a)
        )

    assert [row["client_id"] for row in guard_view.json()] == ["client-a"]
    assert sorted(row["client_id"] for row in supervisor_view.json()) == [
        "client-a",
        "client-b",
    ]
    assert forbidden_detail.status_code == 404
    assert own_detail.status_code == 200
    assert own_detail.json()["notes"] == []


def test_notes_are_supervisor_only_and_appear_in_detail(
    make_app, db, make_user, auth_headers
):
    site = make_site(db)
    guard = make_user("guard")
    supervisor = make_user("supervisor")
    with api_client(make_app) as client:
        incident = client.post(
            "/incidents", json=incident_payload(site.id), headers=auth_headers(guard)
        ).json()
        denied = client.post(
            f"/incidents/{incident['id']}/notes",
            json={"body": "Saw footprints"},
            headers=auth_headers(guard),
        )
        created = client.post(
            f"/incidents/{incident['id']}/notes",
            json={"body": "Saw footprints"},
            headers=auth_headers(supervisor),
        )
        detail = client.get(f"/incidents/{incident['id']}", headers=auth_headers(supervisor))

    assert denied.status_code == 403
    assert created.status_code == 201
    note = created.json()
    assert note["incident_id"] == incident["id"]
    assert note["author_id"] == str(supervisor.id)
    assert note["body"] == "Saw footprints"
    notes = detail.json()["notes"]
    assert [row["id"] for row in notes] == [note["id"]]


def test_unknown_site_returns_404(make_app, make_user, auth_headers):
    guard = make_user("guard")
    with api_client(make_app) as client:
        response = client.post(
            "/incidents",
            json=incident_payload("0f0f0f0f-0f0f-4f0f-8f0f-0f0f0f0f0f0f"),
            headers=auth_headers(guard),
        )
    assert response.status_code == 404
    assert response.json() == {"detail": "site_not_found"}


def test_missing_token_returns_401(make_app):
    with api_client(make_app) as client:
        response = client.get("/incidents")
    assert response.status_code == 401
