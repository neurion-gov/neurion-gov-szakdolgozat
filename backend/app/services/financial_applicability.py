"""Conservative, source-bound missingness checks after final financial projection."""

import re
from dataclasses import replace

from app.services.financial_funding import words

MISSING_FIELDS = {
    "missing_vat_basis": "vat_basis",
    "missing_currency": "currency",
    "missing_period": "period",
    "missing_fiscal_year": "fiscal_year",
    "missing_funding_reference": "funding_source",
}
DIMENSIONS = {
    "vat_basis": r"adójelleg\w*|nettó|bruttó|áfa(?:jelleg|tartalom)\w*",
    "currency": r"pénznem\w*|devizanem\w*",
    "period": r"időszak\w*|gyakoriság\w*|egyszeri|ismétlődő",
    "fiscal_year": r"költségvetési év\w*|pénzügyi év\w*",
    "funding_source": r"finanszíroz\w*|fedezet\w*|forrás\w*",
}
ABSENCE = re.compile(
    r"nincs|nincsen|nem (?:ismert|közöl|szerepel|tartalmaz|ad|részletez)|"
    r"hiányzik|hiányzó|ismeretlen|nem.{0,30}(?:megad|megnevez|részletez)",
    re.I,
)


def occurrence(record):
    return {
        "output": record.output.model_dump(mode="json"),
        "sources": [list(c.identity) for c in record.citations],
        "source_excerpts": [c.source_excerpt for c in record.citations],
    }


def document_applicability(segments, items):
    """A declaration is necessary, never sufficient in the presence of real costs."""
    declarations, examples, contradictions = [], [], []
    for segment in segments:
        text = segment.text
        ignored = []
        for match in re.finditer(
            r"[^\n.!?]*(?:nem tartalmaz[^\n.!?]*(?:beszerz|költségterv|pénzügyi döntés)|"
            r"nem pénzügyi (?:dokumentum|anyag)|semmilyen tényleges projektösszeget nem közöl)[^\n.!?]*[.!?]?",
            text,
            re.I,
        ):
            if re.search(
                r"\d[\d\s.,]*\s*(?:Ft|HUF|EUR|USD|forint|euró)\b|"
                r"\b(?:ára|havidíja|költsége|fizetendő)\b|beszerzést tervez|"
                r"\b(?:ha|amennyiben)\b|téves állítás|nem igaz",
                match[0],
                re.I,
            ):
                contradictions.append([segment.id, *match.span()])
                continue
            ignored.append(match.span())
            declarations.append([segment.id, *match.span()])
        # Ignore only an explicitly bounded educational quotation, not arbitrary quotes.
        for match in re.finditer(r"„[^”]+”|\"[^\"]+\"", text):
            before = text[max(0, match.start() - 240) : match.start()]
            qualifier = re.search(r"nem valós (?:projektadat|pénzügyi adat):\s*$", before, re.I)
            if (
                re.search(r"oktatási példa|oktatási példája", before, re.I)
                and qualifier
                and not re.search(r"[”\"]", before)
            ):
                # The explicit non-real qualifier is not itself real financial
                # content. Do not hide anything preceding that bounded qualifier.
                ignored.append((match.start() - len(before) + qualifier.start(), match.end()))
                examples.append([segment.id, *match.span()])
        visible = list(text)
        for start, end in ignored:
            visible[start:end] = " " * (end - start)
        for match in re.finditer(
            r"[+−-]?\d[\d\s.,]*\s*(?:Ft|HUF|EUR|USD|forint|euró)\b|"
            r"(?:ára|havidíja|költsége|fizetendő|támogatási összeg)\b|"
            r"(?:finanszíroz\w*|jóváhagyott keret|beszerz\w*|költség\w*|pénzügy\w*|fedezet\w*)",
            "".join(visible),
            re.I,
        ):
            contradictions.append([segment.id, *match.span()])
    proven = bool(declarations) and not items and not contradictions
    return {
        "status": "PROVEN_NON_FINANCIAL" if proven else "NOT_ESTABLISHED",
        "declaration_sources": declarations,
        "educational_quote_sources": examples,
        "contradictory_financial_sources": contradictions,
        "verified_item_ids": [i.output_id for i in items],
        "rule": "DECLARATION_AND_NO_CONTRADICTING_FINANCIAL_CONTENT_NOT_EMPTY_LIST_ALONE",
    }


