from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.evidence_sessions import local_access
from app.db.session import get_db
from app.models.case_package import CasePackage, CasePackageMember, CasePackageRelation
from app.schemas.case_package import (
    CasePackageCreate,
    CasePackageDeletion,
    CasePackageRename,
    CasePackageResponse,
    CasePackageSummary,
    MemberCreate,
    MemberUpdate,
    RelationCreate,
    RevisionRequest,
)
from app.services.case_packages import (
    CasePackageError,
    audit,
    begin_change,
    get_member,
    package_response,
    remove_member,
    remove_package,
    remove_relations,
)
from app.services.document_service import DocumentNotFoundError, get_document_version

router = APIRouter(prefix="/api/case-packages", tags=["case-packages"], dependencies=[Depends(local_access)])


def finish(db: Session, package_id: str) -> CasePackageResponse:
    db.flush()
    response = package_response(db, package_id)
    db.commit()
    return response


@router.get("", response_model=list[CasePackageSummary])
def list_packages(limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    return db.scalars(
        select(CasePackage).order_by(CasePackage.created_at.desc(), CasePackage.id).offset(offset).limit(limit)
    ).all()


@router.post("", response_model=CasePackageResponse, status_code=201)
def create_package(body: CasePackageCreate, db: Session = Depends(get_db)):
    package = CasePackage(name=body.name)
    db.add(package)
    db.flush()
    audit(db, package.id, "case_package_created", name=body.name)
    return finish(db, package.id)


@router.get("/{package_id}", response_model=CasePackageResponse)
def read_package(package_id: UUID, db: Session = Depends(get_db)):
    return package_response(db, str(package_id))


@router.patch("/{package_id}", response_model=CasePackageResponse)
def rename_package(package_id: UUID, body: CasePackageRename, db: Session = Depends(get_db)):
    package_id = str(package_id)
    begin_change(db, package_id, body.expected_revision)
    package = db.get(CasePackage, package_id)
    previous = package.name
    package.name = body.name
    audit(db, package_id, "case_package_renamed", previous_name=previous, name=body.name)
    return finish(db, package_id)


@router.delete("/{package_id}", response_model=CasePackageDeletion)
def delete_package(package_id: UUID, body: RevisionRequest, db: Session = Depends(get_db)):
    package_id = str(package_id)
    begin_change(db, package_id, body.expected_revision)
    remove_package(db, package_id)
    db.commit()
    return CasePackageDeletion(id=package_id)


@router.post("/{package_id}/members", response_model=CasePackageResponse, status_code=201)
def add_member(package_id: UUID, body: MemberCreate, db: Session = Depends(get_db)):
    package_id = str(package_id)
    try:
        get_document_version(db, document_id=str(body.document_id), document_version_id=str(body.document_version_id))
    except DocumentNotFoundError as exc:
        raise CasePackageError(404, "A dokumentum és a kiválasztott verzió nem tartozik össze.") from exc
    begin_change(db, package_id, body.expected_revision)
    member = CasePackageMember(
        case_package_id=package_id, document_version_id=str(body.document_version_id), role=body.role
    )
    db.add(member)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, detail="Ez a dokumentumverzió már a csomag része.") from exc
    audit(
        db,
        package_id,
        "case_member_added",
        member_id=member.id,
        document_id=str(body.document_id),
        document_version_id=str(body.document_version_id),
        role=body.role,
    )
    return finish(db, package_id)


@router.patch("/{package_id}/members/{member_id}", response_model=CasePackageResponse)
def change_member(package_id: UUID, member_id: UUID, body: MemberUpdate, db: Session = Depends(get_db)):
    package_id = str(package_id)
    member = get_member(db, package_id, str(member_id))
    begin_change(db, package_id, body.expected_revision)
    previous = member.role
    if previous != body.role:
        remove_relations(db, package_id, member.id)
    member.role = body.role
    audit(
        db,
        package_id,
        "case_member_role_changed",
        member_id=member.id,
        document_version_id=member.document_version_id,
        previous_role=previous,
        role=body.role,
    )
    return finish(db, package_id)


@router.delete("/{package_id}/members/{member_id}", response_model=CasePackageResponse)
def delete_member(package_id: UUID, member_id: UUID, body: RevisionRequest, db: Session = Depends(get_db)):
    package_id = str(package_id)
    begin_change(db, package_id, body.expected_revision)
    remove_member(db, package_id, str(member_id))
    return finish(db, package_id)


@router.post("/{package_id}/relations", response_model=CasePackageResponse, status_code=201)
def add_relation(package_id: UUID, body: RelationCreate, db: Session = Depends(get_db)):
    package_id = str(package_id)
    decision = get_member(db, package_id, str(body.decision_member_id))
    proposal = get_member(db, package_id, str(body.proposal_member_id))
    if decision.id == proposal.id or decision.role != "decision" or proposal.role != "proposal":
        raise CasePackageError(422, "A kézi kapcsolat külön határozat- és előterjesztés-hozzárendelést igényel.")
    begin_change(db, package_id, body.expected_revision)
    relation = CasePackageRelation(
        case_package_id=package_id, decision_member_id=decision.id, proposal_member_id=proposal.id, note=body.note
    )
    db.add(relation)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, detail="Ez a kézi kapcsolat már létezik.") from exc
    audit(
        db,
        package_id,
        "case_relation_added",
        relation_id=relation.id,
        decision_member_id=decision.id,
        proposal_member_id=proposal.id,
        note=body.note,
        approval_verified=False,
    )
    return finish(db, package_id)


@router.delete("/{package_id}/relations/{relation_id}", response_model=CasePackageResponse)
def delete_relation(package_id: UUID, relation_id: UUID, body: RevisionRequest, db: Session = Depends(get_db)):
    package_id = str(package_id)
    relation = db.scalar(
        select(CasePackageRelation).where(
            CasePackageRelation.id == str(relation_id), CasePackageRelation.case_package_id == package_id
        )
    )
    if relation is None:
        raise CasePackageError(404, "A kapcsolat nem ehhez az ügycsomaghoz tartozik.")
    begin_change(db, package_id, body.expected_revision)
    audit(
        db,
        package_id,
        "case_relation_removed",
        relation_id=relation.id,
        decision_member_id=relation.decision_member_id,
        proposal_member_id=relation.proposal_member_id,
        note=relation.note,
    )
    db.delete(relation)
    return finish(db, package_id)
