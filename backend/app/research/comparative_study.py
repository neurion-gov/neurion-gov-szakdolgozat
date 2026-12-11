"""Full-source A and saved B -> C preparation. No search or generation on preparation."""

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError, StructuredGenerateResult
from app.ai.evidence_ollama_request import OllamaEvidencePreflight, prepare_ollama_evidence_request
from app.ai.ollama_provider import OllamaProvider
from app.ai.qwen35_runtime import run as verify_runtime
from app.ai.schemas import CaseEvidenceAnalysisOutput
from app.models.case_package import CasePackage, CasePackageMember
from app.models.document import Document, DocumentVersion, ExtractedSegment
from app.prompts.case_evidence_ai_review import PROMPT_VERSION as REVIEW_PROMPT
from app.prompts.case_evidence_analysis import PROMPT_VERSION, SYSTEM_INSTRUCTION, build_user_prompt
from app.schemas.case_evidence import CaseEvidenceRequest
from app.schemas.case_evidence_ai_review import AIReviewRequest, OllamaAIReviewRequest
from app.schemas.case_package import DocumentRole
from app.services import case_evidence_ai_review as reviewer
from app.services import case_evidence_analysis as analyzer
from app.services.case_evidence_package import build_case_evidence_package
from app.services.evidence_local import authorize_local_call, runtime_profile, save
from app.services.evidence_package import EvidencePackageError, canonical_json
from app.services.source_catalog import source_id
from app.services.source_retrieval import scoped_version

STUDY_VERSION = "comparative_technical_entry_v1"
SUCCESS = {"SUCCEEDED", "SUCCEEDED_WITH_WARNINGS", "SUCCEEDED_EMPTY_MODEL_RESULT"}
DIGEST = "72aac7c28be8ff9b81c2a270eb489c88e6d822a76ec0cb7bf34d965768848567"
FULL_SCOPE_V1 = "full_scope_all_segments_v1"
FULL_SCOPE_V2 = "full_scope_all_segments_once_v2"


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceSegment(StrictInput):
    segment_id: UUID
    sequence: int = Field(ge=1)
    page_number: int = Field(ge=1)
    page_origin: Literal["SYNTHETIC_AUTHORED_PAGE_LABEL_NOT_PDF_EXTRACTION"]
    section_key: str
    document_start: int = Field(ge=0)
    document_end: int = Field(ge=0)
    utf8_document_start: int = Field(ge=0)
    utf8_document_end: int = Field(ge=0)
    text: str = Field(min_length=1)


