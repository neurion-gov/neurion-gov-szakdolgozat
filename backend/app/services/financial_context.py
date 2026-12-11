"""Narrow, source-bound funding and estimate relationships for financial review."""

import re
from dataclasses import replace

from app.services.analysis_pipeline import VerifiedCitation
from app.services.financial_evidence import YEAR, money_tokens, signal_value

FUNDING = re.compile(r"fedezet|finanszíroz|előirányzat|költségvetési keret|saját keret", re.I)
GENERIC_FUNDING = re.compile(r"^(?:A|Az)\s+(?:finanszírozás(?:i)? forrás|fedezet|forrás|beszerzéshez\b)", re.I)
ABSENT = re.compile(r"nincs|nem ismert|ismeretlen|nem szerepel|nem tartalmaz|nem biztosított", re.I)


def funding_years(text):
    years = {int(m.group(1)) for m in YEAR.finditer(text)}
    years.update(
        int(m.group(1))
        for m in re.finditer(r"\b((?:19|20|21)\d{2})-(?:as|es)\s+(?:\w+\s+){0,2}saját keret\b", text, re.I)
    )
    return years


def source_sentences(segments):
    for segment in segments:
        start = 0
        for boundary in re.finditer(r"\n+|[.!?](?=\s+[A-ZÁÉÍÓÖŐÚÜŰ]|\s*$)", segment.text):
            end = boundary.end() if boundary.group() in ".!?" else boundary.start()
            yield from sentence_slice(segment, start, end)
            start = boundary.end()
        yield from sentence_slice(segment, start, len(segment.text))


def sentence_slice(segment, start, end):
    part = segment.text[start:end]
    left, right = len(part) - len(part.lstrip()), len(part.rstrip())
    if right > left:
        yield VerifiedCitation(
            segment.id, segment.page_number, segment.section, start + left, start + right, part[left:right]
        )


def item_anchor(item):
    if item.source_anchor:
        return next((c for c in item.citations if c.identity == item.source_anchor), None)
    # The primary price clause is always narrower than its enclosing raw quote.
    candidates = [
        c
        for c in item.citations
        if any(amount == item.amount for amount, *_ in money_tokens(c.source_excerpt))
        and item.output.financial_subject
        and item.output.financial_subject.casefold() in c.source_excerpt.casefold()
    ]
    return min(candidates, key=lambda c: (c.source_end - c.source_start, c.source_start)) if candidates else None


def same_block(segment, left, right):
    return left <= right and not re.search(r"\n\s*\n|(?im:^\s*(?:projekt|program)\s*:)", segment.text[left:right])


def funding_state(text):
    rejected = re.search(r"elutasít\w*|utasított\w* el", text, re.I)
    if (
        rejected
        and not re.search(r"\bnem\s+(?:\w+\s+){0,3}$", text[: rejected.start()], re.I)
        and not re.search(r"\bha\b|\bamennyiben\b|esetén|\bvolna\b", text, re.I)
    ):
        return "REJECTED"
    conditional = bool(re.search(r"feltétel|esetén|\bha\b|amennyiben|\bmajd\b|elbírál|\bvolna\b", text, re.I))
    approved = re.search(r"jóváhagyott|jóváhagyt[áa]k|hagyt[áa]k jóvá|hagy jóvá|megítélt", text, re.I)
    if approved and (
        re.search(r"\bnem\s+(?:\w+\s+){0,3}$", text[: approved.start()], re.I)
        or re.search(r"jóváhagyása (?:még )?nem|jóváhagyás.{0,20}nem történt", text, re.I)
    ):
        approved = None
    if approved and not conditional:
        return "APPROVED"
    if re.search(r"kérelem|kérelm|igényelt|benyújt|elbírál", text, re.I):
        return "REQUESTED"
    planned = re.search(r"tervezett|tervezi|terveznek|tervezünk|\bterv\b", text, re.I)
    if planned and not re.search(r"\bnem\s+(?:\w+\s+){0,3}$", text[: planned.start()], re.I):
        return "PLANNED"
    return "UNKNOWN"


