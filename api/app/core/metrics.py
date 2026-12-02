"""Prometheus instrumentation; create_app calls setup_metrics(app) after routers are mounted."""

from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator


def setup_metrics(app: FastAPI) -> None:
    """Mount default request metrics and the hidden /metrics route (idempotent)."""
    if getattr(app.state, "metrics_enabled", False):
        return
    Instrumentator().instrument(app).expose(app, include_in_schema=False)
    app.state.metrics_enabled = True
