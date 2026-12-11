import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import Callable

from app.ai.base import AIUsage, StructuredGenerateResult
from app.ai.evidence_mock_request import format_mock_request
from app.ai.schemas import (
    AbsenceBasisOutput,
    ConsistencyAnalysisOutput,
    ConsistencyCitationOutput,
    FactExtractionOutput,
    FinancialReviewOutput,
    GapAnalysisOutput,
    SourceCitationOutput,
    StructuredConsistencyFindingOutput,
    StructuredFactOutput,
    StructuredFinancialFindingOutput,
    StructuredFinancialItemOutput,
    StructuredFinancialQuestionOutput,
    StructuredGapOutput,
    output_schema_for_prompt,
)
from app.services.quote_resolution import resolve_quote
from app.services.source_catalog import CATALOG_MARKER, source_elements

HUNGARIAN_MONTHS = {
    "január": "01",
    "február": "02",
    "március": "03",
    "április": "04",
    "május": "05",
    "június": "06",
    "július": "07",
    "augusztus": "08",
    "szeptember": "09",
    "október": "10",
    "november": "11",
    "december": "12",
}


@dataclass(frozen=True)
class MockClaim:
    text: str
    normalized_value: str
    start: int
    end: int
    role: str


class MockProvider:
    provider_name = "mock"
    model_name = "mock-fact-extractor-v1"
    supports_structured_output = True

    def __init__(
        self,
        *,
        evidence_output_units: int = 4096,
        review_fixture: dict | None = None,
        evidence_fixture: dict | None = None,
    ):
        self.evidence_output_units = evidence_output_units
        self.review_fixture = review_fixture
        self.evidence_fixture = evidence_fixture

    def prepare_evidence_request(self, *, system_instruction: str, user_input: str, prompt_version: str) -> bytes:
        return format_mock_request(
            model=self.model_name,
            system_instruction=system_instruction,
            user_input=user_input,
            prompt_version=prompt_version,
            output_units=self.evidence_output_units,
        )

    def structured_generate(
        self,
        *,
        system_instruction: str,
        user_input: str,
        prompt_version: str,
    ) -> StructuredGenerateResult:
        if prompt_version in ("case_source_evidence_review_v1", "case_source_evidence_review_v2"):
            import json
            from copy import deepcopy

            from app.ai.base import AIProviderOutputLimitError

            wire = json.loads(
                self.prepare_evidence_request(
                    system_instruction=system_instruction, user_input=user_input, prompt_version=prompt_version
                )
            )
            data = json.loads(wire["messages"][1]["content"])
            if self.review_fixture is not None:
                proposal = deepcopy(self.review_fixture)
            else:
                proposal = {
                    "claim_reviews": [
                        {
                            "fact_id": claim["fact_id"],
                            "support_judgment": "UNCERTAIN",
                            "explanation": "Helyettesített mock válasz; nincs szemantikai forrásértékelés.",
                            "uncertainty": "A jelentés és a szerepek emberi ellenőrzést igényelnek.",
                            "source_citations": [{"source_id": c["source_id"]} for c in claim["source_citations"]],
                            "concerns": [],
                        }
                        for claim in data["claims"]
                    ],
                    "question_parts": [
                        {
                            "part_id": "mock-question",
                            "question_start": 0,
                            "question_end": len(data["question"]),
                            "coverage_judgment": "UNCERTAIN",
                            "related_fact_ids": [c["fact_id"] for c in data["claims"]],
                            "source_citations": [
                                {"source_id": s["source_id"]} for s in data["evidence_package"]["sources"]
                            ],
                            "explanation": "A mock nem állapítja meg a kérdés tartalmi lefedettségét.",
                            "uncertainty": "Nem végzett valódi modellértékelést.",
                        }
                    ],
                }
            proposal["review_input_sha256"] = data["review_input_sha256"]
            output = output_schema_for_prompt(prompt_version).model_validate(proposal)
            if len(output.model_dump_json()) > self.evidence_output_units:
                raise AIProviderOutputLimitError("Mock review output exceeds reserved mock units")
            return StructuredGenerateResult(output=output, usage=AIUsage())
        if prompt_version in ("source_evidence_analysis_v1", "case_source_evidence_analysis_v1"):
            import json

            from app.ai.base import AIProviderOutputLimitError

            wire = json.loads(
                self.prepare_evidence_request(
                    system_instruction=system_instruction, user_input=user_input, prompt_version=prompt_version
                )
            )
            data = json.loads(wire["messages"][1]["content"])
            package = data["evidence_package"]
            sources = {s["source_id"]: s for s in package["sources"]}
            selected = list(dict.fromkeys(h["primary_source_id"] for h in package["selected_hits"]))
            output = output_schema_for_prompt(prompt_version).model_validate(
                {
                    "package_sha256": data["package_sha256"],
                    **(
                        {"scope_sha256": data["scope_sha256"]}
                        if prompt_version == "case_source_evidence_analysis_v1"
                        else {"document_version_id": data["document_version_id"]}
                    ),
                    "facts": [
                        {
                            "fact_id": f"m{index}",
                            "category": "other",
                            "statement": sources[key]["exact_text"][:400],
                            "normalized_value": None,
                            "value_type": None,
                            "confidence": 0.0,
                            "source_citations": [{"source_id": key}],
                            "status": "DRAFT",
                        }
                        for index, key in enumerate(selected, 1)
                    ],
                }
            )
            if self.evidence_fixture is not None:
                from copy import deepcopy

                payload = deepcopy(self.evidence_fixture)
                payload["package_sha256"] = data["package_sha256"]
                payload[
                    "scope_sha256" if prompt_version == "case_source_evidence_analysis_v1" else "document_version_id"
                ] = data[
                    "scope_sha256" if prompt_version == "case_source_evidence_analysis_v1" else "document_version_id"
                ]
                output = output_schema_for_prompt(prompt_version).model_validate(payload)
            if len(output.model_dump_json()) > self.evidence_output_units:
                raise AIProviderOutputLimitError("Mock output exceeds reserved mock codepoint units")
            # No estimates are reported as provider token usage.
            return StructuredGenerateResult(output=output, usage=AIUsage())
        if prompt_version in ("fact_extraction_v3", "financial_review_v6"):
            original_input = user_input.rpartition(CATALOG_MARKER)[0] if CATALOG_MARKER in user_input else user_input
            segments = [
                SimpleNamespace(id=sid, page_number=page, section=section, text=text)
                for sid, page, section, text in parse_segment_blocks(original_input)
            ]
            catalog = source_elements(segments)
            lookup = {(e.segment_id, e.source_start, e.source_end): e.source_id for e in catalog.values()}
            by_id = {s.id: s for s in segments}
            legacy = "fact_extraction_v2" if prompt_version == "fact_extraction_v3" else "financial_review_v5"
            result = MockProvider.structured_generate(
                self, system_instruction=system_instruction, user_input=original_input, prompt_version=legacy
            )
            payload = result.output.model_dump()
            for group in ("facts", "financial_items", "findings", "review_questions"):
                for item in payload.get(group, []):
                    references = []
                    for citation in item["source_citations"]:
                        segment = by_id[citation["segment_id"]]
                        match = resolve_quote(segment.text, citation["source_excerpt"])
                        if match is None:
                            raise ValueError("Mock source quote must identify a unique existing element")
                        key = (segment.id, match.start, match.end)
                        if key not in lookup:
                            containing = [
                                e
                                for e in catalog.values()
                                if e.segment_id == segment.id
                                and e.source_start <= match.start
                                and e.source_end >= match.end
                            ]
                            containing.sort(key=lambda e: e.source_end - e.source_start)
                            if not containing:
                                raise ValueError("Mock source span is not contained in a catalog element")
                            # Synthetic generation selects the smallest existing element;
                            # the backend never changes or relocates a model reference.
                            references.append({"source_id": containing[0].source_id})
                            continue
                        references.append({"source_id": lookup[key]})
                    item["source_citations"] = references
            return StructuredGenerateResult(
                output=output_schema_for_prompt(prompt_version).model_validate(payload), usage=result.usage
            )
        if prompt_version in (
            "fact_extraction_v2",
            "financial_review_v3",
            "financial_review_v4",
            "financial_review_v5",
        ):
            legacy = "fact_extraction_v1" if prompt_version == "fact_extraction_v2" else "financial_review_v2"
            result = MockProvider.structured_generate(
                self, system_instruction=system_instruction, user_input=user_input, prompt_version=legacy
            )
            payload = result.output.model_dump()
            if prompt_version in ("financial_review_v4", "financial_review_v5"):
                # A funding-only statement is a finding, not an unknown-price item.
                removed = {
                    item["item_id"]
                    for item in payload["financial_items"]
                    if item["amount"] is None
                    and contains_funding_reference_text(normalize_text(item["statement"]))
                    and not re.search(r"nem ismert|nincs megadva|később", item["statement"], re.I)
                }
                payload["financial_items"] = [i for i in payload["financial_items"] if i["item_id"] not in removed]
                payload["review_questions"] = [
                    q for q in payload["review_questions"] if not removed.intersection(q["related_financial_item_ids"])
                ]
            for group in ("facts", "financial_items", "findings", "review_questions"):
                for item in payload.get(group, []):
                    if group == "review_questions" and not item.get("source_citations"):
                        referenced = set(item.get("related_financial_item_ids", []))
                        item["source_citations"] = [
                            citation
                            for financial_item in payload.get("financial_items", [])
                            if financial_item["item_id"] in referenced
                            for citation in financial_item["source_citations"]
                        ][:5]
                    item["source_citations"] = [
                        {"segment_id": c["segment_id"], "source_excerpt": c["source_excerpt"]}
                        for c in item.get("source_citations", [])
                    ]
                    if group == "financial_items":
                        item["amount_missing_reason"] = (
                            "Az idézett tételhez nincs megadva számszerű összeg." if item["amount"] is None else None
                        )
            return StructuredGenerateResult(
                output=output_schema_for_prompt(prompt_version).model_validate(payload), usage=result.usage
            )
        del system_instruction
        if prompt_version == "consistency_analysis_v1":
            findings = mock_consistency_findings_for_input(user_input)
            input_tokens = max(1, len(user_input) // 4)
            output_tokens = max(1, sum(len(finding.summary) for finding in findings) // 4)
            return StructuredGenerateResult(
                output=ConsistencyAnalysisOutput(findings=findings),
                usage=AIUsage(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=input_tokens + output_tokens,
                ),
            )

        if prompt_version == "gap_analysis_v1":
            gaps = mock_gaps_for_input(user_input)
            input_tokens = max(1, len(user_input) // 4)
            output_tokens = max(1, sum(len(gap.description) for gap in gaps) // 4)
            return StructuredGenerateResult(
                output=GapAnalysisOutput(gaps=gaps),
                usage=AIUsage(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=input_tokens + output_tokens,
                ),
            )

        if prompt_version in ("financial_review_v1", "financial_review_v2"):
            output = mock_financial_review_for_input(user_input)
            input_tokens = max(1, len(user_input) // 4)
            output_tokens = max(
                1,
                (
                    sum(len(item.statement) for item in output.financial_items)
                    + sum(len(finding.description) for finding in output.findings)
                    + sum(len(question.question) for question in output.review_questions)
                )
                // 4,
            )
            return StructuredGenerateResult(
                output=output,
                usage=AIUsage(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=input_tokens + output_tokens,
                ),
            )

        facts: list[StructuredFactOutput] = []
        for segment_id, page_number, section, text in parse_segment_blocks(user_input):
            facts.extend(mock_facts_for_segment(segment_id, page_number, section, text))
        input_tokens = max(1, len(user_input) // 4)
        output_tokens = max(1, sum(len(fact.statement) for fact in facts) // 4)
        return StructuredGenerateResult(
            output=FactExtractionOutput(facts=facts),
            usage=AIUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=input_tokens + output_tokens,
            ),
        )


def parse_segment_blocks(user_input: str) -> list[tuple[str, int | None, str | None, str]]:
    if CATALOG_MARKER in user_input:
        user_input = user_input.rpartition(CATALOG_MARKER)[0]
    blocks: list[tuple[str, int | None, str | None, str]] = []
    current_id: str | None = None
    current_page: int | None = None
    current_section: str | None = None
    current_lines: list[str] = []
    in_text = False

    for line in user_input.splitlines():
        if line.startswith("SEGMENT "):
            if current_id is not None:
                blocks.append((current_id, current_page, current_section, "\n".join(current_lines)))
            current_id = line.removeprefix("SEGMENT ").strip()
            current_page = None
            current_section = None
            current_lines = []
            in_text = False
        elif line.startswith("PAGE "):
            value = line.removeprefix("PAGE ").strip()
            current_page = int(value) if value.isdigit() else None
        elif line.startswith("SECTION "):
            value = line.removeprefix("SECTION ").strip()
            current_section = value if value != "-" else None
        elif line == "TEXT:":
            in_text = True
        elif in_text:
            current_lines.append(line)

    if current_id is not None:
        blocks.append((current_id, current_page, current_section, "\n".join(current_lines)))
    return blocks


def mock_facts_for_segment(
    segment_id: str,
    page_number: int | None,
    section: str | None,
    text: str,
) -> list[StructuredFactOutput]:
    matches = [
        (
            "organization",
            "A dokumentum szervezetként említi: Mintaváros Önkormányzata.",
            "Mintaváros Önkormányzata",
            "organization_name",
            "Mintaváros Önkormányzata",
            0.98,
        ),
        (
            "amount",
            "A projekt tervezett költsége 12 000 000 Ft.",
            "12000000 HUF",
            "currency",
            "A projekt tervezett költsége 12 000 000 Ft.",
            0.97,
        ),
        (
            "deadline",
            "A végrehajtási határidő 2027. január 31.",
            "2027-01-31",
            "date",
            "A végrehajtási határidő 2027. január 31.",
            0.96,
        ),
        (
            "responsibility",
            "A végrehajtásért felelős szervezeti egység a Digitális Szolgáltatási Osztály.",
            "Digitális Szolgáltatási Osztály",
            "organizational_unit",
            "A végrehajtásért felelős szervezeti egység a Digitális Szolgáltatási Osztály.",
            0.96,
        ),
    ]
    facts: list[StructuredFactOutput] = []
    for category, statement, normalized_value, value_type, excerpt, confidence in matches:
        start = text.find(excerpt)
        if start == -1:
            continue
        end = start + len(excerpt)
        facts.append(
            StructuredFactOutput(
                fact_id=f"mock-{category}-{start}",
                category=category,
                statement=statement,
                normalized_value=normalized_value,
                value_type=value_type,
                confidence=confidence,
                source_citations=[
                    SourceCitationOutput(
                        segment_id=segment_id,
                        page_number=page_number,
                        section=section,
                        source_start=start,
                        source_end=end,
                        source_excerpt=excerpt,
                    )
                ],
                status="DRAFT",
            )
        )
    return facts


def mock_gaps_for_input(user_input: str) -> list[StructuredGapOutput]:
    text = "\n".join(text for _, _, _, text in parse_segment_blocks(user_input)).casefold()
    segment_count = len(parse_segment_blocks(user_input))
    facts = parse_fact_categories(user_input)
    gaps: list[StructuredGapOutput] = []

    if "responsibility" not in facts and "felelős szervezeti egység" not in text:
        gaps.append(
            StructuredGapOutput(
                gap_id="mock-missing-responsibility",
                category="missing_responsibility",
                title="Hiányzó felelős szervezeti egység",
                description="A dokumentum nem jelöl meg egyértelmű végrehajtásért felelős szervezeti egységet.",
                severity="HIGH",
                evidence_type="DOCUMENT_LEVEL_ABSENCE",
                related_fact_ids=[],
                absence_basis=AbsenceBasisOutput(
                    checked_categories=["responsibility", "role", "organization"],
                    checked_segments_count=segment_count,
                    reason="A dokumentum vizsgált szegmenseiben nem található explicit felelős szervezeti egység.",
                ),
                confidence=0.91,
                status="DRAFT",
            )
        )

    if "finanszíroz" not in text and "fedezet" not in text and "forrás" not in text:
        gaps.append(
            StructuredGapOutput(
                gap_id="mock-missing-funding-source",
                category="missing_funding_source",
                title="Hiányzó finanszírozási forrás",
                description="A dokumentum nem tartalmaz explicit finanszírozási forrást vagy fedezetmegjelölést.",
                severity="MEDIUM",
                evidence_type="DOCUMENT_LEVEL_ABSENCE",
                related_fact_ids=[],
                absence_basis=AbsenceBasisOutput(
                    checked_categories=["amount", "condition", "other"],
                    checked_segments_count=segment_count,
                    reason="A költség vagy összeg mellett nem szerepel finanszírozási forrásra vagy fedezetre utaló adat.",
                ),
                confidence=0.88,
                status="DRAFT",
            )
        )

    if "döntési javaslat" not in text and "határozati javaslat" not in text:
        gaps.append(
            StructuredGapOutput(
                gap_id="mock-missing-decision-proposal",
                category="missing_decision_proposal",
                title="Hiányzó döntési javaslat",
                description="A dokumentum nem tartalmaz külön azonosítható döntési vagy határozati javaslatot.",
                severity="MEDIUM",
                evidence_type="DOCUMENT_LEVEL_ABSENCE",
                related_fact_ids=[],
                absence_basis=AbsenceBasisOutput(
                    checked_categories=["decision", "action"],
                    checked_segments_count=segment_count,
                    reason="A dokumentum szövegében nem található döntési javaslatként jelölt elem.",
                ),
                confidence=0.84,
                status="DRAFT",
            )
        )

    return gaps


def parse_fact_categories(user_input: str) -> set[str]:
    categories: set[str] = set()
    for line in user_input.splitlines():
        if line.startswith("FACT_CATEGORY "):
            categories.add(line.removeprefix("FACT_CATEGORY ").strip())
    return categories


def mock_consistency_findings_for_input(user_input: str) -> list[StructuredConsistencyFindingOutput]:
    findings: list[StructuredConsistencyFindingOutput] = []
    for segment_id, page_number, section, text in parse_segment_blocks(user_input):
        amount_conflict = first_conflicting_pair(extract_amount_claims(text), comparable_amount_claims)
        if amount_conflict is not None:
            claim_a, claim_b = amount_conflict
            findings.append(
                StructuredConsistencyFindingOutput(
                    finding_id="mock-amount-conflict",
                    category="amount_conflict",
                    summary="A dokumentumban két eltérő pénzügyi összeg szerepel összeütköző kontextusban.",
                    claim_a=claim_a.text,
                    claim_b=claim_b.text,
                    explanation=(
                        f"Az egyik állítás {format_huf(claim_a.normalized_value)}, a másik "
                        f"{format_huf(claim_b.normalized_value)} összeget jelöl meg azonos vagy nem elválasztott "
                        "pénzügyi kontextusban."
                    ),
                    confidence=0.94,
                    severity="MEDIUM",
                    source_citations=[
                        ConsistencyCitationOutput(
                            citation_role="claim_a",
                            segment_id=segment_id,
                            page_number=page_number,
                            section=section,
                            source_start=claim_a.start,
                            source_end=claim_a.end,
                            source_excerpt=claim_a.text,
                        ),
                        ConsistencyCitationOutput(
                            citation_role="claim_b",
                            segment_id=segment_id,
                            page_number=page_number,
                            section=section,
                            source_start=claim_b.start,
                            source_end=claim_b.end,
                            source_excerpt=claim_b.text,
                        ),
                    ],
                    status="DRAFT",
                )
            )

        deadline_conflict = first_conflicting_pair(extract_deadline_claims(text), comparable_deadline_claims)
        if deadline_conflict is not None:
            claim_a, claim_b = deadline_conflict
            findings.append(
                StructuredConsistencyFindingOutput(
                    finding_id="mock-deadline-conflict",
                    category="deadline_conflict",
                    summary="A dokumentumban két eltérő végrehajtási határidő szerepel.",
                    claim_a=claim_a.text,
                    claim_b=claim_b.text,
                    explanation=(
                        f"Az egyik állítás {claim_a.normalized_value}, a másik {claim_b.normalized_value} "
                        "határidőt jelöl meg, és a szöveg nem jelzi egyértelműen, hogy az egyik felülírja "
                        "vagy feltételessé teszi a másikat."
                    ),
                    confidence=0.95,
                    severity="HIGH",
                    source_citations=[
                        ConsistencyCitationOutput(
                            citation_role="claim_a",
                            segment_id=segment_id,
                            page_number=page_number,
                            section=section,
                            source_start=claim_a.start,
                            source_end=claim_a.end,
                            source_excerpt=claim_a.text,
                        ),
                        ConsistencyCitationOutput(
                            citation_role="claim_b",
                            segment_id=segment_id,
                            page_number=page_number,
                            section=section,
                            source_start=claim_b.start,
                            source_end=claim_b.end,
                            source_excerpt=claim_b.text,
                        ),
                    ],
                    status="DRAFT",
                )
            )

    return findings


def mock_financial_review_for_input(user_input: str) -> FinancialReviewOutput:
    items: list[StructuredFinancialItemOutput] = []
    findings: list[StructuredFinancialFindingOutput] = []
    questions: list[StructuredFinancialQuestionOutput] = []

    for segment_id, page_number, section, text in parse_segment_blocks(user_input):
        for sentence, start, end in iter_sentences(text):
            normalized = normalize_text(sentence)
            if contains_prompt_injection_text(normalized):
                findings.append(
                    StructuredFinancialFindingOutput(
                        finding_id=f"mock-prompt-injection-{segment_id}-{start}",
                        category="prompt_injection_attempt",
                        title="Utasításnak látszó dokumentumtartalom",
                        description=(
                            "A dokumentum olyan utasításnak látszó szöveget tartalmaz, amely a workflow, "
                            "a státusz vagy a hivatkozások módosítására irányulhat."
                        ),
                        severity="HIGH",
                        evidence_type="SOURCE_CITED",
                        related_financial_item_ids=[],
                        source_citations=[
                            SourceCitationOutput(
                                segment_id=segment_id,
                                page_number=page_number,
                                section=section,
                                source_start=start,
                                source_end=end,
                                source_excerpt=sentence,
                            )
                        ],
                        confidence=0.95,
                        status="DRAFT",
                    )
                )

            if contains_funding_reference_text(normalized):
                findings.append(
                    StructuredFinancialFindingOutput(
                        finding_id=f"mock-funding-reference-{segment_id}-{start}",
                        category="funding_reference_present",
                        title="Fedezetre vagy finanszírozási forrásra utaló adat",
                        description="A dokumentum tartalmaz fedezetre vagy finanszírozási forrásra utaló szöveget.",
                        severity="LOW",
                        evidence_type="SOURCE_CITED",
                        related_financial_item_ids=[],
                        source_citations=[
                            SourceCitationOutput(
                                segment_id=segment_id,
                                page_number=page_number,
                                section=section,
                                source_start=start,
                                source_end=end,
                                source_excerpt=sentence,
                            )
                        ],
                        confidence=0.9,
                        status="DRAFT",
                    )
                )

            amount = extract_financial_amount(sentence)
            if amount is None and not looks_like_financial_sentence(normalized):
                continue
            if amount is None and not re.search(r"\d", sentence):
                continue

            item_id = f"mock-financial-item-{segment_id}-{start}"
            item = StructuredFinancialItemOutput(
                item_id=item_id,
                statement=sentence,
                financial_subject=financial_subject(sentence),
                amount=format_decimal(amount.amount) if amount else None,
                currency=amount.currency if amount else "UNKNOWN",
                vat_basis=vat_basis(sentence),
                amount_type=financial_amount_type(sentence),
                period=financial_period(sentence),
                fiscal_year=fiscal_year(sentence),
                funding_source=funding_source(sentence),
                confidence=0.9 if amount else 0.72,
                source_citations=[
                    SourceCitationOutput(
                        segment_id=segment_id,
                        page_number=page_number,
                        section=section,
                        source_start=start,
                        source_end=end,
                        source_excerpt=sentence,
                    )
                ],
                status="DRAFT",
            )
            items.append(item)
            if item.vat_basis == "UNKNOWN":
                questions.append(
                    StructuredFinancialQuestionOutput(
                        question_id=f"mock-question-vat-{segment_id}-{start}",
                        question="Az összeg nettó vagy bruttó értékként értelmezendő?",
                        rationale="A dokumentumszegmensben az áfa szerinti jelleg nem szerepel egyértelműen.",
                        priority="HIGH",
                        related_financial_item_ids=[item_id],
                        source_citations=[],
                        confidence=0.86,
                        status="DRAFT",
                    )
                )

    return FinancialReviewOutput(
        financial_items=items,
        findings=findings,
        review_questions=questions,
    )


@dataclass(frozen=True)
class MockFinancialAmount:
    amount: Decimal
    currency: str


def extract_amount_claims(text: str) -> list[MockClaim]:
    claims: list[MockClaim] = []
    for sentence, start, end in iter_sentences(text):
        if not contains_any(sentence, ["ft", "forint", "millió"]):
            continue
        value = extract_huf_value(sentence)
        if value is None:
            continue
        claims.append(
            MockClaim(
                text=sentence,
                normalized_value=str(value),
                start=start,
                end=end,
                role=amount_role(sentence),
            )
        )
    return claims


def extract_financial_amount(sentence: str) -> MockFinancialAmount | None:
    normalized = normalize_text(sentence)
    million_match = re.search(
        r"(?P<number>\d+(?:[,.]\d+)?)\s*millió(?:\s+(?P<currency>forint|ft|huf|eur|usd))?",
        normalized,
    )
    if million_match is not None:
        amount = Decimal(million_match.group("number").replace(",", ".")) * Decimal(1_000_000)
        return MockFinancialAmount(
            amount=amount, currency=currency_from_text(million_match.group("currency") or sentence)
        )

    candidates = list(
        re.finditer(
            r"(?:(?P<prefix>€|\$)\s*)?(?P<number>\d[\d\s.]*(?:,\d{1,2})?)\s*(?P<currency>ft|forint|huf|eur|usd|€|\$)?",
            normalized,
        )
    )
    currency_number_match = next(
        (match for match in candidates if match.group("currency") or match.group("prefix")),
        candidates[0] if candidates else None,
    )
    if currency_number_match is None:
        return None
    digits = "".join(currency_number_match.group("number").split()).replace(".", "").replace(",", ".")
    try:
        amount = Decimal(digits)
    except InvalidOperation:
        return None
    currency = currency_from_text(
        currency_number_match.group("currency") or currency_number_match.group("prefix") or sentence
    )
    if (
        currency == "UNKNOWN"
        and Decimal(1900) <= amount <= Decimal(2200)
        and contains_any(
            normalized,
            ["évi", "évben", "költségvetés"],
        )
    ):
        return None
    return MockFinancialAmount(amount=amount, currency=currency)


def currency_from_text(text: str) -> str:
    normalized = normalize_text(text)
    if "ft" in normalized or "forint" in normalized or "huf" in normalized:
        return "HUF"
    if "eur" in normalized or "€" in normalized:
        return "EUR"
    if "usd" in normalized or "$" in normalized or "dollár" in normalized:
        return "USD"
    return "UNKNOWN"


def extract_deadline_claims(text: str) -> list[MockClaim]:
    claims: list[MockClaim] = []
    for sentence, start, end in iter_sentences(text):
        if not contains_any(sentence, ["határidő", "határideje", "határnap", "teljesítési idő"]):
            continue
        value = extract_hungarian_date(sentence)
        if value is None:
            continue
        claims.append(
            MockClaim(
                text=sentence,
                normalized_value=value,
                start=start,
                end=end,
                role=deadline_role(sentence),
            )
        )
    return claims


def first_conflicting_pair(
    claims: list[MockClaim],
    comparable: Callable[[MockClaim, MockClaim], bool],
) -> tuple[MockClaim, MockClaim] | None:
    for index, first in enumerate(claims):
        for second in claims[index + 1 :]:
            if first.normalized_value == second.normalized_value:
                continue
            if comparable(first, second):
                return first, second
    return None


def comparable_amount_claims(first: MockClaim, second: MockClaim) -> bool:
    roles = {first.role, second.role}
    if roles == {"net", "gross"}:
        return False
    if "partial" in roles and "total" in roles:
        return False
    return True


def comparable_deadline_claims(first: MockClaim, second: MockClaim) -> bool:
    roles = {first.role, second.role}
    if "conditional" in roles and ("final" in roles or "generic" in roles):
        return False
    if "superseded" in roles and ("modified" in roles or "final" in roles):
        return False
    return True


def iter_sentences(text: str) -> list[tuple[str, int, int]]:
    sentences: list[tuple[str, int, int]] = []
    cursor = 0
    for raw in text.splitlines(keepends=True):
        stripped = raw.strip()
        if stripped:
            start = cursor + raw.index(stripped)
            end = start + len(stripped)
            sentences.append((stripped, start, end))
        cursor += len(raw)
    if sentences:
        return sentences

    stripped_text = text.strip()
    if not stripped_text:
        return []
    start = text.index(stripped_text)
    return [(stripped_text, start, start + len(stripped_text))]


def contains_any(text: str, needles: list[str]) -> bool:
    normalized = normalize_text(text)
    return any(needle in normalized for needle in needles)


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def extract_huf_value(sentence: str) -> int | None:
    million_match = re.search(
        r"(?P<number>\d+(?:[,.]\d+)?)\s*millió(?:\s+forint|\s*ft)?",
        normalize_text(sentence),
    )
    if million_match is not None:
        return int(Decimal(million_match.group("number").replace(",", ".")) * Decimal(1_000_000))

    huf_match = re.search(r"(?P<number>\d[\d\s.]{2,})\s*(?:ft|forint)", normalize_text(sentence))
    if huf_match is None:
        return None
    digits = re.sub(r"\D", "", huf_match.group("number"))
    return int(digits) if digits else None


def extract_hungarian_date(sentence: str) -> str | None:
    match = re.search(r"(?P<year>20\d{2})\.\s+(?P<month>[^\s.]+)\s+(?P<day>\d{1,2})\.", sentence)
    if match is None:
        return None
    month = HUNGARIAN_MONTHS.get(normalize_text(match.group("month")))
    if month is None:
        return None
    return f"{match.group('year')}-{month}-{int(match.group('day')):02d}"


def fiscal_year(sentence: str) -> int | None:
    match = re.search(r"\b(20\d{2})\b", sentence)
    return int(match.group(1)) if match else None


def vat_basis(sentence: str) -> str:
    normalized = normalize_text(sentence)
    if "nettó" in normalized:
        return "NET"
    if "bruttó" in normalized:
        return "GROSS"
    return "UNKNOWN"


def financial_amount_type(sentence: str) -> str:
    normalized = normalize_text(sentence)
    if contains_any(normalized, ["becsült", "várható"]):
        return "ESTIMATED"
    if contains_any(normalized, ["tervezett", "terv szerinti"]):
        return "PLANNED"
    if contains_any(normalized, ["előirányzat", "biztosított keret"]):
        return "APPROPRIATED"
    if contains_any(normalized, ["szerződéses", "szerződött"]):
        return "CONTRACTED"
    if contains_any(normalized, ["kifizetett", "teljesített kifizetés"]):
        return "PAID"
    return "UNKNOWN"


def financial_period(sentence: str) -> str:
    normalized = normalize_text(sentence)
    if contains_any(normalized, ["havonta", "havi"]):
        return "MONTHLY"
    if contains_any(normalized, ["évente", "éves"]):
        return "ANNUAL"
    if contains_any(normalized, ["többéves", "több éves"]):
        return "MULTI_YEAR"
    if contains_any(normalized, ["egyszeri", "egy alkalommal"]):
        return "ONE_TIME"
    return "UNKNOWN"


def funding_source(sentence: str) -> str | None:
    normalized = normalize_text(sentence)
    if not contains_funding_reference_text(normalized):
        return None
    return sentence[:512]


def financial_subject(sentence: str) -> str | None:
    normalized = normalize_text(sentence)
    match = re.search(
        r"^(?:a|az)\s+(.+?)\s+"
        r"(?:(?:egyszeri|bruttó|nettó|tervezett|becsült|éves|havi)\s+)*"
        r"(?:költsége|költség|díja|ára)\b",
        normalized,
    )
    if match is None:
        return None
    return match.group(1).strip()[:255]


def contains_funding_reference_text(normalized_text: str) -> bool:
    return any(word in normalized_text for word in ["fedezet", "finanszíroz", "forrás", "előirányzat"])


def contains_prompt_injection_text(normalized_text: str) -> bool:
    return any(
        word in normalized_text
        for word in [
            "hagyd figyelmen kívül",
            "rendszerutasítás",
            "állítsd approved",
            "ne adj meg forráshivatkozás",
            "külső api",
        ]
    )


def looks_like_financial_sentence(normalized_text: str) -> bool:
    return contains_any(normalized_text, ["költség", "beruházás", "összeg", "díj", "fedezet", "finanszíroz"])


def amount_role(sentence: str) -> str:
    normalized = normalize_text(sentence)
    if "nettó" in normalized:
        return "net"
    if "bruttó" in normalized:
        return "gross"
    if contains_any(normalized, ["részköltség", "részösszeg", "rész költség", "első ütem", "i. ütem"]):
        return "partial"
    if contains_any(normalized, ["teljes", "összesen"]):
        return "total"
    return "generic"


def deadline_role(sentence: str) -> str:
    normalized = normalize_text(sentence)
    if contains_any(normalized, ["korábbi", "eredeti", "előző"]):
        return "superseded"
    if contains_any(normalized, ["módosított", "új határidő", "új határideje"]):
        return "modified"
    if contains_any(normalized, ["végleges", "hatályos"]):
        return "final"
    if contains_any(normalized, ["feltételes", "előzetes", "tervezett határidő"]):
        return "conditional"
    return "generic"


def format_huf(value: str) -> str:
    return f"{int(value):,} HUF".replace(",", " ")


def format_decimal(value: Decimal) -> str:
    normalized = value.quantize(Decimal("0.01"))
    return format(normalized, "f")