def scope(record, items):
    """IDs first; otherwise original item spans or unique source-supported subject words."""
    ids = record.output.related_financial_item_ids
    text = " ".join(getattr(record.output, key, "") for key in ("title", "description", "question", "rationale"))
    if ids:
        selected = [i for i in items if set(ids) & set(i.output_ids)]
        if set(ids) <= {alias for i in selected for alias in i.output_ids}:
            return selected, "EXPLICIT_ITEM_ORIGINS"
        return [], "UNRESOLVED_ITEM_ORIGINS"
    named = []
    for item in items:
        if not item.source_anchor:
            continue
        own = next((c.source_excerpt for c in item.citations if c.identity == item.source_anchor), "")
        subject = words(item.output.financial_subject or "") & words(own)
        if len(subject & words(text)) >= 2:
            named.append(item)
    if len(named) == 1:
        candidate = named[0]
        years = {int(year) for year in re.findall(r"\b(?:19|20|21)\d{2}\b", text)}
        if years and years != {candidate.output.fiscal_year}:
            return [], "SUBJECT_WITH_UNRESOLVED_OR_OTHER_YEAR"
        if record.citations and not any(
            c.segment_id == own.segment_id and c.source_start < own.source_end and own.source_start < c.source_end
            for c in record.citations
            for own in candidate.citations
        ):
            return [], "NAMED_SUBJECT_WITH_DIFFERENT_SOURCE"
        return named, "UNIQUE_SOURCE_SUPPORTED_SUBJECT"
    anchored = [
        i
        for i in items
        if i.source_anchor
        and any(
            c.segment_id == i.source_anchor[0]
            and c.source_start <= i.source_anchor[1]
            and c.source_end >= i.source_anchor[2]
            for c in record.citations
        )
    ]
    if anchored:
        return anchored, "VERIFIED_ITEM_SPANS"
    return [], "UNRESOLVED_SCOPE"


def field_proof(item, field, evidence):
    value = getattr(item.output, field)
    if value in (None, "UNKNOWN"):
        return []
    return list(
        dict.fromkeys(
            tuple(source)
            for entry in evidence
            if entry["output_id"] in item.output_ids
            for source in entry.get("field_sources", {}).get(field, [])
        )
    )


def missing_question_fields(question):
    # Questions alone are not assertions of absence; inspect affirmative rationales.
    fields = set()
    for sentence in re.split(r"[.!?\n,;]|\bde\b", question.output.rationale):
        if ABSENCE.search(sentence):
            fields.update(field for field, pattern in DIMENSIONS.items() if re.search(pattern, sentence, re.I))
    return fields


def global_funding_absence(finding, items):
    """A document label does not turn an item-specific assertion into a global one."""
    selected, _ = scope(finding, items)
    if finding.output.related_financial_item_ids or selected:
        return False
    return bool(
        re.fullmatch(
            r"(?:a |az )?(?:vizsgált )?(?:dokumentum|irat|jegyzet)(?:ban|ben)? "
            r"(?:nem tartalmaz|nem nevez meg|nem közöl|nincs) (?:explicit |konkrét )?"
            r"(?:referencia (?:a )?)?(?:finanszírozási (?:forrás\w*|adat\w*)|forrás\w*|fedezet\w*)"
            r"(?: vagy (?:a )?(?:költségvetési )?fedezet\w*)?\.?",
            getattr(finding.output, "description", getattr(finding.output, "rationale", "")).strip(),
            re.I,
        )
    )


def qualified_gap(record, fields):
    text = " ".join(getattr(record.output, key, "") for key in ("title", "description", "question", "rationale"))
    patterns = [r"áfakulcs|elszámolási feltétel|teljes fedezet|részfinanszíroz|feltételes|feltételek"]
    if "funding_source" in fields or "fiscal_year" in fields:
        patterns.append(r"jóváhagy|megítélt|előirányzat")
    return any(re.search(pattern, text, re.I) for pattern in patterns)


def question_needs_review(question, fields):
    # A false premise must not discard another, still open question or qualification.
    text = question.output.question + " " + question.output.rationale
    mentioned = {field for field, pattern in DIMENSIONS.items() if re.search(pattern, text, re.I)}
    return bool(mentioned - fields) or qualified_gap(question, fields)


def funding_question_references(question, items, references):
    """A citation to somebody else's budget cannot justify rewriting an item question."""
    if qualified_gap(question, {"funding_source"}):
        return []
    if global_funding_absence(question, items):
        return references
    selected, _ = scope(question, items)
    if not selected:
        return []
    needed = {i.output_id for i in selected}
    matching = [r for r in references if set(r.get("target_item_ids", [])) & needed]
    covered = {origin for r in matching for origin in r.get("target_item_ids", [])}
    return matching if needed <= covered else []


