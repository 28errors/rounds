from uuid import UUID

from sqlmodel import Session

from app.models.audit import AuditLog


def add_audit(
    session: Session,
    actor_id: UUID | None,
    action: str,
    entity: str,
    entity_id: UUID | None,
    details: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity=entity,
        entity_id=entity_id,
        details=details,
    )
    session.add(entry)
    session.flush()
    return entry
