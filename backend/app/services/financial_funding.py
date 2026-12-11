"""Source-bound financing mentions, allocations and request decisions; no arithmetic."""

import re
from dataclasses import replace

from app.services.analysis_pipeline import VerifiedCitation
from app.services.financial_context import (
    antecedent_funding_links,
    estimate_supersessions,
    funding_state,
    funding_years,
    item_anchor,
    same_block,
    source_sentences,
)
from app.services.financial_evidence import signal_value
from app.services.financial_support import support_funding_links
from app.services.financial_verification import concrete_subject

SOURCE = re.compile(r"fedezet|finanszíroz|\bforrás\w*|\bkeret\w*|\btámogatás\w*|előirányzat", re.I)
GRANT = re.compile(
    r"\btámogatást\b|\btámogatás(?:i)? (?:összeg|kérel|igény)|saját forrásként|forrásként.{0,30}elkülön", re.I
)
ABSENCE = re.compile(
    r"nincs (?:kijelölt|megnevezett|adat)|nincs adat|nem (?:közöl|rendelkezik|tartalmaz|részletez)|nem ismert|ismeretlen|nem jelölték ki|forrás nélkül",
    re.I,
)
SERVICE = re.compile(r"támogatásának.{0,35}(?:havidíj|díj)|támogatási szolgáltatás", re.I)
STOP = set(
    "a az és de csak e ez ezt ennek ugyanennek saját belső jegyzet értesítő forrás finanszírozás költségvetési támogatás hivatal önkormányzat város projekt program keret egyszeri havi éves évi évben évre költség kiadás összeg ár díj tervezett nettó bruttó jóváhagyott aláírt szolgáltatási szerződés szerződéses becslés beszerzés beruházás feladat teljes részfinanszírozás fennmaradó igény adójelleg felhasználás".split()
)
STOP.update(
    "után alapján szerinti legutóbbi még nincs nem van erre célra kizárólag erről ezt annak amely ezt előzmény kezdeti havidíj havidí rendelkezés használható".split()
)


def words(text):
    text = re.sub(r"\b(?:[A-ZÁÉÍÓÖŐÚÜŰ][\w-]*\s+){1,4}(?:Hivatal\w*|Önkormányzat\w*|Város)\b", " ", text)
    result = set()
    for token in re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", text.casefold()):
        if token in STOP:
            continue
        token = re.sub(r"(?:ként|nak|nek|ban|ben|ból|ből|hoz|hez|höz|ra|re|tól|től|ért)$", "", token)
        token = re.sub(r"(?:ának|ének|ása|ése|ja|je|át|ét)$", "", token)
        if token.endswith("i") and len(token) > 5:
            token = token[:-1]
        if len(token) > 6 and token.endswith(("a", "e")):
            token = token[:-1]
        token = re.sub(r"elem$", "elm", token)
        if (
            token not in STOP
            and len(token) > 3
            and not re.search(
                r"^(?:tervez|jóváhagy|igény|kérel|támogat|forrás|keret|hagyt|elutasít|szerepel|megad|közöl|fizet|rögzít|biztosít|használ|felhasznál|elkülön|rendelkez)",
                token,
            )
        ):
            result.add(token)
    return result


def link_citations(link, segments):
    by_id = {s.id: s for s in segments}
    citations = []
    for identity in link.get("sources", [link["citation"].identity]):
        sid, start, end = identity
        segment = by_id[sid]
        citations.append(
            VerifiedCitation(sid, segment.page_number, segment.section, start, end, segment.text[start:end])
        )
    return citations


def project_headers(segments):
    headers = []
    for s in segments:
        for match in re.finditer(r"(?im)^\s*(?:Projekt|Program)\s*:\s*([^\n]+)", s.text):
            start, end = match.span(1)
            headers.append(
                (VerifiedCitation(s.id, s.page_number, s.section, start, end, s.text[start:end]), words(match[1]))
            )
    return headers


def header_for(citation, headers):
    earlier = [
        (h, tokens)
        for h, tokens in headers
        if h.segment_id == citation.segment_id and h.source_end <= citation.source_start
    ]
    return max(earlier, key=lambda pair: pair[0].source_end) if earlier else None