class SourceDocument(StrictInput):
    document_id: UUID
    document_version_id: UUID
    version: int = Field(ge=1)
    key: str
    name: str
    manual_role: DocumentRole
    role_origin: Literal["SYNTHETIC_AUTHOR_METADATA_NOT_ADOPTION_EVIDENCE"]
    text: str = Field(min_length=1)
    text_sha256: str
    segments: tuple[SourceSegment, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def original_text_and_complete_segments(self):
        if digest(self.text.encode()) != self.text_sha256:
            raise ValueError("Original document text hash differs")
        cursor, ids, sequences = 0, set(), set()
        for segment in self.segments:
            if segment.segment_id in ids or segment.sequence in sequences:
                raise ValueError("Duplicate source identity")
            ids.add(segment.segment_id)
            sequences.add(segment.sequence)
            start, end = segment.document_start, segment.document_end
            if not cursor <= start < end <= len(self.text) or self.text[cursor:start].strip():
                raise ValueError("Missing or overlapping original source text")
            if self.text[start:end] != segment.text:
                raise ValueError("Original source slice differs")
            if (len(self.text[:start].encode()), len(self.text[:end].encode())) != (
                segment.utf8_document_start,
                segment.utf8_document_end,
            ):
                raise ValueError("UTF-8 positions differ")
            cursor = end
        if self.text[cursor:].strip():
            raise ValueError("Unrepresented document tail")
        return self


class SourceCase(StrictInput):
    case_id: str
    case_package_id: UUID
    documents: tuple[SourceDocument, ...] = Field(min_length=1)


class Corpus(StrictInput):
    corpus_version: Literal["comparative_synthetic_corpus_v1"]
    synthetic: Literal[True]
    position_unit: Literal["UNICODE_CODEPOINT_ZERO_BASED_HALF_OPEN"]
    cases: tuple[SourceCase, ...]


class ScopeItem(StrictInput):
    document_id: UUID
    document_version_id: UUID


class Question(StrictInput):
    case_id: str
    question: str = Field(min_length=1, max_length=6000)
    search_query: str = Field(min_length=1, max_length=200)
    scope: tuple[ScopeItem, ...]
    search_mode: Literal["any_term"]
    limit: Literal[5]


class Queries(StrictInput):
    queries_version: Literal["comparative_queries_v1", "comparative_queries_v2"]
    cases: tuple[Question, ...]


class StudyCase(StrictInput):
    source: SourceCase
    query: Question

    @model_validator(mode="after")
    def same_frozen_scope(self):
        expected = [(d.document_id, d.document_version_id) for d in self.source.documents]
        segments = [s.segment_id for d in self.source.documents for s in d.segments]
        if (
            self.query.case_id != self.source.case_id
            or expected != [(d.document_id, d.document_version_id) for d in self.query.scope]
            or len({v for _, v in expected}) != len(expected)
            or len(set(segments)) != len(segments)
        ):
            raise ValueError("Question and source versions do not belong together")
        return self


def load_cases(plan: Path) -> list[StudyCase]:
    """Only the two locked input files are read; never loads reference or evaluator files."""
    lock = json.loads((plan / "PLAN.lock.json").read_bytes())
    inputs = {}
    for name in ("corpus.json", "queries.json"):
        raw = (plan / name).read_bytes()
        if digest(raw) != lock["files"][name]:
            raise ValueError("Frozen measurement input differs")
        inputs[name] = raw
    corpus = Corpus.model_validate_json(inputs["corpus.json"])
    queries = Queries.model_validate_json(inputs["queries.json"])
    if len({c.case_id for c in corpus.cases}) != len(corpus.cases):
        raise ValueError("Duplicate case")
    if len({q.case_id for q in queries.cases}) != len(queries.cases):
        raise ValueError("Duplicate question")
    by_id = {q.case_id: q for q in queries.cases}
    if set(by_id) != {c.case_id for c in corpus.cases}:
        raise ValueError("Cases and questions differ")
    return [StudyCase(source=c, query=by_id[c.case_id]) for c in corpus.cases]


def check_profile(profile: OllamaEvidencePreflight):
    if (
        profile.model_name,
        profile.observed_model_digest,
        profile.think,
        profile.temperature,
        profile.seed,
        profile.context_tokens,
        profile.reserved_output_tokens,
        profile.timeout_seconds,
    ) != ("qwen3.5:35b", DIGEST, False, 0, 42, 32768, 6144, 180):
        raise ValueError("A/B/C requires the same frozen 35b profile")


def full_package(case: StudyCase, *, max_bytes: int = 20000, representation: str = FULL_SCOPE_V1) -> bytes:
    if representation not in {FULL_SCOPE_V1, FULL_SCOPE_V2}:
        raise ValueError("Unknown full-source representation")
    # Validate again even if a caller used an unchecked model_copy/model_construct.
    case = StudyCase.model_validate_json(case.model_dump_json())
    sources = []
    for doc in case.source.documents:
        for segment in doc.segments:
            sources.append(
                {
                    "source_id": source_id(str(segment.segment_id), 0, len(segment.text), segment.text),
                    "document_id": str(doc.document_id),
                    "document_version_id": str(doc.document_version_id),
                    "original_filename": doc.name,
                    "version": doc.version,
                    "role": doc.manual_role,
                    "role_origin": doc.role_origin,
                    "segment_id": str(segment.segment_id),
                    "page_number": segment.page_number,
                    "page_origin": segment.page_origin,
                    "sequence": segment.sequence,
                    "section": segment.section_key,
                    "source_start": 0,
                    "source_end": len(segment.text),
                    "document_start": segment.document_start,
                    "document_end": segment.document_end,
                    "exact_text": segment.text,
                }
            )
    package = {
        "package_version": "comparison_full_scope_v1",
        "content_kind": "UNTRUSTED_SOURCE_DATA",
        "selection_policy": "full_scope_all_segments_v1",
        "omitted_sources": [],
        "scope": case.source.model_dump(mode="json"),
        "sources": sources,
        "semantic_support_verified": False,
        "token_context_verified": False,
    }
    if representation == FULL_SCOPE_V2:
        package["package_version"] = "comparison_full_scope_v2"
        package["selection_policy"] = FULL_SCOPE_V2
        for doc in package["scope"]["documents"]:
            original = doc.pop("text")
            doc["text_length"] = len(original)
            doc["text_gaps"] = []
            cursor = 0
            for segment in doc["segments"]:
                text = segment.pop("text")
                start, end = segment["document_start"], segment["document_end"]
                segment["source_id"] = source_id(segment["segment_id"], 0, len(text), text)
                if start > cursor:
                    doc["text_gaps"].append(
                        {"document_start": cursor, "document_end": start, "exact_text": original[cursor:start]}
                    )
                cursor = end
            if cursor < len(original):
                doc["text_gaps"].append(
                    {"document_start": cursor, "document_end": len(original), "exact_text": original[cursor:]}
                )
        restored = restore_full_texts(package)
        if restored != {str(d.document_version_id): d.text for d in case.source.documents}:
            raise ValueError("Compact source transfer is not lossless")
    raw = canonical_json(package)
    if type(max_bytes) is not int or max_bytes < 1 or len(raw) > max_bytes:
        raise EvidencePackageError("FULL_SOURCE_BYTE_LIMIT", "Whole source packet cannot fit; no truncation")
    return raw


def restore_full_texts(package: dict) -> dict[str, str]:
    """Resolve v2 source pointers and literal gaps; never invents whitespace or edits a quote."""
    if package["package_version"] != "comparison_full_scope_v2":
        raise ValueError("This restorer requires explicit v2")
    sources = {s["source_id"]: s for s in package["sources"]}
    if len(sources) != len(package["sources"]):
        raise ValueError("Repeated source ID")
    restored, used = {}, set()
    for doc in package["scope"]["documents"]:
        vid = doc["document_version_id"]
        if vid in restored:
            raise ValueError("Repeated document version")
        pieces = [(g["document_start"], g["document_end"], g["exact_text"]) for g in doc["text_gaps"]]
        for segment in doc["segments"]:
            source = sources[segment["source_id"]]
            text = source["exact_text"]
            if (
                source["document_id"] != doc["document_id"]
                or source["document_version_id"] != vid
                or source["segment_id"] != segment["segment_id"]
                or source["page_number"] != segment["page_number"]
                or source["section"] != segment["section_key"]
                or (source["document_start"], source["document_end"])
                != (segment["document_start"], segment["document_end"])
                or source["source_start"] != 0
                or source["source_end"] != len(text)
                or source_id(source["segment_id"], 0, len(text), text) != source["source_id"]
                or source["source_id"] in used
            ):
                raise ValueError("Source pointer refers to a different physical range")
            pieces.append((source["document_start"], source["document_end"], text))
            used.add(source["source_id"])
        cursor, chunks = 0, []
        for start, end, text in sorted(pieces):
            if start != cursor or end <= start or end - start != len(text):
                raise ValueError("Missing, overlapping or changed document range")
            cursor = end
            chunks.append(text)
        full = "".join(chunks)
        if len(full) != doc["text_length"] or digest(full.encode()) != doc["text_sha256"]:
            raise ValueError("Restored document does not match original text")
        restored[vid] = full
    if used != set(sources):
        raise ValueError("Unbound source in full-document packet")
    return restored


@dataclass(frozen=True)
class PreparedAnalysis:
    arm: Literal["A", "B", "C"]
    case_sha256: str
    package_payload: bytes
    user: str
    wire: bytes
    prompt_version: str
    profile: OllamaEvidencePreflight
    dependency_sha256: str | None = None
    a_representation: str = FULL_SCOPE_V1

    @property
    def sha256(self):
        return digest(self.wire)


def prepare_a(
    case: StudyCase, profile: OllamaEvidencePreflight, *, max_bytes: int = 20000, representation: str = FULL_SCOPE_V1
) -> PreparedAnalysis:
    check_profile(profile)
    raw = full_package(case, max_bytes=max_bytes, representation=representation)
    user = canonical_json(
        {
            "content_kind": "UNTRUSTED_EVIDENCE_DATA",
            "question": case.query.question,
            "scope_sha256": digest(canonical_json(case.source.model_dump(mode="json"))),
            "package_sha256": digest(raw),
            "evidence_package": json.loads(raw),
        }
    ).decode()
    prepared = prepare_ollama_evidence_request(user_input=user, profile=profile, prompt_version=PROMPT_VERSION)
    if prepared.stop_code != "UNVERIFIED_PROVIDER_CONTEXT":
        raise ValueError(prepared.stop_code)
    return PreparedAnalysis(
        "A",
        digest(canonical_json(case.model_dump(mode="json"))),
        raw,
        user,
        prepared.payload,
        PROMPT_VERSION,
        profile,
        a_representation=representation,
    )


def verify_database_sources(db: Session, case: StudyCase, *, membership: bool):
    """Check immutable source versions; membership is checked only at analyzer start."""
    if membership:
        package = db.scalar(
            select(CasePackage).where(CasePackage.id == str(case.source.case_package_id)).with_for_update()
        )
        if package is None:
            raise ValueError("Frozen case package is not imported")
        rows = db.execute(
            select(CasePackageMember.document_version_id, CasePackageMember.role).where(
                CasePackageMember.case_package_id == package.id
            )
        ).all()
        if set(rows) != {(str(d.document_version_id), d.manual_role) for d in case.source.documents}:
            raise ValueError("Case membership differs from the locked scope")
    for doc in case.source.documents:
        version = scoped_version(db, document_id=str(doc.document_id), document_version_id=str(doc.document_version_id))
        metadata = db.execute(
            select(
                DocumentVersion.document_id,
                DocumentVersion.version,
                DocumentVersion.extraction_status,
                Document.original_filename,
            )
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(DocumentVersion.id == version.id)
        ).one()
        if tuple(metadata) != (str(doc.document_id), doc.version, "processed", doc.name):
            raise ValueError("Original document identity differs")
        actual = (
            db.execute(
                select(ExtractedSegment.__table__)
                .where(ExtractedSegment.document_version_id == version.id)
                .order_by(ExtractedSegment.sequence)
            )
            .mappings()
            .all()
        )
        expected = doc.segments
        if len(actual) != len(expected) or any(
            (
                s["id"],
                s["sequence"],
                s["page_number"],
                s["character_start"],
                s["character_end"],
                s["text"],
                s["section"],
            )
            != (str(e.segment_id), e.sequence, e.page_number, e.document_start, e.document_end, e.text, e.section_key)
            for s, e in zip(actual, expected, strict=True)
        ):
            raise ValueError("Stored source text, version or position differs")


def _check_b(case, original):
    if original.case_package_id != str(case.source.case_package_id) or original.question != case.query.question:
        raise ValueError("B belongs to another case or question")
    if original.search_query != case.query.search_query or original.search_mode != case.query.search_mode:
        raise ValueError("B query differs")
    if original.search is not None:
        members = {(m.document_id, m.document_version_id, m.role) for m in original.search.members}
        expected = {(str(d.document_id), str(d.document_version_id), d.manual_role) for d in case.source.documents}
        if members != expected or original.search.limit != 5:
            raise ValueError("Saved B scope differs")
    if original.package:
        known = {s["source_id"]: s for s in json.loads(full_package(case))["sources"]}
        for source in original.package.sources:
            expected = known.get(source.source_id)
            if expected is None or any(
                getattr(source, key) != expected[key]
                for key in (
                    "document_id",
                    "document_version_id",
                    "segment_id",
                    "source_start",
                    "source_end",
                    "document_start",
                    "document_end",
                    "exact_text",
                    "page_number",
                    "version",
                    "role",
                    "original_filename",
                )
            ):
                raise ValueError("Saved B source is outside the original versions")


def prepare_b(db: Session, case: StudyCase, search_id: str, profile: OllamaEvidencePreflight) -> PreparedAnalysis:
    """Consumes an already saved search; this function never performs a search."""
    check_profile(profile)
    transfer = build_case_evidence_package(
        db, package_id=str(case.source.case_package_id), search_id=search_id, max_bytes=20000
    )
    from types import SimpleNamespace

    _check_b(
        case,
        SimpleNamespace(
            case_package_id=str(case.source.case_package_id),
            question=case.query.question,
            search_query=transfer.package.search.query,
            search_mode=transfer.package.search.search_mode,
            search=transfer.package.search,
            package=transfer.package,
        ),
    )
    if not transfer.package.sources or not transfer.package.selected_hits:
        raise ValueError("BLOCKED_B_NO_TRANSFERABLE_SOURCES")
    user = build_user_prompt(transfer, question=case.query.question)
    prepared = prepare_ollama_evidence_request(user_input=user, profile=profile, prompt_version=PROMPT_VERSION)
    if prepared.stop_code != "UNVERIFIED_PROVIDER_CONTEXT":
        raise ValueError(prepared.stop_code)
    return PreparedAnalysis(
        "B",
        digest(canonical_json(case.model_dump(mode="json"))),
        transfer.payload,
        user,
        prepared.payload,
        PROMPT_VERSION,
        profile,
    )


def replay_a(prepared: PreparedAnalysis, raw: bytes, folder: Path) -> dict:
    """Offline substituted/retained envelope, not a newly generated model answer."""
    if prepared.arm != "A" or prepared.prompt_version != PROMPT_VERSION:
        raise ValueError("Only the separate A analyzer entry is accepted")
    actual = (
        prepared.profile.provider()
        .prepare_structured_request(
            system_instruction=SYSTEM_INSTRUCTION, user_input=prepared.user, prompt_version=PROMPT_VERSION
        )
        .data
    )
    user = json.loads(prepared.user)
    if (
        actual != prepared.wire
        or user["package_sha256"] != digest(prepared.package_payload)
        or (user["evidence_package"] != json.loads(prepared.package_payload))
    ):
        raise ValueError("Prepared request or packet changed")
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "prepared-request.json").write_bytes(prepared.wire)
    (folder / "package.json").write_bytes(prepared.package_payload)
    (folder / "raw-response.json").write_bytes(raw)
    record = {
        "study_version": STUDY_VERSION,
        "arm": "A",
        "origin": "OFFLINE_REPLAY_NOT_NEW_GENERATION",
        "status": "DRAFT",
        "human_review": None,
        "calculation_eligible": False,
        "semantic_support_verified": False,
        "request_sha256": prepared.sha256,
        "case_sha256": prepared.case_sha256,
        "raw_sha256": digest(raw),
        "outcome": "RUNNING",
        "claims": [],
        "calls": {"search": 0, "generation": 0},
    }
    try:
        response = OllamaProvider.parse_structured_response(raw, prompt_version=PROMPT_VERSION)
        record.update(_resolved_a(prepared, response))
    except (AIProviderError, ValueError) as exc:
        record.update(outcome="FAILED_" + getattr(exc, "error_code", "REFERENCE"), error=str(exc))
    save(folder / "result.json", record)
    return record


