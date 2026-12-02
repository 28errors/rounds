from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime
from sqlmodel import Field, SQLModel

from app.core.db import utcnow


class Incident(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    site_id: UUID = Field(foreign_key="site.id", index=True)
    reporter_id: UUID = Field(foreign_key="user.id")
    category: str
    severity: str
    occurred_at: datetime = Field(sa_type=DateTime(timezone=True))
    body: str
    client_id: str = Field(index=True, unique=True)
    created_at: datetime = Field(default_factory=utcnow, sa_type=DateTime(timezone=True))
    updated_at: datetime = Field(
        default_factory=utcnow,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"onupdate": utcnow},
    )


class IncidentNote(SQLModel, table=True):
    __tablename__ = "incident_note"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    incident_id: UUID = Field(foreign_key="incident.id", index=True)
    author_id: UUID = Field(foreign_key="user.id")
    body: str
    created_at: datetime = Field(default_factory=utcnow, sa_type=DateTime(timezone=True))


class Alarm(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    site_id: UUID = Field(foreign_key="site.id", index=True)
    raised_by: UUID | None = Field(default=None, foreign_key="user.id")
    level: str
    category: str | None = Field(default=None)
    raised_at: datetime = Field(default_factory=utcnow, sa_type=DateTime(timezone=True))
    acknowledged_by: UUID | None = Field(default=None)
    acknowledged_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    status: str = Field(default="raised")
    created_at: datetime = Field(default_factory=utcnow, sa_type=DateTime(timezone=True))
    updated_at: datetime = Field(
        default_factory=utcnow,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"onupdate": utcnow},
    )