def compatible(item, citation):
    years, period = funding_years(citation.source_excerpt), signal_value("period", citation.source_excerpt)
    return (not years or (len(years) == 1 and item.output.fiscal_year in years)) and (
        period == "UNKNOWN" or item.output.period == period
    )


def reference_events(segments):
    events, unresolved = [], []
    for citation in source_sentences(segments):
        text = citation.source_excerpt
        if re.search(r"elutasít|utasított\w* el", text, re.I) and funding_state(text) == "REJECTED":
            if re.search(r"^(?:Ezt|Ezen|Ezt a)\b.*kérel|^(?:A|Az)\s+.*kérel", text, re.I):
                years = funding_years(text)
                candidates = [
                    e
                    for e in events
                    if e["funding_state"] == "REQUESTED"
                    and e["citation"].segment_id == citation.segment_id
                    and same_block(
                        next(s for s in segments if s.id == citation.segment_id),
                        e["citation"].source_end,
                        citation.source_start,
                    )
                    and citation.source_start - e["citation"].source_end <= 400
                    and (not years or years == funding_years(e["citation"].source_excerpt))
                ]
                if not re.match(r"^(?:Ezt|Ezen)\b", text, re.I) and not re.match(
                    r"^(?:A|Az)\s+(?:támogatási\s+)?kérelm", text, re.I
                ):
                    candidates = [e for e in candidates if words(text) & words(e["citation"].source_excerpt)]
                if len(candidates) == 1:
                    event = candidates[0]
                    event.update(funding_state="REJECTED", historical_state="REQUESTED", decision_status="REJECTED")
                    event["proofs"].append(citation)
                else:
                    unresolved.append(
                        {
                            "source": citation.identity,
                            "status": "AMBIGUOUS_REQUEST_DECISION",
                            "candidate_sources": [e["citation"].identity for e in candidates],
                        }
                    )
                continue
        if (
            not SOURCE.search(text)
            or len(text) > 512
            or (SERVICE.search(text) and not re.search(r"forrás|keret|finanszíroz", text, re.I))
        ):
            continue
        # A negated applicability/cross-project sentence is not another source allocation.
        primary = text.split(";", 1)[0]
        if ABSENCE.search(primary) or re.search(
            r"nem használható|nem biztosít|nem jóváhagyott finanszírozás", primary, re.I
        ):
            continue
        state = funding_state(text)
        concrete = bool(
            re.search(
                r"keret|saját forrás|támogatást|forrás(?:a|ául)",
                text,
                re.I,
            )
        )
        if not concrete:
            continue
        events.append(
            {
                "citation": citation,
                "proofs": [citation],
                "funding_state": state,
                "historical_state": "REQUESTED" if state == "REJECTED" else None,
                "decision_status": "REJECTED" if state == "REJECTED" else None,
                "concrete": concrete,
                "coverage_extent": "PARTIAL_EXPLICIT" if re.search(r"részfinanszíroz", text, re.I) else "UNSPECIFIED",
            }
        )
    return events, unresolved