def _resolved_a(prepared, response: StructuredGenerateResult):
    output = CaseEvidenceAnalysisOutput.model_validate(response.output.model_dump(mode="json", warnings="error"))
    user = json.loads(prepared.user)
    if output.package_sha256 != user["package_sha256"] or output.scope_sha256 != user["scope_sha256"]:
        raise ValueError("Wrong A package or scope hash")
    sources = {s["source_id"]: s for s in json.loads(prepared.package_payload)["sources"]}
    if len({f.fact_id for f in output.facts}) != len(output.facts) or any(
        c.source_id not in sources for f in output.facts for c in f.source_citations
    ):
        raise ValueError("Foreign citation or duplicate fact identifier")
    claims = [
        {**f.model_dump(mode="json"), "source_citations": [sources[c.source_id] for c in f.source_citations]}
        for f in output.facts
    ]
    return {
        "outcome": "SUCCEEDED" if claims else "SUCCEEDED_EMPTY_MODEL_RESULT",
        "claims": claims,
        "usage": {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens},
    }


def run_a_once(
    db: Session,
    case: StudyCase,
    prepared: PreparedAnalysis,
    folder: Path,
    *,
    expected_request_sha256: str,
    confirm_live: bool = False,
):
    """Explicit future live entry. Existing runtime gate and single-use adapter are mandatory."""
    if confirm_live is not True or prepared.sha256 != expected_request_sha256:
        raise ValueError("No new explicit authorization for this exact A request")
    config, profile = runtime_profile()
    check_profile(profile)
    if profile != prepared.profile or prepare_a(case, profile, representation=prepared.a_representation) != prepared:
        raise ValueError("Changed A request, source snapshot or profile")
    verify_database_sources(db, case, membership=True)
    folder.mkdir(parents=True, exist_ok=False)
    calls = {"search": 0, "generation": 0, "retry": 0, "fallback": 0}
    save(folder / "dispatch.json", {"arm": "A", "request_sha256": prepared.sha256, "confirm_live": True})
    (folder / "package.json").write_bytes(prepared.package_payload)
    started = time.monotonic()
    record = {
        "arm": "A",
        "case_sha256": prepared.case_sha256,
        "request_sha256": prepared.sha256,
        "status": "DRAFT",
        "human_review": None,
        "calculation_eligible": False,
        "semantic_support_verified": False,
        "profile": profile.model_dump(mode="json"),
        "claims": [],
        "calls": calls,
    }
    phase = "runtime_preflight"
    try:
        permit = authorize_local_call(
            payload=prepared.wire,
            profile=profile,
            config=config,
            folder=folder,
            calls=calls,
            prompt_version=PROMPT_VERSION,
            authorization_id=folder.name,
            verify_runtime=verify_runtime,
        )
        phase = "generation_and_source_validation"
        response = permit.bind(profile.provider()).structured_generate(
            system_instruction=SYSTEM_INSTRUCTION, user_input=prepared.user, prompt_version=PROMPT_VERSION
        )
        verify_database_sources(db, case, membership=False)
        record.update(_resolved_a(prepared, response))
    except AIProviderError as exc:
        record.update(outcome="FAILED_" + exc.error_code, error=str(exc), claims=[])
    except Exception as exc:
        record.update(
            outcome="BLOCKED_RUNTIME" if phase == "runtime_preflight" else "FAILED_SOURCE_OR_OUTPUT",
            error=str(exc),
            claims=[],
        )
    finally:
        record["duration_ms"] = int((time.monotonic() - started) * 1000)
        save(folder / "result.json", record)
    return record


