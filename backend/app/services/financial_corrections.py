"""Explicit signed expense adjustments and source-bound procurement relationships."""

import re
from dataclasses import replace
from decimal import Decimal

from app.services.financial_context import item_anchor, same_block, source_sentences
from app.services.financial_evidence import SIGNALS, clauses, fiscal_years, money_tokens, project_item, signal_value

CORRECTION = re.compile(r"\bkiadáskorrekció\w*|\bkiadási? korrekció\w*|\bkiadáscsökkentés\w*", re.I)
REFUND = re.compile(r"\bvisszautal\w*|\bvisszatérít\w*|\bvisszakap\w*", re.I)
UNCERTAIN = re.compile(r"\bnem\b|talán|esetleg|feltétel|tervez|\blehet\b|\bvolna\b|\bha\b|\bamennyiben\b", re.I)
ANAPHOR = re.compile(r"\b(?:ezt(?:\s+az összeget|\s+a tételt|\s+a visszautalást)?|ennek az összegét)\s+[−-]\s*\d", re.I)
SAME_PROCUREMENT = re.compile(r"\bugyan(?:ebből|ezen|annak|ehhez)\s+(?:(?:a|az)\s+)?beszerzés\w*\b", re.I)


def covers(citation, target):
    return (
        citation.segment_id == target.segment_id
        and citation.source_start <= target.source_start
        and citation.source_end >= target.source_end
    )


def monetary(citation):
    return [(value, currency) for value, *_, currency in money_tokens(citation.source_excerpt) if currency != "UNKNOWN"]


def source_clauses(segments):
    return [part for sentence in source_sentences(segments) for part in clauses(sentence)]


def project_signed_correction(item, amount, citations, segments):
    if amount is None:
        return None
    parts = source_clauses(segments)
    by_id = {segment.id: segment for segment in segments}
    candidates = []
    for signed in parts:
        text = signed.source_excerpt
        tokens = monetary(signed)
        if not CORRECTION.search(text) or UNCERTAIN.search(text) or len(tokens) != 1:
            continue
        value, currency = tokens[0]
        if value >= 0 or abs(value) != abs(amount):
            continue
        preceding = [
            part
            for part in parts
            if part.segment_id == signed.segment_id and part.source_end <= signed.source_start and monetary(part)
        ]
        cash = max(preceding, key=lambda part: part.source_end) if preceding else None
        linked_cash = bool(
            cash
            and REFUND.search(cash.source_excerpt)
            and not UNCERTAIN.search(cash.source_excerpt)
            and monetary(cash) == [(abs(value), currency)]
            and ANAPHOR.search(text)
            and not re.search(r"\bmásik\b|\beltérő\b", text, re.I)
            and same_block(by_id[signed.segment_id], cash.source_end, signed.source_start)
            and signed.source_start - cash.source_end <= 200
        )
        if linked_cash:
            signed_years = fiscal_years(text)
            if signed_years and signed_years != fiscal_years(cash.source_excerpt):
                linked_cash = False
            for field in ("vat_basis", "period"):
                declared = any(re.search(pattern, text, re.I) for pattern in SIGNALS[field].values())
                if declared and (
                    signal_value(field, text) == "UNKNOWN"
                    or signal_value(field, text) != signal_value(field, cash.source_excerpt)
                ):
                    linked_cash = False
            a, b = procurement(text), procurement(cash.source_excerpt)
            if a and b and a != b:
                linked_cash = False
        quoted_signed = any(covers(c, signed) for c in citations)
        quoted_cash = linked_cash and any(covers(c, cash) for c in citations)
        if not quoted_signed and not quoted_cash:
            continue
        anchor = cash if linked_cash else signed
        if amount >= 0 and any(
            part.identity not in (anchor.identity, signed.identity)
            and monetary(part) == [(abs(value), currency)]
            and any(covers(c, part) for c in citations)
            for part in parts
        ):
            raise ValueError("Quoted amount also identifies another positive financial item")
        proxy_amount = abs(value) if linked_cash else value
        projection = project_item(
            item.model_copy(update={"amount": format(proxy_amount, ".2f")}),
            proxy_amount,
            list({c.identity: c for c in [*citations, anchor]}.values()),
        )
        sources = list(dict.fromkeys([anchor.identity, signed.identity]))
        context = {
            "version": "explicit_expense_correction_v1",
            "raw_model_amount": item.amount,
            "signed_amount": format(value, ".2f"),
            "signed_source": signed.identity,
            "cash_source": cash.identity if linked_cash else None,
            "signed_procurement_subject": procurement(text),
            "model_quote_sources": [c.identity for c in citations],
            "backend_signed_sources": [] if quoted_signed else [signed.identity],
            "backend_cash_sources": [cash.identity] if linked_cash and not quoted_cash else [],
            "normalization_rule": "EXPLICIT_SIGNED_EXPENSE_CORRECTION_NOT_REFUND_WORD",
            "relation_status": "UNRESOLVED",
        }
        candidates.append(
            replace(
                projection,
                output=projection.output.model_copy(update={"amount": format(value, ".2f")}),
                citations=list({c.identity: c for c in [*projection.citations, signed]}.values()),
                field_sources={**projection.field_sources, "amount": sources},
                changes=sorted(
                    set(projection.changes) | ({"amount"} if item.amount != format(value, ".2f") else set())
                ),
                correction_context=context,
            )
        )
    if len(candidates) > 1:
        raise ValueError("Multiple signed expense corrections match the quoted source")
    return candidates[0] if candidates else None