def resolve_funding(items, segments):
    headers = project_headers(segments)
    anchors = {i.output_id: item_anchor(i) for i in items}
    components = {
        i.output_id
        for i in items
        if anchors[i.output_id]
        and not i.support_context
        and GRANT.search(anchors[i.output_id].source_excerpt)
        and not SERVICE.search(anchors[i.output_id].source_excerpt)
    }
    expenses = [i for i in items if i.output_id not in components and not i.support_context]
    keys = {
        i.output_id: words(i.output.financial_subject or "") & words(anchors[i.output_id].source_excerpt)
        if anchors[i.output_id] and concrete_subject(i.output.financial_subject)
        else set()
        for i in items
    }
    events, decisions = reference_events(segments)
    links, references = support_funding_links(items, segments)
    protected_support_sources = {
        tuple(source)
        for item in items
        if item.support_context
        for source in [
            *item.support_context["fields"]["amount_type"]["sources"],
            *item.support_context["role_sources"],
            *item.support_context["backend_relationship_sources"],
            *(item.support_context.get("funding_link") or {}).get("sources", []),
        ]
    }
    legacy = antecedent_funding_links(expenses, segments)[1]
    for event in events:
        citation, proofs = event["citation"], event["proofs"]
        if citation.identity in protected_support_sources:
            continue
        tokens = words(citation.source_excerpt)
        component = next(
            (
                i
                for i in items
                if i.output_id in components
                and anchors[i.output_id].segment_id == citation.segment_id
                and citation.source_start <= anchors[i.output_id].source_start
                and anchors[i.output_id].source_end <= citation.source_end
            ),
            None,
        )
        candidates = []
        for item in expenses:
            anchor = anchors[item.output_id]
            if (
                not anchor
                or not keys[item.output_id]
                or anchor.segment_id != citation.segment_id
                or not compatible(item, citation)
            ):
                continue
            h, sh = header_for(anchor, headers), header_for(citation, headers)
            if h and sh and h[0].identity != sh[0].identity:
                continue
            project_label = re.search(
                r"((?:[\w-]+\s+){1,4})(?:projekthez|projektnek|programhoz|projekt\b)", citation.source_excerpt, re.I
            )
            if h and project_label:
                named_project = words(project_label[1])
                if named_project and not (named_project & h[1]):
                    continue
            named = bool(keys[item.output_id]) and keys[item.output_id] <= tokens
            if named and not re.search(r"\bmásik\b|\beltérő\b", citation.source_excerpt, re.I):
                candidates.append((item, "EXPLICIT_ITEM_NAME", []))
        if len(candidates) > 1:
            exclusive = [
                candidate
                for candidate in candidates
                if any(
                    word in tokens and sum(word in keys[i.output_id] for i in expenses) == 1
                    for word in keys[candidate[0].output_id]
                )
            ]
            if len(exclusive) == 1:
                candidates = exclusive
        # An explicitly named project is usable only if its header is uniquely identified.
        if (
            not candidates
            and not re.search(r"\bmásik\b|\beltérő\b", citation.source_excerpt, re.I)
            and re.search(r"projekt|program", citation.source_excerpt, re.I)
        ):
            matched = [(h, k) for h, k in headers if k & tokens]
            if len(matched) == 1:
                header, _ = matched[0]
                scoped = [
                    i
                    for i in expenses
                    if anchors[i.output_id]
                    and header_for(anchors[i.output_id], headers)
                    and header_for(anchors[i.output_id], headers)[0].identity == header.identity
                    and compatible(i, citation)
                ]
                totals = [i for i in scoped if i.economic_role == "EXPENSE_TOTAL"]
                if len(totals or scoped) == 1:
                    candidates = [(i, "EXPLICIT_UNIQUE_PROJECT", [header]) for i in totals or scoped]
        # Verified explicit generic antecedents are retained; proximity alone is insufficient.
        if not candidates:
            matches = [link for link in legacy if link["citation"].identity == citation.identity]
            for link in matches:
                item = next(i for i in expenses if i.output_id == link["item_id"])
                if keys[item.output_id]:
                    candidates.append((item, link["method"], []))
        if len(candidates) > 1:
            views = (
                len(candidates) == 2
                and {i.output.vat_basis for i, _, _ in candidates} == {"NET", "GROSS"}
                and all(i.output.amount_type == "CONTRACTED" for i, _, _ in candidates)
                and len({(i.output.financial_subject, i.output.fiscal_year, i.output.period) for i, _, _ in candidates})
                == 1
                and any(
                    re.search(r"ugyanezen szerződés szerinti", anchors[i.output_id].source_excerpt, re.I)
                    for i, _, _ in candidates
                )
            )

            def same_scope(a, b):
                return all(
                    getattr(a.output, f) not in (None, "UNKNOWN") and getattr(a.output, f) == getattr(b.output, f)
                    for f in ("financial_subject", "currency", "vat_basis", "period", "amount_type", "fiscal_year")
                )

            related = estimate_supersessions([i for i, _, _ in candidates], segments, same_scope)[1]
            if not views and not related:
                candidates = []
        matching_projects = [(h, k) for h, k in headers if k & tokens]
        project = (
            matching_projects[0][0]
            if len(matching_projects) == 1
            and (
                len(matching_projects[0][1] & tokens) >= 2
                or re.search(r"projekt|program", citation.source_excerpt, re.I)
            )
            else None
        )
        reference = {
            "source": citation.identity,
            "state_sources": [p.identity for p in proofs],
            "funding_state": event["funding_state"],
            "decision_status": event["decision_status"],
            "historical_state": event["historical_state"],
            "component_item_id": component.output_id if component else None,
            "project_source": project.identity if project else None,
            "coverage_extent": event["coverage_extent"],
            "coverage": "NOT_ESTABLISHED",
            "relation_status": "LINKED" if candidates and event["concrete"] else "UNRESOLVED_ITEM_RELATION",
            "target_item_ids": [i.output_id for i, _, _ in candidates] if event["concrete"] else [],
        }
        references.append(reference)
        targets = candidates if event["concrete"] else []
        if component:
            targets = [*targets, (component, "FUNDING_COMPONENT_OWN_SOURCE", [])]
        for item, method, extra in targets:
            anchor = anchors[item.output_id]
            sources = list(dict.fromkeys(p.identity for p in [*proofs, anchor, *extra]))
            link = {
                "item_id": item.output_id,
                "component_item_id": component.output_id if component else None,
                "subject": item.output.financial_subject,
                "scope_fiscal_year": item.output.fiscal_year,
                "scope_period": item.output.period,
                "funding_fiscal_year": next(iter(funding_years(citation.source_excerpt)))
                if len(funding_years(citation.source_excerpt)) == 1
                else None,
                "funding_period": signal_value("period", citation.source_excerpt),
                "funding_state": event["funding_state"],
                "historical_state": event["historical_state"],
                "decision_status": event["decision_status"],
                "coverage": "NOT_ESTABLISHED",
                "coverage_extent": event["coverage_extent"],
                "active_source": event["funding_state"] == "APPROVED",
                "relation_status": "LINKED",
                "method": method,
                "sources": sources,
                "state_sources": [p.identity for p in proofs],
                "citation": citation,
            }
            links.append(link)
    updated = []
    for item in items:
        own = [link for link in links if link["item_id"] == item.output_id]
        active = [link for link in own if link["funding_state"] != "REJECTED"]
        source_values = list(dict.fromkeys(link["citation"].source_excerpt for link in active))
        # Distinct source sentences are not a verified synthetic funding source.
        value = source_values[0] if len(source_values) == 1 else None
        evidence = [c for link in own for c in link_citations(link, segments)]
        role = item.economic_role
        if item.output_id in components:
            role = (
                "FUNDING_REQUEST"
                if any(link["funding_state"] in ("REQUESTED", "REJECTED") for link in own)
                else "FUNDING_SOURCE"
            )
        updated.append(
            replace(
                item,
                output=item.output.model_copy(
                    update={"funding_source": value if value and len(value) <= 512 else None}
                ),
                economic_role=role,
                citations=list({c.identity: c for c in [*item.citations, *evidence]}.values()),
            )
        )
    return (
        updated,
        links,
        {"version": "source_bound_funding_v1", "references": references, "unresolved_decisions": decisions},
    )


def reconcile_funding_questions(questions, references):
    updated, actions = [], []
    for question in questions:
        rationale = question.output.rationale
        absence = re.search(
            r"nincs.{0,35}(?:referencia|finanszírozási forrás)|nem tartalmaz.{0,35}finanszírozási forrás",
            rationale,
            re.I,
        )
        supporting = [
            r
            for r in references
            if any(
                c.segment_id == r["source"][0] and c.source_start <= r["source"][1] and c.source_end >= r["source"][2]
                for c in question.citations
            )
        ]
        if absence and supporting:
            actions.append(
                {
                    "question_id": question.output.question_id,
                    "action": "CONTRADICTED_FUNDING_ABSENCE_NEUTRALIZED",
                    "sources": [r["source"] for r in supporting],
                }
            )
            question = replace(
                question,
                output=question.output.model_copy(
                    update={
                        "question": "Milyen feltételekkel használható fel a dokumentált finanszírozási forrás?",
                        "rationale": "A dokumentum forrásra utal; ez önmagában nem igazolja a teljes pénzügyi fedezetet.",
                    }
                ),
            )
        updated.append(question)
    return updated, actions