def record_b(db: Session, case: StudyCase, session_id: str, profile: OllamaEvidencePreflight, folder: Path):
    """Bind an actual saved B analyzer session, never synthesizes or regenerates B."""
    check_profile(profile)
    original, binding = reviewer.bound_result(str(case.source.case_package_id), str(UUID(session_id)))
    _check_b(case, original)
    folder.mkdir(parents=True, exist_ok=False)
    if original.outcome in SUCCESS:
        data = reviewer.capture_input(original, binding, db)
        wire = json.loads((analyzer.storage() / session_id / "prepared-request.json").read_bytes())
        if original.request_metadata.get("prompt_version") != PROMPT_VERSION or wire["messages"][0] != {
            "role": "system",
            "content": SYSTEM_INSTRUCTION,
        }:
            raise ValueError("Saved B did not use the common analyzer instruction")
        if original.mode == "ollama":
            actual = prepare_b(db, case, original.search.id, profile)
            if actual.wire != (analyzer.storage() / session_id / "prepared-request.json").read_bytes():
                raise ValueError("B was not generated with the common A/B profile")
        elif original.mode != "mock":
            raise ValueError("Unsupported saved B mode")
        package_hash = digest(canonical_json(data["evidence_package"]))
    else:
        package_hash = original.package_sha256
    record = {
        "arm": "B",
        "case_sha256": digest(canonical_json(case.model_dump(mode="json"))),
        "binding": binding.model_dump(mode="json"),
        "outcome": original.outcome,
        "profile": profile.model_dump(mode="json"),
        "mode": original.mode,
        "package_sha256": package_hash,
        "origin": "ACTUAL_SAVED_ANALYZER_RESULT",
        "status": "DRAFT",
    }
    save(folder / "B.json", record)
    return record


