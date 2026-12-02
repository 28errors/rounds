from uuid import UUID

from fastapi.testclient import TestClient
from sqlmodel import select

from app.models import Alarm, AuditLog, Site
from app.routers.incidents import router as incidents_router

EVENTS = "rounds:events"


def make_site(db, name: str = "Harbor Gate") -> Site:
    site = Site(name=name)
    db.add(site)
    db.commit()
    db.refresh(site)
    return site


def events_named(fake_redis, name: str) -> list[str]:
    return [entry["event"] for _id, entry in fake_redis.xrange(EVENTS) if entry["event"] == name]


def raise_alarm(client, site_id, headers):
    return client.post(
        "/alarms",
        json={"site_id": str(site_id), "level": "critical", "category": "intrusion"},
        headers=headers,
    )


def test_guard_raises_alarm(make_app, db, make_user, auth_headers, fake_redis):
    site = make_site(db)
    guard = make_user("guard")
    with TestClient(make_app(incidents_router)) as client:
        response = raise_alarm(client, site.id, auth_headers(guard))

    assert response.status_code == 201
    body = response.json()
    assert body["site_id"] == str(site.id)
    assert body["raised_by"] == str(guard.id)
    assert body["level"] == "critical"
    assert body["category"] == "intrusion"
    assert body["status"] == "raised"
    assert body["acknowledged_by"] is None
    assert events_named(fake_redis, "alarm.raised") == ["alarm.raised"]


def test_first_ack_wins(make_app, db, make_user, auth_headers, fake_redis):
    site = make_site(db)
    guard = make_user("guard")
    first = make_user("supervisor")
    second = make_user("supervisor")
    with TestClient(make_app(incidents_router)) as client:
        alarm = raise_alarm(client, site.id, auth_headers(guard)).json()
        won = client.post(f"/alarms/{alarm['id']}/ack", headers=auth_headers(first))
        lost = client.post(f"/alarms/{alarm['id']}/ack", headers=auth_headers(second))

    assert won.status_code == 200
    acked = won.json()
    assert acked["status"] == "acknowledged"
    assert acked["acknowledged_by"] == str(first.id)
    assert acked["acknowledged_at"] is not None
    assert lost.status_code == 409
    assert lost.json() == {"detail": "already_acknowledged"}
    assert len(events_named(fake_redis, "alarm.acknowledged")) == 1
    stored = db.get(Alarm, UUID(alarm["id"]))
    assert stored.acknowledged_by == first.id
    assert stored.status == "acknowledged"
    lost_audits = db.exec(select(AuditLog).where(AuditLog.action == "alarm.ack_lost")).all()
    assert len(lost_audits) == 1
    assert lost_audits[0].entity == "alarm"
    assert lost_audits[0].details == {"actor": str(second.id)}


def test_guard_cannot_ack(make_app, db, make_user, auth_headers):
    site = make_site(db)
    guard = make_user("guard")
    with TestClient(make_app(incidents_router)) as client:
        alarm = raise_alarm(client, site.id, auth_headers(guard)).json()
        response = client.post(f"/alarms/{alarm['id']}/ack", headers=auth_headers(guard))
    assert response.status_code == 403


def test_guard_cannot_list_alarms(make_app, make_user, auth_headers):
    guard = make_user("guard")
    with TestClient(make_app(incidents_router)) as client:
        response = client.get("/alarms", headers=auth_headers(guard))
    assert response.status_code == 403


def test_supervisor_lists_alarms(make_app, db, make_user, auth_headers):
    site = make_site(db)
    guard = make_user("guard")
    supervisor = make_user("supervisor")
    with TestClient(make_app(incidents_router)) as client:
        alarm = raise_alarm(client, site.id, auth_headers(guard)).json()
        response = client.get("/alarms", headers=auth_headers(supervisor))
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [alarm["id"]]


def test_ack_unknown_alarm_returns_404(make_app, make_user, auth_headers):
    supervisor = make_user("supervisor")
    with TestClient(make_app(incidents_router)) as client:
        response = client.post(
            "/alarms/0f0f0f0f-0f0f-4f0f-8f0f-0f0f0f0f0f0f/ack",
            headers=auth_headers(supervisor),
        )
    assert response.status_code == 404
    assert response.json() == {"detail": "alarm_not_found"}
