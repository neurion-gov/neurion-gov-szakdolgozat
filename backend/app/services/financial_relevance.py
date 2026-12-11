"""Distinguish an evidenced unknown-price obligation from a contract mention."""

import re

OBLIGATION = re.compile(
    r"\bköteles\b.{0,160}(?:fizet|megtérít|finanszíroz|visel|díj)|"
    r"(?:díj|költség|finanszírozás).{0,120}\bköteles\b|"
    r"(?:fizetési|finanszírozási|költségviselési) kötelezettséget vállal|"
    r"finanszírozást biztosít|\bfizetendő\b.{0,60}(?:díj|összeg)|"
    r"(?:díj|költség).{0,60}(?:terheli|fizetendő)",
    re.I | re.S,
)
UNCERTAIN_OBLIGATION = re.compile(r"\bnem\b|\bnincs\b|\bha\b|\bamennyiben\b|\bvolna\b|esetén|feltétel", re.I)


def explicit_unknown_obligation(text):
    return bool(OBLIGATION.search(text) and not UNCERTAIN_OBLIGATION.search(text))


def obligation_context(text, start, end):
    """Keep conditional/negative qualifiers even when a catalog subclause is cited."""
    left, right = 0, len(text)
    for boundary in re.finditer(r"\n\s*\n|[.!?](?=\s+[A-ZÁÉÍÓÖŐÚÜŰ])", text):
        if boundary.end() <= start:
            left = boundary.end()
        elif boundary.start() >= end:
            right = boundary.end()
            break
    return text[left:right]


def no_item_conclusion(segments):
    from app.services.financial_applicability import document_applicability
    from app.services.financial_evidence import money_tokens

    applicability = document_applicability(segments, [])
    if applicability["status"] == "PROVEN_NON_FINANCIAL":
        return {
            "kind": "PROVEN_NON_FINANCIAL_DOCUMENT",
            "monetary_source_candidates": [],
            "applicability": applicability,
            "no_financial_consequences_proven": False,
            "semantic_support_verified": False,
            "rule": "EXPLICIT_NON_FINANCIAL_SCOPE_WITHOUT_CONTRADICTORY_REAL_FINANCIAL_CONTENT",
        }
    monetary_sources = []
    for segment in segments:
        for amount, start, end, currency in money_tokens(segment.text):
            if currency != "UNKNOWN":
                monetary_sources.append(
                    {"segment_id": segment.id, "start": start, "end": end, "amount": str(amount), "currency": currency}
                )
    return {
        "kind": "UNRESOLVED_QUANTIFIED_CONTENT" if monetary_sources else "NO_SUPPORTED_FINANCIAL_ITEMS",
        "monetary_source_candidates": monetary_sources,
        "no_financial_consequences_proven": False,
        "semantic_support_verified": False,
        "rule": "NO_VERIFIED_ITEM_IS_NOT_PROOF_OF_NON_FINANCIAL_DOCUMENT_OR_NO_FUNDING",
    }