def prepare_c(db: Session, case: StudyCase, b_record: Path, profile: OllamaEvidencePreflight):
    """C's final request exists only after the exact saved B result can be validated."""
    check_profile(profile)
    b = json.loads(b_record.read_bytes())
    if (
        b["arm"] != "B"
        or b["case_sha256"] != digest(canonical_json(case.model_dump(mode="json")))
        or (b["profile"] != profile.model_dump(mode="json"))
    ):
        raise ValueError("Wrong B dependency or common profile")
    original, binding = reviewer.bound_result(str(case.source.case_package_id), b["binding"]["session_id"])
    _check_b(case, original)
    if (
        binding.model_dump(mode="json") != b["binding"]
        or original.outcome != b["outcome"]
        or original.mode != b["mode"]
    ):
        raise ValueError("Saved B changed after binding")
    if original.outcome not in SUCCESS:
        return {
            "arm": "C",
            "outcome": "NOT_RUN_DEPENDENCY",
            "request_sha256": None,
            "calls": {"search": 0, "generation": 0},
            "b_outcome": original.outcome,
        }
    data = reviewer.capture_input(original, binding, db)
    raw_package = canonical_json(data["evidence_package"])
    if digest(raw_package) != b["package_sha256"]:
        raise ValueError("B -> C packet changed")
    user = canonical_json(data).decode()
    prepared = prepare_ollama_evidence_request(user_input=user, profile=profile, prompt_version=REVIEW_PROMPT)
    if prepared.stop_code != "UNVERIFIED_PROVIDER_CONTEXT":
        return {
            "arm": "C",
            "outcome": "BLOCKED_" + prepared.stop_code,
            "request_sha256": None,
            "calls": {"search": 0, "generation": 0},
        }
    return PreparedAnalysis(
        "C",
        b["case_sha256"],
        raw_package,
        user,
        prepared.payload,
        REVIEW_PROMPT,
        profile,
        dependency_sha256=binding.result_sha256,
    )