def funding_links(items, segments):
    from app.services.financial_funding import resolve_funding

    updated, links, _ = resolve_funding(items, segments)
    return updated, links


def antecedent_funding_links(items, segments):
    """Legacy explicit-anaphor checks retained for a single verified object scope."""
    by_id = {s.id: s for s in segments}
    anchors = {i.output_id: item_anchor(i) for i in items}
    sentences = list(source_sentences(segments))
    links = []
    for citation in sentences:
        text = citation.source_excerpt
        if (
            not FUNDING.search(text)
            or not re.search(r"fedezet|finanszíroz|forrás|saját keret", text, re.I)
            or ABSENT.search(text)
            or len(text) > 512
        ):
            continue
        subjects = {
            i.output.financial_subject
            for i in items
            if i.output.financial_subject and i.output.financial_subject.casefold() in text.casefold()
        }
        generic = bool(GENERIC_FUNDING.search(text))
        if not generic:
            continue
        for item in items:
            anchor = anchors[item.output_id]
            if anchor is None or anchor.segment_id != citation.segment_id:
                continue
            segment = by_id[citation.segment_id]
            if not same_block(
                segment, min(anchor.source_start, citation.source_start), max(anchor.source_end, citation.source_end)
            ):
                continue
            method = "EXPLICIT_SUBJECT"
            if subjects:
                if item.output.financial_subject not in subjects or len(subjects) != 1:
                    continue
            else:
                if not generic or not 0 <= citation.source_start - anchor.source_end <= 600:
                    continue
                if re.search(r"másik|eltérő|\bprojekt\b|\bprogram\b", text, re.I):
                    continue
                source_years = funding_years(text)
                funding_period = signal_value("period", text)
                preceding = [
                    i
                    for i in items
                    if anchors[i.output_id]
                    and anchors[i.output_id].segment_id == citation.segment_id
                    and anchors[i.output_id].source_end <= citation.source_start
                    and same_block(segment, anchors[i.output_id].source_end, citation.source_start)
                    and (not source_years or i.output.fiscal_year in source_years)
                    and (funding_period == "UNKNOWN" or i.output.period == funding_period)
                ]
                scopes = {(i.output.financial_subject, i.output.period, i.output.fiscal_year) for i in preceding}
                if len(scopes) != 1 or next(iter(scopes))[0] is None:
                    continue
                if len(preceding) > 1 and any(
                    i.output.period == "UNKNOWN" or i.output.fiscal_year is None for i in preceding
                ):
                    continue
                if re.match(r"^(?:A|Az)\s+beszerzéshez\b", text, re.I) and len(preceding) > 1:
                    if not (
                        len(preceding) == 2
                        and all(i.output.amount_type == "CONTRACTED" for i in preceding)
                        and {i.output.vat_basis for i in preceding} == {"NET", "GROSS"}
                        and any(
                            re.search(r"\bugyanezen szerződés szerinti\b", anchors[i.output_id].source_excerpt, re.I)
                            for i in preceding
                        )
                    ):
                        continue
                # An omitted neighbouring price must not disappear from scope checks.
                unknown_price = any(
                    s.segment_id == citation.segment_id
                    and s.source_end <= citation.source_start
                    and same_block(segment, s.source_end, citation.source_start)
                    and (
                        any(currency != "UNKNOWN" for *_, currency in money_tokens(s.source_excerpt))
                        or re.search(r"\b(?:ára|díja|költsége|összege)\b", s.source_excerpt, re.I)
                    )
                    and not any(
                        c.segment_id == s.segment_id
                        and c.source_start >= s.source_start
                        and c.source_end <= s.source_end
                        and any(value == i.amount for value, *_ in money_tokens(s.source_excerpt))
                        for i in items
                        for c in i.citations
                    )
                    for s in sentences
                )
                if unknown_price:
                    continue
                method = "SINGLE_SCOPE_ANTECEDENT"
            years = funding_years(text)
            period = signal_value("period", text)
            if len(years) > 1 or (years and item.output.fiscal_year not in years):
                continue
            if period != "UNKNOWN" and period != item.output.period:
                continue
            links.append(
                {
                    "item_id": item.output_id,
                    "subject": item.output.financial_subject,
                    "scope_fiscal_year": item.output.fiscal_year,
                    "scope_period": item.output.period,
                    "funding_fiscal_year": next(iter(years)) if years else None,
                    "funding_period": period,
                    "funding_state": funding_state(text),
                    "coverage": "NOT_ESTABLISHED",
                    "method": method,
                    "citation": citation,
                }
            )
    updated = []
    for item in items:
        evidence = {link["citation"].identity: link["citation"] for link in links if link["item_id"] == item.output_id}
        value = "\n".join(c.source_excerpt for c in evidence.values())
        updated.append(
            replace(
                item,
                output=item.output.model_copy(
                    update={"funding_source": value if value and len(value) <= 512 else None}
                ),
                citations=list({c.identity: c for c in [*item.citations, *evidence.values()]}.values()),
            )
        )
    return updated, links


