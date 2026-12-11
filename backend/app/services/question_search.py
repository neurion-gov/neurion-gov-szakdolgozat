"""Versioned lexical preparation only. No stemming, inference or budget truncation."""

import hashlib
import json
import unicodedata
from typing import Literal

from app.schemas.question_search import QuestionPlanInput, QuestionSearchPlan, QuestionToken
from app.services.source_retrieval import WORDS, RetrievalError, normalize_token, query_terms

# Deliberately small, frozen v1 list. Negation, units and substantive role words remain.
FUNCTION_WORDS_V1 = frozenset(
    "a az egy és vagy de hogy ha is amely ami annak ezt azt ez itt ott szerint "
    "kérlek kérem mutasd mutassa meg mondd mondja szeretném tudni megtudni "
    "mi mit mely melyik milyen mekkora mennyi mennyit mikor hogyan hol van volt lesz".split()
)


def numeric_projection_loses_detail(question: str, tokens: list[QuestionToken]) -> bool:
    """Detect lossy lexical projection, without interpreting a number or inventing a replacement."""

    def numeric(token):
        return any(c.isdigit() for c in token.text)

    original = [t.normalized for t in tokens if numeric(t)]
    projected = [t.normalized for t in tokens if numeric(t) and t.action == "KEEP"]
    if original != projected or any(unicodedata.category(c) == "Sc" or c in "%‰" for c in question):
        return True
    for index, token in enumerate(tokens):
        if not numeric(token):
            continue
        left = question[tokens[index - 1].end if index else 0 : token.start]
        if any(unicodedata.category(c) in {"Sm", "Pd"} for c in left):
            return True
        if index + 1 < len(tokens) and numeric(tokens[index + 1]):
            if question[token.end : tokens[index + 1].start].strip():
                return True
    return False


def prepare_question(
    body: QuestionPlanInput,
    *,
    version: Literal[
        "case_question_lexical_plan_v1", "case_question_lexical_plan_v2"
    ] = "case_question_lexical_plan_v2",
) -> QuestionSearchPlan:
    tokens, kept, seen = [], [], set()
    for match in WORDS.finditer(body.question):
        normalized = normalize_token(match.group())
        if not any(c.isalnum() for c in normalized):
            continue
        action = "FUNCTION_WORD" if normalized in FUNCTION_WORDS_V1 else "DUPLICATE" if normalized in seen else "KEEP"
        if action == "KEEP":
            kept.append(normalized)
            seen.add(normalized)
        tokens.append(
            QuestionToken(
                text=match.group(), normalized=normalized, start=match.start(), end=match.end(), action=action
            )
        )
    generated = " ".join(kept)
    numeric_detail = version == "case_question_lexical_plan_v2" and numeric_projection_loses_detail(
        body.question, tokens
    )
    if numeric_detail:
        generated = body.question
        tokens = [token.model_copy(update={"action": "KEEP"}) for token in tokens]
    effective = generated if body.query_override is None else body.query_override
    messages = []
    try:
        query_terms(effective)
    except RetrievalError:
        messages.append(
            "Pontosítás szükséges: adjon meg 1–20 keresőszót, legfeljebb 200 karakterrel. "
            "Az eredeti kérdés és a teljes előállított kifejezés megmaradt; nem csonkoltuk."
        )
        effective = None
    if numeric_detail:
        messages.append(
            "Számadatot, dátumot, előjelet vagy mértékegység-jelet nem lehet veszteségmentesen "
            "átvenni az automatikus tokenlistába. Az eredeti kérdést változatlanul hagytuk. "
            "Adjon meg kézzel ellenőrzött keresőkifejezést. A lexikális kereső nem ellenőrzi "
            "az összeg, előjel vagy dátum tartalmi azonosságát."
        )
        if body.query_override is None:
            effective = None
    # An unrelated override must not turn an unusable question into a saved question trial.
    if not kept:
        effective = None
        messages.append("A kérdésben nincs használható tartalmi keresőszó. Írja le pontosabban a keresett adatot.")
    data = {
        "version": version,
        "original_question": body.question,
        "question_sha256": hashlib.sha256(body.question.encode("utf-8")).hexdigest(),
        "tokens": [token.model_dump() for token in tokens],
        "generated_query": generated,
        "query_override": body.query_override,
        "effective_query": effective,
        "status": "READY" if effective is not None else "NEEDS_CLARIFICATION",
        "messages": messages,
        "search_mode": body.search_mode,
        "limit": body.limit,
    }
    digest = hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return QuestionSearchPlan(**data, plan_sha256=digest)


def validate_question_plan(plan: QuestionSearchPlan, *, query: str, search_mode: str, limit: int) -> None:
    expected = prepare_question(
        QuestionPlanInput(
            question=plan.original_question, query_override=plan.query_override, search_mode=search_mode, limit=limit
        ),
        version=plan.version,
    )
    if plan != expected or plan.status != "READY" or plan.effective_query != query:
        raise RetrievalError("QUESTION_PLAN_MISMATCH", "A keresési terv nem a tényleges kéréshez tartozik.", 409)