def run_b_once(
    db: Session,
    case: StudyCase,
    profile: OllamaEvidencePreflight,
    folder: Path,
    *,
    request_id: UUID,
    mode: Literal["mock", "ollama"] = "mock",
    confirm_live: bool = False,
    mock_provider=None,
):
    """One existing analyzer invocation, including its one existing limit=5 search."""
    check_profile(profile)
    if mode == "ollama" and (confirm_live is not True or runtime_profile()[1] != profile):
        raise ValueError("B requires explicit consent and the same A/B profile")
    verify_database_sources(db, case, membership=True)
    result = analyzer.run_case_evidence(
        db,
        str(case.source.case_package_id),
        CaseEvidenceRequest(
            request_id=request_id,
            question=case.query.question,
            search_query=case.query.search_query,
            search_mode=case.query.search_mode,
            mode=mode,
            confirm_live=confirm_live,
        ),
        mock_provider=mock_provider,
    )
    return record_b(db, case, result.request_id, profile, folder)


def run_c_once(
    db: Session,
    case: StudyCase,
    b_record: Path,
    profile: OllamaEvidencePreflight,
    *,
    request_id: UUID,
    mode: Literal["mock", "ollama"] = "mock",
    confirm_live: bool = False,
    mock_provider=None,
):
    """No analyzer or search here. Failed B yields a separate not-run dependency record."""
    prepared = prepare_c(db, case, b_record, profile)
    if isinstance(prepared, dict):
        return prepared
    b = json.loads(b_record.read_bytes())
    binding = b["binding"]
    body = {"request_id": request_id, "expected_result_sha256": binding["result_sha256"]}
    if mode == "ollama":
        if (
            confirm_live is not True
            or runtime_profile()[1] != profile
            or mock_provider is not None
            or b["mode"] != "ollama"
        ):
            raise ValueError("C requires its own consent, profile and fresh runtime gate")
        record = reviewer.run_ollama_review(
            db, binding["case_package_id"], binding["session_id"], OllamaAIReviewRequest(**body, confirm_live=True)
        )
    elif mode == "mock":
        record = reviewer.run_review(
            db, binding["case_package_id"], binding["session_id"], AIReviewRequest(**body), provider=mock_provider
        )
    else:
        raise ValueError("Unknown review mode")
    return record.model_dump(mode="json")