def reconcile_applicability(findings, questions, items, segments, evidence):
    assessment = document_applicability(segments, items)
    actions, aliases = [], {}
    kept_findings, kept_questions = [], []
    scopes = {}
    for kind, records, kept in (("finding", findings, kept_findings), ("question", questions, kept_questions)):
        for record in records:
            origin = getattr(record.output, kind + "_id")
            fields = (
                {MISSING_FIELDS[record.output.category]}
                if (kind == "finding" and record.output.category in MISSING_FIELDS)
                else missing_question_fields(record)
                if kind == "question"
                else set()
            )
            if not fields:
                kept.append(record)
                continue
            selected, method = scope(record, items)
            scopes[kind, origin] = selected
            action = {
                "kind": kind,
                "origin_id": origin,
                "original": occurrence(record),
                "scope_method": method,
                "item_ids": [i.output_id for i in selected],
                "fields": sorted(fields),
            }
            if assessment["status"] == "PROVEN_NON_FINANCIAL" and fields == {"funding_source"}:
                actions.append(
                    {
                        **action,
                        "action": "SUPPRESSED_NOT_APPLICABLE",
                        "rule": "PROVEN_NON_FINANCIAL_DOCUMENT",
                        "sources": assessment["declaration_sources"],
                    }
                )
                continue
            proofs = {field: {i.output_id: field_proof(i, field, evidence) for i in selected} for field in fields}
            supported = [p for group in proofs.values() for p in group.values()]
            # Full suppression needs an unambiguous scope and evidence for every claimed absence.
            compound = qualified_gap(record, fields) or (kind == "question" and question_needs_review(record, fields))
            if supported and all(supported) and not compound:
                actions.append(
                    {
                        **action,
                        "action": "SUPPRESSED_CONTRADICTED_ABSENCE",
                        "rule": "ALL_RELATED_FINAL_FIELDS_HAVE_SOURCE_PROOF",
                        "field_proofs": proofs,
                    }
                )
                continue
            if not selected or any(supported) or compound:
                actions.append(
                    {
                        **action,
                        "action": "REVIEW_REQUIRED",
                        "rule": "UNRESOLVED_SCOPE_OR_PARTIALLY_CONTRADICTED_RATIONALE",
                        "field_proofs": proofs,
                    }
                )
            kept.append(record)

    # A shared document-level gap stays shared. Only identical, resolved item scopes merge.
    merged, by_gap = [], {}
    for finding in kept_findings:
        field = MISSING_FIELDS.get(finding.output.category)
        selected = scopes.get(("finding", finding.output.finding_id), [])
        if not field or not selected or qualified_gap(finding, {field}):
            merged.append(finding)
            continue
        key = field, tuple(sorted(i.output_id for i in selected))
        if key not in by_gap:
            by_gap[key] = len(merged)
            merged.append(finding)
            continue
        index = by_gap[key]
        target = merged[index]
        target_id = target.output.finding_id
        aliases[finding.output.finding_id] = target_id
        citations = {c.identity: c for c in [*target.citations, *finding.citations]}
        merged[index] = replace(
            target,
            citations=list(citations.values()),
            output=target.output.model_copy(
                update={
                    "related_financial_item_ids": [i.output_id for i in selected],
                    "severity": max(
                        (target.output.severity, finding.output.severity), key=("LOW", "MEDIUM", "HIGH").index
                    ),
                }
            ),
        )
        actions.append(
            {
                "kind": "finding",
                "origin_id": finding.output.finding_id,
                "action": "MERGED_SAME_ITEM_GAP",
                "rule": "SAME_MISSING_FIELD_AND_RESOLVED_ITEM_SCOPE",
                "severity_rule": "MAX_ORIGINAL_SEVERITY",
                "target_origin_id": target_id,
                "item_ids": [i.output_id for i in selected],
                "field": field,
                "original": occurrence(finding),
                "representative_before_merge": occurrence(target),
                "sources": [list(c.identity) for c in merged[index].citations],
            }
        )
    return (
        merged,
        kept_questions,
        aliases,
        {
            "version": "source_bound_missingness_v1",
            "document_applicability": assessment,
            "actions": actions,
            "review_required": any(a["action"] == "REVIEW_REQUIRED" for a in actions),
            "human_review": "UNREVIEWED",
        },
    )
