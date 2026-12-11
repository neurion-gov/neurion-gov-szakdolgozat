"""Field verification policy attached to the existing financial evidence ledger."""

import re
from dataclasses import replace

FIELD_DEFAULTS = {
    "amount": None,
    "currency": "UNKNOWN",
    "vat_basis": "UNKNOWN",
    "period": "UNKNOWN",
    "amount_type": "UNKNOWN",
    "fiscal_year": None,
    "financial_subject": None,
    "funding_source": None,
}
GENERIC_SUBJECT_WORDS = set(
    "a az e ez ezen jelen jelenlegi ugyanazon ugyanannak ugyanennek beszerzés beszerzéshez "
    "projekt program pályázat pályázati keret keretében támogatás támogatási igény kérelem "
    "kérelemben tárgy tétel költség kiadás díj összeg első második forduló fordulós nyertes "
    "nyertesei nyertesek teljes szolgáltatás szerződés szerződéses".split()
)
ABSENCE_PATTERNS = {
    "fiscal_year": r"(?:költségvetési|pénzügyi) év\w*",
    "period": r"időszak\w*|gyakoriság\w*",
    "vat_basis": r"adójelleg\w*|nettó.bruttó jelleg\w*",
    "currency": r"pénznem\w*",
    "funding_source": r"finanszírozási forrás\w*|fedezetre utaló adat",
}


def proposal_entry(raw):
    return {
        "output_id": raw.item_id,
        "model_proposal": raw.model_dump(mode="json"),
        "model_proposal_origin": "SCHEMA_VALIDATED_PROVIDER_OUTPUT_NOT_A_RAW_HTTP_REPLACEMENT",
        "field_decisions": {
            field: {
                "raw_value": getattr(raw, field),
                "stored_value": default,
                "verification_status": "NOT_EVALUATED",
                "model_value_status": "PENDING_VALIDATION",
                "calculation_eligible": False,
                "review_required": True,
                "rule": "CANDIDATE_VALIDATION_NOT_COMPLETED",
                "sources": [],
            }
            for field, default in FIELD_DEFAULTS.items()
        },
    }


def concrete_subject(value):
    """A generic relation/introductory phrase cannot identify a financial object."""
    words = re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", (value or "").casefold())
    return any(len(word) > 2 and word not in GENERIC_SUBJECT_WORDS for word in words)


def guard_projected_subject(projection):
    if (
        projection.table_context
        or projection.correction_context
        or concrete_subject(projection.output.financial_subject)
    ):
        return projection
    return replace(
        projection,
        output=projection.output.model_copy(update={"financial_subject": None}),
        field_sources={**projection.field_sources, "financial_subject": []},
    )


def explicit_absence(field, anchor_text):
    pattern = ABSENCE_PATTERNS.get(field)
    if not pattern:
        return False
    return bool(
        re.search(rf"(?:{pattern}).{{0,40}}(?:nincs megadva|nem ismert|nincs rögzítve|hiányzik)", anchor_text, re.I)
        or re.search(rf"(?:nem közöl|nem tartalmaz).{{0,30}}(?:{pattern})", anchor_text, re.I)
    )


def annotate_field_decisions(entry, raw, item):
    """Verified columns are not a replacement store for uncertain model proposals."""
    entry["model_proposal"] = raw.model_dump(mode="json")
    entry["verification_policy"] = "financial_field_verification_v1"
    states = {}
    anchor_text = next((c.source_excerpt for c in item.citations if c.identity == item.source_anchor), "")
    for field, default in FIELD_DEFAULTS.items():
        before, after = getattr(raw, field), getattr(item.output, field)
        decision = entry["field_decisions"].setdefault(
            field,
            {"raw_value": before, "stored_value": after, "sources": [], "rule": "NO_UNAMBIGUOUS_ITEM_EVIDENCE"},
        )
        sources = decision["sources"]
        known = after not in (None, "UNKNOWN")
        if known and sources:
            state = "PROVEN"
        elif explicit_absence(field, anchor_text):
            state = "ABSENT_IN_CITED_ITEM_SCOPE"
        else:
            state = "UNCERTAIN"
        model_state = (
            "CONFIRMED"
            if state == "PROVEN" and before == after
            else "REJECTED_BY_SOURCE"
            if state in ("PROVEN", "ABSENT_IN_CITED_ITEM_SCOPE") and before not in (None, "UNKNOWN")
            else "NOT_PROVIDED"
            if before in (None, "UNKNOWN")
            else "REQUIRES_REVIEW"
        )
        decision.update(
            verification_status=state,
            model_value_status=model_state,
            calculation_eligible=state == "PROVEN",
            review_required=state == "UNCERTAIN",
            semantic_support_verified=False,
        )
        if state == "UNCERTAIN" and before not in (None, "UNKNOWN"):
            decision["projection_action"] = decision.get("action")
            decision["action"] = "WITHHELD_PENDING_REVIEW"
        if state != "PROVEN" and known:
            decision.update(backend_candidate_value=after, stored_value=default, action="WITHHELD_UNCERTAIN")
        states[field] = state
    updates = {field: FIELD_DEFAULTS[field] for field, state in states.items() if state != "PROVEN"}
    return replace(
        item,
        output=item.output.model_copy(update=updates),
        amount=item.amount if states["amount"] == "PROVEN" else None,
        field_states=states,
    )


def uncertain_field(item, field):
    return (getattr(item, "field_states", None) or {}).get(field) == "UNCERTAIN"


def field_proven(item, field):
    states = getattr(item, "field_states", None)
    # Pre-policy objects in direct arithmetic tests have no ledger; pipeline objects do.
    return states is None or states.get(field) == "PROVEN"
