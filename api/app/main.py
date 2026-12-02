from collections.abc import Sequence

import sqlalchemy as sa
from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis import Redis
from sqlmodel import Session

from app.core.config import get_settings
from app.core.db import get_redis, get_session
from app.core.logging import configure_logging
from app.core.metrics import setup_metrics
from app.routers import auth, incidents, notifications, patrol

DEFAULT_ROUTERS: tuple[APIRouter, ...] = (
    auth.router,
    patrol.router,
    incidents.router,
    notifications.router,
)


def create_app(routers: Sequence[APIRouter] = DEFAULT_ROUTERS) -> FastAPI:
    configure_logging()
    settings = get_settings()
    api = FastAPI(title="Rounds API")
    api.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for router in routers:
        api.include_router(router)

    setup_metrics(api)

    @api.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @api.get("/readyz")
    def readyz(
        session: Session = Depends(get_session),
        redis_client: Redis = Depends(get_redis),
    ) -> JSONResponse:
        status = {"db": "ok", "redis": "ok"}
        try:
            session.execute(sa.text("SELECT 1"))
        except Exception:  # noqa: BLE001 - readiness probe reports the failure instead of raising
            status["db"] = "error"
        try:
            redis_client.ping()
        except Exception:  # noqa: BLE001 - readiness probe reports the failure instead of raising
            status["redis"] = "error"
        return JSONResponse(status_code=503 if "error" in status.values() else 200, content=status)

    return api


app = create_app()