def estimate_supersessions(items, segments, comparable):
    anchors = {i.output_id: item_anchor(i) for i in items}
    sentences = list(source_sentences(segments))
    relations = []
    for proof in sentences:
        text = proof.source_excerpt
        if not re.search(
            r"kifejezetten felülírja (?:az első változatot|a korábbi becslést|a régi becslést)", text, re.I
        ):
            continue
        if re.search(r"\bnem\b|talán|esetleg|feltétel|felülírhat", text, re.I):
            continue
        if re.search(r"másik|eltérő", text, re.I):
            continue
        candidates = []
        for old in items:
            a = anchors[old.output_id]
            if a is None or not re.search(r"első változat|korábbi becslés|régi becslés", a.source_excerpt, re.I):
                continue
            for new in items:
                b = anchors[new.output_id]
                if b is None or old is new or new.output.amount_type != "ESTIMATED" or not comparable(old, new):
                    continue
                if not re.search(r"javított|módosított|frissített|új becslés", b.source_excerpt, re.I):
                    continue
                if not (
                    a.segment_id == b.segment_id == proof.segment_id
                    and a.source_end <= b.source_start < proof.source_end
                ):
                    continue
                if not 0 <= proof.source_start - b.source_end <= 300:
                    continue
                segment = next(s for s in segments if s.id == proof.segment_id)
                if not same_block(segment, a.source_start, proof.source_end):
                    continue
                other_old = [
                    i
                    for i in items
                    if i.output_id != old.output_id
                    and anchors[i.output_id]
                    and comparable(old, i)
                    and anchors[i.output_id].segment_id == proof.segment_id
                    and anchors[i.output_id].source_start < proof.source_start
                    and same_block(segment, anchors[i.output_id].source_start, proof.source_end)
                    and re.search(
                        r"első változat|korábbi becslés|régi becslés", anchors[i.output_id].source_excerpt, re.I
                    )
                ]
                if other_old:
                    continue
                intervening = [
                    s
                    for s in sentences
                    if s.segment_id == proof.segment_id
                    and a.source_end < s.source_start < proof.source_start
                    and any(currency != "UNKNOWN" for *_, currency in money_tokens(s.source_excerpt))
                ]
                if len(intervening) != 1 or intervening[0].source_start != b.source_start:
                    continue
                if old.output.financial_subject.casefold() not in text.casefold() and not re.match(
                    r"^(?:A|Az) (?:javított|új|módosított) becslés kifejezetten felülírja", text, re.I
                ):
                    continue
                amounts = {amount for amount, *_, currency in money_tokens(text) if currency != "UNKNOWN"}
                if amounts and amounts != {new.amount}:
                    continue
                candidates.append((old, new))
        if len(candidates) == 1:
            old, new = candidates[0]
            relations.append({"old_item_id": old.output_id, "new_item_id": new.output_id, "citation": proof})
    updated = []
    for item in items:
        proofs = [r["citation"] for r in relations if item.output_id in (r["old_item_id"], r["new_item_id"])]
        updated.append(replace(item, citations=list({c.identity: c for c in [*item.citations, *proofs]}.values())))
    return updated, relations
