from fastapi.testclient import TestClient

from app.core.metrics import setup_metrics


def test_metrics_reports_http_requests_total(make_app):
    app = make_app()
    setup_metrics(app)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        response = client.get("/metrics")
    assert response.status_code == 200
    assert "http_requests_total" in response.text


def test_metrics_is_absent_from_openapi_schema(make_app):
    app = make_app()
    setup_metrics(app)
    with TestClient(app) as client:
        paths = client.get("/openapi.json").json()["paths"]
    assert "/metrics" not in paths