def procurement(text):
    names = set()
    for word in re.finditer(r"\bbeszerzés(?:ére|ének|éből|éhez|énél|éről|ével|én|ét|e|ért|ből)\b", text, re.I):
        left = text[: word.start()]
        articles = list(re.finditer(r"\b(?:a|az)\s+", left, re.I))
        if articles and re.search(r"\b(?:és|valamint)\s*$", left[: articles[-1].start()], re.I):
            continue
        name = left[articles[-1].end() :].strip() if articles else ""
        if name and len(name.split()) <= 8 and re.fullmatch(r"[\w\s-]+", name) and not re.search(r"\d", name):
            names.add(" ".join(name.casefold().split()) + " beszerzés")
    return next(iter(names)) if len(names) == 1 else None


def link_expense_corrections(items, segments):
    by_id = {segment.id: segment for segment in segments}
    parts = source_clauses(segments)
    anchors = {item.output_id: item_anchor(item) for item in items}
    updated = {item.output_id: item for item in items}
    payments = [
        item
        for item in items
        if item.amount is not None
        and item.amount > 0
        and anchors[item.output_id]
        and signal_value("amount_type", anchors[item.output_id].source_excerpt) == "PAID"
        and not UNCERTAIN.search(anchors[item.output_id].source_excerpt)
        and procurement(anchors[item.output_id].source_excerpt)
    ]
    events, field_sources, grouped = [], {}, {}
    for item in items:
        if not item.correction_context:
            continue
        context = item.correction_context
        anchor = anchors[item.output_id]
        event = {
            "correction_item_id": item.output_id,
            "signed_source": context["signed_source"],
            "status": "UNRESOLVED_RELATION",
        }
        if anchor is None:
            events.append(event)
            continue
        if re.search(r"\bmásik\b|\beltérő\b", anchor.source_excerpt, re.I):
            event["status"] = "UNRESOLVED_DIFFERENT_PROCUREMENT"
            events.append(event)
            continue
        name = procurement(anchor.source_excerpt) or context.get("signed_procurement_subject")
        explicit_reference = bool(SAME_PROCUREMENT.search(anchor.source_excerpt))
        candidates = [
            payment
            for payment in payments
            if anchors[payment.output_id].segment_id == anchor.segment_id
            and anchors[payment.output_id].source_end <= anchor.source_start
            and anchor.source_start - anchors[payment.output_id].source_end <= 600
            and same_block(by_id[anchor.segment_id], anchors[payment.output_id].source_end, anchor.source_start)
            and (name is None or procurement(anchors[payment.output_id].source_excerpt) == name)
        ]
        if name is None:
            preceding = [
                part
                for part in parts
                if part.segment_id == anchor.segment_id and part.source_end <= anchor.source_start and monetary(part)
            ]
            nearest = max(preceding, key=lambda part: part.source_end) if preceding else None
            candidates = [
                payment
                for payment in candidates
                if explicit_reference and nearest and covers(nearest, anchors[payment.output_id])
            ]
        if len(candidates) != 1:
            event["status"] = "UNRESOLVED_BASE_PAYMENT"
            events.append(event)
            continue
        base = candidates[0]
        fields = ("currency", "vat_basis", "period", "fiscal_year")
        if any(
            getattr(item.output, field) in (None, "UNKNOWN")
            or getattr(item.output, field) != getattr(base.output, field)
            for field in fields
        ):
            event["status"] = "UNRESOLVED_FINANCIAL_SCOPE"
            events.append(event)
            continue
        subject = procurement(anchors[base.output_id].source_excerpt)
        event.update(
            status="LINKED",
            base_item_id=base.output_id,
            procurement_subject=subject,
            base_source=anchors[base.output_id].identity,
            scope={field: getattr(base.output, field) for field in fields},
        )
        proofs = list(
            dict.fromkeys([anchors[base.output_id].identity, anchor.identity, tuple(context["signed_source"])])
        )
        for target in (base, item):
            current = updated[target.output_id]
            updated[target.output_id] = replace(
                current,
                output=current.output.model_copy(update={"financial_subject": subject}),
                economic_role="PAID_EXPENSE" if target is base else "EXPENSE_CORRECTION",
                citations=list({c.identity: c for c in [*current.citations, anchors[base.output_id]]}.values()),
                correction_context={**context, "relation_status": "LINKED", "base_item_id": base.output_id}
                if target is item
                else current.correction_context,
            )
            for output_id in target.output_ids:
                field_sources[output_id] = {
                    "financial_subject": proofs if target is item else [anchors[base.output_id].identity]
                }
        grouped.setdefault(base.output_id, []).append(item)
        events.append(event)
    calculations = []
    for base_id, corrections in grouped.items():
        base = updated[base_id]
        source_ids = [tuple(item.correction_context["signed_source"]) for item in corrections]
        if len(set(source_ids)) != len(source_ids):
            calculations.append(
                {"base_item_id": base_id, "status": "AMBIGUOUS_DUPLICATE_CORRECTION", "corrected_expense": None}
            )
            continue
        delta = sum((item.amount for item in corrections), Decimal(0))
        result = base.amount + delta
        calculations.append(
            {
                "base_item_id": base_id,
                "correction_item_ids": [item.output_id for item in corrections],
                "base_amount": format(base.amount, ".2f"),
                "correction_sum": format(delta, ".2f"),
                "corrected_expense": format(result, ".2f"),
                "currency": base.output.currency,
                "fiscal_year": base.output.fiscal_year,
                "vat_basis": base.output.vat_basis,
                "period": base.output.period,
                "procurement_subject": base.output.financial_subject,
                "status": "DERIVED" if result >= 0 else "REQUIRES_REVIEW",
                "content_status": "DRAFT",
                "value_origin": "BACKEND_DERIVED_NOT_EXTRACTED",
                "arithmetic": "DECIMAL_BASE_PLUS_SIGNED_CORRECTIONS",
                "base_source": anchors[base_id].identity,
                "sources": source_ids,
            }
        )
    return (
        list(updated.values()),
        {
            "version": "explicit_expense_correction_v1",
            "links": events,
            "calculations": calculations,
            "unresolved_refunds": [
                {"item_id": item.output_id, "status": "NO_UNAMBIGUOUS_SIGNED_EXPENSE_CORRECTION"}
                for item in items
                if item.economic_role == "REFUND_UNRESOLVED"
            ],
        },
        field_sources,
    )
