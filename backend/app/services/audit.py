from sqlalchemy.orm import Session

from app.models.document import AuditEvent


def record_audit_event(
    db: Session,
    *,
    event_type: str,
    status: str,
    document_id: str | None = None,
    message: str | None = None,
    context: dict | None = None,
) -> None:
    db.add(
        AuditEvent(
            document_id=document_id,
            event_type=event_type,
            status=status,
            message=message,
            context=context,
        )
    )
