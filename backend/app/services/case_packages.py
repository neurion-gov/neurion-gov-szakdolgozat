from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from app.models.case_package import CasePackage, CasePackageMember, CasePackageRelation
from app.models.document import AuditEvent, DocumentVersion, utc_now
from app.schemas.case_package import CasePackageResponse, MemberResponse
from app.services.audit import record_audit_event


class CasePackageError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message


def get_package(db: Session, package_id: str) -> CasePackage:
    row = db.get(CasePackage, package_id)
    if row is None:
        raise CasePackageError(404, "Az ügycsomag nem található.")
    return row


def get_member(db: Session, package_id: str, member_id: str) -> CasePackageMember:
    row = db.scalar(
        select(CasePackageMember).where(
            CasePackageMember.id == member_id, CasePackageMember.case_package_id == package_id
        )
    )
    if row is None:
        raise CasePackageError(404, "A hozzárendelés nem ehhez az ügycsomaghoz tartozik.")
    return row


def begin_change(db: Session, package_id: str, expected_revision: int) -> None:
    get_package(db, package_id)
    result = db.execute(
        update(CasePackage)
        .where(CasePackage.id == package_id, CasePackage.revision == expected_revision)
        .values(revision=CasePackage.revision + 1, updated_at=utc_now())
    )
    if result.rowcount != 1:
        raise CasePackageError(409, "Az ügycsomag közben megváltozott. Nyissa újra a legfrissebb állapotot.")


def audit(db: Session, package_id: str, event: str, **details) -> None:
    # No invented actor identity; this local prototype has no user authentication.
    record_audit_event(
        db,
        event_type=event,
        status="MANUAL",
        context={"case_package_id": package_id, "origin": "manual_local_user", "actor_id": None, **details},
    )


def package_response(db: Session, package_id: str) -> CasePackageResponse:
    row = get_package(db, package_id)
    members = db.scalars(
        select(CasePackageMember)
        .where(CasePackageMember.case_package_id == package_id)
        .options(selectinload(CasePackageMember.document_version).selectinload(DocumentVersion.document))
        .order_by(CasePackageMember.added_at, CasePackageMember.id)
    ).all()
    relations = db.scalars(
        select(CasePackageRelation)
        .where(CasePackageRelation.case_package_id == package_id)
        .order_by(CasePackageRelation.created_at, CasePackageRelation.id)
    ).all()
    history = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.context["case_package_id"].as_string() == package_id)
        .order_by(AuditEvent.created_at, AuditEvent.id)
    ).all()
    return CasePackageResponse(
        **{key: getattr(row, key) for key in ("id", "name", "revision", "created_at", "updated_at")},
        members=[
            MemberResponse(
                id=m.id,
                document_id=m.document_version.document_id,
                document_version_id=m.document_version_id,
                original_filename=m.document_version.document.original_filename,
                version=m.document_version.version,
                extraction_status=m.document_version.extraction_status,
                role=m.role,
                origin=m.origin,
                added_at=m.added_at,
            )
            for m in members
        ],
        relations=relations,
        audit_history=history,
    )


def remove_relations(db: Session, package_id: str, member_id: str) -> None:
    rows = db.scalars(
        select(CasePackageRelation).where(
            CasePackageRelation.case_package_id == package_id,
            (CasePackageRelation.decision_member_id == member_id)
            | (CasePackageRelation.proposal_member_id == member_id),
        )
    ).all()
    for row in rows:
        audit(
            db,
            package_id,
            "case_relation_removed",
            relation_id=row.id,
            decision_member_id=row.decision_member_id,
            proposal_member_id=row.proposal_member_id,
            note=row.note,
            reason="membership_removed_or_role_changed",
        )
        db.delete(row)
    db.flush()


def remove_member(db: Session, package_id: str, member_id: str) -> None:
    row = get_member(db, package_id, member_id)
    remove_relations(db, package_id, member_id)
    audit(
        db,
        package_id,
        "case_member_removed",
        member_id=row.id,
        document_id=row.document_version.document_id,
        document_version_id=row.document_version_id,
        role=row.role,
    )
    db.execute(delete(CasePackageMember).where(CasePackageMember.id == row.id))


def remove_package(db: Session, package_id: str) -> None:
    package = get_package(db, package_id)
    members = db.scalars(select(CasePackageMember).where(CasePackageMember.case_package_id == package_id)).all()
    for member in members:
        remove_member(db, package_id, member.id)
    audit(db, package_id, "case_package_deleted", name=package.name, revision=package.revision)
    # Only the assembly is owned here, never Document/DocumentVersion/AnalysisRun.
    db.execute(delete(CasePackage).where(CasePackage.id == package_id))
