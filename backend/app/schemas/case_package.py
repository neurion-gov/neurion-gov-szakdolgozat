from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

DocumentRole = Literal["proposal", "attachment", "decision", "contract", "background"]
# SQLite drops timezone metadata; these server-created timestamps are always UTC.
UTCDateTime = Annotated[
    datetime, AfterValidator(lambda value: value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value)
]


class CasePackageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Az ügycsomag neve nem lehet üres.")
        return value.strip()


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1, strict=True)


class CasePackageRename(CasePackageCreate, RevisionRequest):
    pass


class MemberCreate(RevisionRequest):
    document_id: UUID
    document_version_id: UUID
    role: DocumentRole


class MemberUpdate(RevisionRequest):
    role: DocumentRole


class RelationCreate(RevisionRequest):
    decision_member_id: UUID
    proposal_member_id: UUID
    note: str = Field(min_length=1, max_length=1000)

    @field_validator("note")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A kézi kapcsolat indoklása kötelező.")
        return value.strip()


class MemberResponse(BaseModel):
    id: str
    document_id: str
    document_version_id: str
    original_filename: str
    version: int
    extraction_status: str
    role: DocumentRole
    origin: Literal["manual_local_user"]
    added_at: UTCDateTime


class RelationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    decision_member_id: str
    proposal_member_id: str
    note: str
    origin: Literal["manual_local_user"]
    created_at: UTCDateTime
    relation_type: Literal["decision_concerns_proposal"] = "decision_concerns_proposal"
    approval_verified: Literal[False] = False


class CasePackageSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    revision: int
    created_at: UTCDateTime
    updated_at: UTCDateTime


class PackageAuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    event_type: str
    created_at: UTCDateTime
    context: dict


class CasePackageResponse(CasePackageSummary):
    members: list[MemberResponse]
    relations: list[RelationResponse]
    audit_history: list[PackageAuditResponse]
    search_scope: Literal["selected_document_version_only"] = "selected_document_version_only"
    approval_verified: Literal[False] = False


class CasePackageDeletion(BaseModel):
    id: str
    deleted: Literal[True] = True
