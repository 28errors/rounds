from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime
from sqlmodel import Field, SQLModel

from app.core.db import utcnow


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_log"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    actor_id: UUID | None = Field(default=None)
    action: str
    entity: str
    entity_id: UUID | None = Field(default=None)
    at: datetime = Field(default_factory=utcnow, sa_type=DateTime(timezone=True))
    details: dict | None = Field(default=None, sa_type=JSON)
