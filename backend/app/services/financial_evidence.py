"""Project financial dimensions from the cited amount clause, never document defaults."""

import re
from dataclasses import dataclass, replace
from decimal import Decimal

from app.services.financial_period_evidence import amount_period_evidence
from app.services.financial_relevance import UNCERTAIN_OBLIGATION, explicit_unknown_obligation, obligation_context
from app.services.financial_verification import concrete_subject

NUMBER = re.compile(
    r"(?<![\w.,/+\-−–—])(?:[+\-−][^\S\r\n]*)?\d+"
    r"(?:[.,/]+[^\S\r\n]*\d+|[^\S\r\n]+\d+)*"
    r"(?:[^\S\r\n]*(?:millió|ezer)\b)?",
    re.I,
)
DOTTED_MONEY = re.compile(r"[1-9]\d{0,2}(?:\.\d{3})+(?:,\d{1,2})?")
PLAIN_MONEY = re.compile(r"(?:\d+|[1-9]\d{0,2}(?:[^\S\r\n]\d{3})+)(?:[,.]\d{1,2})?")
YEAR = re.compile(
    r"(?<![\w/])((?:19|20|21)\d{2})(?:\.\s*(?:évi|évben|évre)\b|-(?:ban|ben|ra|re)\b|"
    r"[- ](?:as|es)\b(?:\s+(?:költségvetési\s+)?év(?:ben|re)?\b)?)",
    re.I,
)
CURRENCY = {"ft": "HUF", "forint": "HUF", "huf": "HUF", "eur": "EUR", "€": "EUR", "usd": "USD", "$": "USD"}
SIGNALS = {
    "vat_basis": {"NET": r"\bnettó\b", "GROSS": r"\bbruttó\b"},
    "period": {
        "ONE_TIME": r"\begyszeri\b",
        "MONTHLY": r"\bhavi(?:díj(?:a|át|ának|ból|ban)?)?\b|\bhavonta\b",
        "ANNUAL": r"\béves\b|\bévente\b",
        "MULTI_YEAR": r"\b(?:több|két|három|négy|öt|hat|hét|nyolc|kilenc|tíz|(?:[2-9]|\d{2,})[ -]?)éves\b|\btöbb év",
    },
    "amount_type": {
        "ESTIMATED": r"\bbecsült\b|\bbecslés(?:e|ét|ének|ére|ében|ként|ről)?\b",
        "PLANNED": r"\btervezett\b|\btervezi(?:k)?\b|\btervez(?:nek|ünk)\b|\btervezés alatt\b",
        "APPROPRIATED": r"\belőirányzott\b",
        "CONTRACTED": (
            r"\bszerződött\b|\bszerződéses\b|\bszerződés\s+(?:alapján|szerinti)\b|"
            r"^(?:A|Az)\s+szerződés\b(?=.{0,180}\b(?:rögzíti|feltünteti|határozza meg|állapítja meg)\b)|"
            r"\b(?:aláírt|megkötött)\s+(?:(?:szolgáltatási|bérleti|vállalkozási|adásvételi|"
            r"szállítási|beszerzési|karbantartási|keret)\s+){0,2}szerződés(?:ben)?\b"
        ),
        "PAID": r"\bkifizetett\b|\bfizettek ki\b|\bkifizettek\b|\bvisszautaltak\b|\bvisszatérítettek\b",
    },
}
REFERENCE = re.compile(
    r"^(?:összefoglaló\s*:\s*)?(?:ugyanennek|ugyanaz|ugyanezen|ugyanannak|aktuális becslés|javított becslés)\b", re.I
)


@dataclass(frozen=True)
class EvidenceProjection:
    output: object
    citations: list
    anchor: tuple[str, int, int]
    field_sources: dict
    changes: list[str]
    reference: bool
    table_context: dict | None = None
    correction_context: dict | None = None
    dimension_context: dict | None = None
    amount_equivalence_context: dict | None = None
    physical_occurrence_context: dict | None = None


def clauses(citation):
    text = citation.source_excerpt
    start = 0
    for delimiter in re.finditer(r"\n+|;|[.!?](?=\s+[A-ZÁÉÍÓÖŐÚÜŰ]|\s*$)", text):
        end = delimiter.end() if delimiter.group() in ".!?" else delimiter.start()
        part = text[start:end]
        left, right = len(part) - len(part.lstrip()), len(part.rstrip())
        if right > left:
            yield replace(
                citation,
                source_start=citation.source_start + start + left,
                source_end=citation.source_start + start + right,
                source_excerpt=part[left:right],
            )
        start = delimiter.end()
    part = text[start:]
    if part.strip():
        left, right = len(part) - len(part.lstrip()), len(part.rstrip())
        yield replace(
            citation,
            source_start=citation.source_start + start + left,
            source_end=citation.source_start + start + right,
            source_excerpt=part[left:right],
        )


def money_tokens(text):
    years = [m.span(1) for m in YEAR.finditer(text)]
    for match in NUMBER.finditer(text):
        if text[: match.start()].rstrip().endswith(("-", "+", "−", "–", "—")):
            continue
        if re.search(r"\d(?:\s+|[.,])$", text[: match.start()]):
            continue
        if re.match(r"[/\w]|[.,]\d", text[match.end() :]) and not re.match(
            r"(?:Ft|forint|HUF|EUR|USD)\b", text[match.end() :], re.I
        ):
            continue
        if any(a <= match.start() < b for a, b in years):
            continue
        if re.search(
            r"(?:hrsz|helyrajzi\s+szám|iktatószám|ügyazonosító|rendeletszám|költségvetési\s+sor|sorszám)\s*:?\s*$",
            text[: match.start()],
            re.I,
        ):
            continue
        raw = match.group().casefold()
        multiplier = Decimal("1000000") if "millió" in raw else Decimal("1000") if "ezer" in raw else Decimal(1)
        numeric = re.sub(r"\s*(?:millió|ezer)$", "", raw)
        sign = "-" if numeric.startswith(("-", "−")) else ""
        numeric = re.sub(r"^[+\-−]\s*", "", numeric)
        suffix = re.match(r"(?:,[-–])?\s*((?:Ft|forint|HUF|EUR|USD)\b|[€$])", text[match.end() :], re.I)
        currency = CURRENCY[suffix.group(1).casefold()] if suffix else "UNKNOWN"
        # Validate the entire candidate before removing grouping punctuation. A bare
        # dotted identifier is not monetary evidence without a currency or magnitude.
        if DOTTED_MONEY.fullmatch(numeric):
            if currency == "UNKNOWN" and multiplier == 1:
                continue
            digits = numeric.replace(".", "").replace(",", ".")
        elif PLAIN_MONEY.fullmatch(numeric):
            digits = re.sub(r"\s", "", numeric).replace(",", ".")
        else:
            continue
        amount = Decimal(sign + digits) * multiplier
        yield amount, match.start(), match.end(), currency


def signal_values(field, text):
    values = set()
    for value, pattern in SIGNALS[field].items():
        for match in re.finditer(pattern, text, re.I):
            before, after = text[max(0, match.start() - 12) : match.start()], text[match.end() : match.end() + 35]
            if field == "period" and value == "ANNUAL" and re.search(r"\b(?:[2-9]|\d{2,})[ -]$", before):
                continue
            if re.search(r"\bnem\s*$", before, re.I) or re.search(r"nem ismert|nincs megadva|ismeretlen", after, re.I):
                continue
            if (
                field == "amount_type"
                and value == "CONTRACTED"
                and re.search(
                    r"\bha\b|\bamennyiben\b|\bnem\b|\bnincs\b|\bmajd\b|esetén|tervezet|feltétel|hiány|\bminta\w*|\btervez\w*",
                    text,
                    re.I,
                )
            ):
                continue
            if (
                field == "amount_type"
                and value == "PAID"
                and re.search(r"\bha\b|\bamennyiben\b|\bvolna\b|esetén|feltétel", text, re.I)
            ):
                continue
            if field == "amount_type" and value == "CONTRACTED" and match.group().casefold() != "szerződött":
                if re.search(r"\bugyanezen\s+szerződés\b", text, re.I):
                    # A reference still needs the existing verified antecedent/link checks.
                    continue
                earlier_money = [token for token in money_tokens(text[: match.start()]) if token[3] != "UNKNOWN"]
                own_payment_tail = earlier_money and re.fullmatch(
                    r"\s*(?:Ft|HUF|EUR|USD)\s+(?:fizetendő|esedékes|rögzített|meghatározott)\s+(?:a|az)\s+",
                    text[earlier_money[-1][2] : match.start()],
                    re.I,
                )
                if re.search(r"\bmásik\b|\bkülön\b|\beltérő\b", text, re.I) or (earlier_money and not own_payment_tail):
                    continue
            values.add(value)
    return values


def signal_value(field, text):
    values = signal_values(field, text)
    return next(iter(values)) if len(values) == 1 else "UNKNOWN"


def source_subject(text, amount_start):
    prefix = re.sub(r"^(?:A|Az)\s+", "", text[:amount_start].strip(), flags=re.I)
    is_reference = bool(REFERENCE.search(prefix))
    if is_reference:
        return None, True
    prefix = re.sub(r"^(?:aláírt|megkötött)\s+szerződés(?:ben|\s+alapján)\s+(?:a|az)\s+", "", prefix, flags=re.I)
    stop = re.search(
        r"\b\d{4}(?:[.\-]|\b)|\b(?:egyszeri|éves|havi|többéves|nettó|bruttó|tervezett|becsült|előirányzott|szerződött|kifizetett|költsége|ára|díja|összege)\b",
        prefix,
        re.I,
    )
    subject = prefix[: stop.start()].strip(" ,:") if stop else prefix.strip(" ,:")
    return subject or None, False


def fiscal_years(text):
    if signal_value("period", text) == "MULTI_YEAR":
        return set()
    years = set()
    for match in YEAR.finditer(text):
        before = text[: match.start()]
        if re.search(r"\bnem\s+(?:(?:a|az)\s+)?$", before, re.I):
            continue
        if re.search(
            r"^\s*(?:(?:iktatószám|ügyazonosító|sorszám|dokumentum|keltezett|keltezésű)\w*|"
            r"irat(?:ban|ból|nak|hoz)?\b|levél\b|feljegyzés\b)",
            text[match.end() :],
            re.I,
        ):
            continue
        if re.search(r"^\s*(?:nem ismert|nem végleges|nincs eldöntve|nincs rögzítve)", text[match.end() :], re.I):
            continue
        if re.search(r"^\s*nem\s+(?:tervez|vonatkoz|szól|tartoz|rendel|rögz)", text[match.end() :], re.I):
            continue
        if re.search(
            r"(?:ügyazonosító|iktatószám|azonosító|keltezés|kelte|kelt|készült|határidő|"
            r"szállítás(?:i)?|átadás(?:i)?|felszerelés)[^,;.!?\n]*$",
            before,
            re.I,
        ):
            continue
        years.add(int(match.group(1)))
    return years


def dimension_scope(clause, token):
    """Do not borrow dimensions across a comma introducing another subject."""
    if token is None:
        return clause
    boundaries = [
        0,
        *[
            m.end()
            for m in re.finditer(
                r"(?:,\s*(?=(?:(?:de|míg|viszont|azonban)\s+)?(?:a|az)\b)|"
                r"\s+(?:és|míg|viszont|azonban)\s+(?=(?:a|az)\b))",
                clause.source_excerpt,
                re.I,
            )
            if not re.match(
                r"(?:(?:de|míg|viszont|azonban)\s+)?(?:a|az)\s+(?:(?:költségvetési\s+)?év|időszak|összeg|díj|ár|tétel)\b",
                clause.source_excerpt[m.end() :],
                re.I,
            )
        ],
        len(clause.source_excerpt),
    ]
    start, end = next((a, b) for a, b in zip(boundaries, boundaries[1:]) if a <= token[1] < b)
    text = clause.source_excerpt[start:end].rstrip(" ,")
    return replace(
        clause,
        source_start=clause.source_start + start,
        source_end=clause.source_start + start + len(text),
        source_excerpt=text,
    )


def financial_dimensions(scope):
    text = scope.source_excerpt
    years = fiscal_years(text)
    values = {field: signal_value(field, text) for field in ("period", "amount_type")}
    # A duration/range is not one fiscal year, even if only its first year has a suffix.
    range_years = set(re.findall(r"\b(?:19|20|21)\d{2}\b", text))
    multi_year = values["period"] == "MULTI_YEAR" or (
        len(range_years) > 1 and bool(re.search(r"\d{4}\s*[–−-]\s*\d{4}|-tól|-től|között|közötti", text, re.I))
    )
    values["fiscal_year"] = next(iter(years)) if len(years) == 1 and not multi_year else None
    evidence = {}
    for field, value in values.items():
        reason = "UNAMBIGUOUS_FINANCIAL_AMOUNT_SCOPE"
        if value in (None, "UNKNOWN"):
            reason = "INSUFFICIENT_NEGATED_CONDITIONAL_OR_CONFLICTING_SCOPE"
        if field == "fiscal_year" and multi_year:
            reason = "MULTI_YEAR_RANGE_NOT_A_SINGLE_FISCAL_YEAR"
        evidence[field] = {"value": value, "reason": reason, "source": scope.identity}
    return values, {"version": "hu_financial_dimensions_v1", "stage": "BEFORE_RELATION_LINKING", "fields": evidence}


class AmountAnchorError(ValueError):
    def __init__(self, reason_code, *, period_evidence=None, occurrence_evidence=None):
        self.reason_code = reason_code
        self.period_evidence = period_evidence
        self.occurrence_evidence = occurrence_evidence
        super().__init__("The financial amount must have one unambiguous cited source clause")


def project_item(item, amount, citations, *, segments_by_id=None):
    candidates = {}
    for citation in citations:
        for clause in clauses(citation):
            all_tokens = list(money_tokens(clause.source_excerpt))
            tokens = [t for t in all_tokens if t[0] == amount] if amount is not None else []
            missing = (
                amount is None
                and re.search(r"\b(?:ára|ár|összeg|költség|költsége|díj|díja)\b", clause.source_excerpt, re.I)
                and re.search(r"nem ismert|nincs megadva|később", clause.source_excerpt, re.I)
            )
            missing = missing or (
                amount is None
                and explicit_unknown_obligation(clause.source_excerpt)
                and not any(t[3] != "UNKNOWN" for t in all_tokens)
                and not (
                    segments_by_id
                    and UNCERTAIN_OBLIGATION.search(
                        obligation_context(
                            segments_by_id[clause.segment_id].text, clause.source_start, clause.source_end
                        )
                    )
                )
            )
            money_context = bool(re.search(r"költség|\bára?\b|díj|összeg|érték", clause.source_excerpt, re.I)) or any(
                t[3] != "UNKNOWN" for t in tokens
            )
            competing_amount = any(t[0] != amount and t[3] != "UNKNOWN" for t in all_tokens)
            if (len(tokens) == 1 and money_context and not competing_amount) or missing:
                candidates[clause.identity] = (clause, tokens[0] if tokens else None)
    if not candidates:
        raise AmountAnchorError("SOURCE_AMOUNT_ANCHOR_NOT_FOUND")
    projected = physical_occurrence_projections(item, candidates.values(), citations, segments_by_id)
    if len(projected) == 1:
        return projected[0]
    equivalent = explicit_zero_vat_equivalence(projected, amount, citations, segments_by_id)
    if equivalent is not None:
        return equivalent
    originals = [p for p in projected if not p.reference]
    if len(originals) != 1:
        raise AmountAnchorError("SOURCE_AMOUNT_ANCHOR_AMBIGUOUS")
    original = originals[0]
    for reference in (p for p in projected if p.reference):
        if link_explicit_reference(reference, [original]).anchor != original.anchor:
            raise ValueError("Repeated amount quotes do not identify the same financial subject")
    return original


def physical_occurrence_projections(item, candidates, citations, segments_by_id):
    """Deduplicate physical number spans, not equal prices or clause boundaries."""
    groups = {}
    segment_tokens = {}
    for clause, token in candidates:
        segment = (segments_by_id or {}).get(clause.segment_id)
        version = getattr(segment, "document_version_id", None)
        if token is None or version is None:
            key = ("clause", clause.identity)
        else:
            if (
                segment.id != clause.segment_id
                or segment.text[clause.source_start : clause.source_end] != clause.source_excerpt
            ):
                raise AmountAnchorError("SOURCE_AMOUNT_PROJECTION_INVALID")
            if segment.id not in segment_tokens:
                segment_tokens[segment.id] = list(money_tokens(segment.text))
            start, end = clause.source_start + token[1], clause.source_start + token[2]
            original = [t for t in segment_tokens[segment.id] if t[1:3] == (start, end) and t[0] == token[0]]
            if len(original) != 1:
                raise AmountAnchorError(
                    "SOURCE_AMOUNT_BOUNDARY_MISMATCH",
                    occurrence_evidence={
                        "document_version_id": version,
                        "segment_id": segment.id,
                        "candidate_clause": clause.identity,
                        "candidate_numeric_span": [start, end],
                        "candidate_amount": str(token[0]),
                        "original_overlapping_tokens": [
                            {"numeric_span": [a, b], "amount": str(value), "currency": currency}
                            for value, a, b, currency in segment_tokens[segment.id]
                            if a < end and start < b
                        ],
                        "rule": "EXACT_COMPLETE_SEGMENT_TOKEN_SPAN_AND_DECIMAL_REQUIRED_NO_REPLACEMENT",
                    },
                )
            key = ("number", version, segment.id, original[0][1], original[0][2])
        groups.setdefault(key, []).append((clause, token))
    results = []
    for key, group in groups.items():
        if len(group) == 1:
            clause, token = group[0]
            results.append(project_clause(item, clause, token, citations))
            continue
        segment = segments_by_id[key[2]]
        if any(segment.text[c.source_start : c.source_end] != c.source_excerpt for c, _ in group):
            raise AmountAnchorError("SOURCE_AMOUNT_PROJECTION_INVALID")
        projections = [project_clause(item, c, t, citations) for c, t in group]
        for field in ("currency", "vat_basis", "period", "fiscal_year", "amount_type"):
            known = {getattr(p.output, field) for p in projections} - {None, "UNKNOWN"}
            if len(known) > 1:
                raise AmountAnchorError("SOURCE_AMOUNT_CONTEXT_CONFLICT")
        # UNKNOWN can also conceal a conflict inside one wider source scope.
        all_rates = set()
        for clause, token in group:
            text = dimension_scope(clause, token).source_excerpt
            if any(len(signal_values(field, text)) > 1 for field in SIGNALS) or len(fiscal_years(text)) > 1:
                raise AmountAnchorError("SOURCE_AMOUNT_CONTEXT_CONFLICT")
            currencies = {
                CURRENCY[m.group().casefold()] for m in re.finditer(r"\b(?:Ft|forint|HUF|EUR|USD)\b|[€$]", text, re.I)
            }
            rates = set(vat_rates(text))
            all_rates.update(rates)
            if len(currencies) > 1 or len(rates) > 1:
                raise AmountAnchorError("SOURCE_AMOUNT_CONTEXT_CONFLICT")
        if len(all_rates) > 1:
            raise AmountAnchorError("SOURCE_AMOUNT_CONTEXT_CONFLICT")
        # Use the common original slice, never a more favourable/wider quote.
        start = max(c.source_start for c, _ in group)
        end = min(c.source_end for c, _ in group)
        common = replace(
            group[0][0],
            source_start=start,
            source_end=end,
            source_excerpt=segment.text[start:end],
            resolution_method="BACKEND_COMMON_PHYSICAL_AMOUNT_SCOPE",
        )
        tokens = [t for t in money_tokens(common.source_excerpt) if start + t[1] == key[3] and start + t[2] == key[4]]
        if len(tokens) != 1:
            raise AmountAnchorError("SOURCE_AMOUNT_ANCHOR_AMBIGUOUS")
        result = project_clause(item, common, tokens[0], citations)
        defaults = {
            "currency": "UNKNOWN",
            "vat_basis": "UNKNOWN",
            "period": "UNKNOWN",
            "amount_type": "UNKNOWN",
            "fiscal_year": None,
            "financial_subject": None,
            "funding_source": None,
        }
        withheld = {
            field: default
            for field, default in defaults.items()
            if any(getattr(p.output, field) != getattr(result.output, field) for p in projections)
        }
        output = result.output.model_copy(update=withheld)
        context = result.dimension_context
        for field, value in withheld.items():
            if field in context["fields"]:
                context["fields"][field].update(value=value, reason="NOT_COMMON_TO_ALL_OVERLAPPING_AMOUNT_SCOPES")
        results.append(
            replace(
                result,
                output=output,
                citations=list(
                    {
                        c.identity: c for c in [*result.citations, *(c for p in projections for c in p.citations)]
                    }.values()
                ),
                field_sources={
                    **result.field_sources,
                    **{field: [] for field in withheld},
                    "amount": list(dict.fromkeys([common.identity, *(c.identity for c, _ in group)])),
                },
                changes=[field for field in defaults if getattr(item, field) != getattr(output, field)],
                reference=all(p.reference for p in projections),
                physical_occurrence_context={
                    "version": "same_physical_amount_occurrence_v1",
                    "document_version_id": key[1],
                    "segment_id": key[2],
                    "numeric_span": list(key[3:]),
                    "original_numeric_text": segment.text[key[3] : key[4]],
                    "original_clause_sources": sorted(c.identity for c, _ in group),
                    "canonical_common_source": common.identity,
                    "withheld_fields": sorted(withheld),
                    "rule": "SAME_VERSION_SEGMENT_NUMERIC_SPAN_COMMON_EVIDENCE_ONLY",
                    "semantic_support_verified": False,
                },
            )
        )
    return results


def vat_rates(text):
    pattern = (
        r"([+\-]?\d+(?:[,.]\d+)?)\s*%\s*(?:-?(?:os|es)\s+)?áfa(?:kulcs|tartalom)?\b|"
        r"\b(?:áfa(?:kulcs|tartalom)?|adókulcs)(?:a|e|ja|je)?\s*[:=]?\s*([+\-]?\d+(?:[,.]\d+)?)\s*%"
    )
    return [Decimal(value.replace(",", ".")) for m in re.finditer(pattern, text, re.I) for value in m.groups() if value]


def explicit_zero_vat_equivalence(projected, amount, citations, segments_by_id):
    """Resolve repeated views only inside one explicitly identified financial item."""
    if amount is None or amount < 0 or not segments_by_id:
        return None
    segment_ids = {p.anchor[0] for p in projected}
    if len(segment_ids) != 1:
        return None
    segment = segments_by_id.get(next(iter(segment_ids)))
    if segment is None or any(
        c.segment_id != segment.id or segment.text[c.source_start : c.source_end] != c.source_excerpt for c in citations
    ):
        return None
    # A procurement type limits this rule, but cannot establish item identity.
    declarations = list(
        re.finditer(r"(?m:^[^\S\r\n]*(?:[•*-]\s*)?a jelen beszerzés fajtája\s*:\s*([^;\n]+))", segment.text, re.I)
    )
    if len(declarations) != 1 or not re.fullmatch(r"szolgáltatás megrendelése\s*", declarations[0].group(1), re.I):
        return None
    headers = list(
        re.finditer(
            r"(?im:^[^\S\r\n]*(?:(Tárgy|Tétel|Beszerzés tárgya|Projekt|Program|Ügy|Szerződés|Beszerzés)"
            r"\s*:\s*([^\n]+)|((?:Határozati|Döntési)\s+javaslat)\s*)$)",
            segment.text,
        )
    )

    def scope_at(offset):
        return next((h for h in reversed(headers) if h.end() <= offset), None)

    scopes = [scope_at(p.anchor[1]) for p in projected]
    scope = scopes[0]
    if scope is None or any(h is not scope for h in scopes):
        return None
    if not scope.group(1) or scope.group(1).casefold() not in ("tárgy", "tétel", "beszerzés tárgya"):
        return None
    subject = scope.group(2).strip().rstrip(".;").casefold()
    aliases = {"beszerzés", "szolgáltatás megrendelés", "szolgáltatás megrendelése"}
    if subject in aliases or not concrete_subject(subject):
        return None
    for field in ("currency", "period", "fiscal_year", "amount_type"):
        known = {getattr(p.output, field) for p in projected} - {None, "UNKNOWN"}
        if len(known) > 1 or (field == "currency" and len(known) != 1):
            return None
    if any(p.output.currency == "UNKNOWN" or p.output.vat_basis not in ("NET", "GROSS") for p in projected):
        return None
    for p in projected:
        text = next(c.source_excerpt for c in p.citations if c.identity == p.anchor)
        if any(rate != 0 for rate in vat_rates(text)):
            return None
    for p in projected:
        candidate_subject = (p.output.financial_subject or "").casefold()
        if candidate_subject and candidate_subject not in aliases | {subject}:
            return None
    named = [p for p in projected if p.output.financial_subject]
    for field in ("period", "fiscal_year"):
        if len({getattr(p.output, field) for p in named}) > 1:
            return None
    proofs = []
    for citation in citations:
        tokens = [t for t in money_tokens(citation.source_excerpt) if t[3] != "UNKNOWN"]
        if len(tokens) != 2:
            continue
        net, gross = tokens
        if net[0] != amount or gross[0] != amount or net[3] != gross[3]:
            continue
        text = citation.source_excerpt
        if not re.search(r"\bnettó\s*$", text[: net[1]], re.I):
            continue
        if not re.fullmatch(
            r"(?:,[-–])?\s*(?:Ft|forint|HUF|EUR|USD|€|\$)\s*\(\s*\+\s*0(?:[,.]0+)?\s*%\s*"
            r"Áfa\s*,\s*(?:azaz|vagyis)\s+bruttó\s*",
            text[net[2] : gross[1]],
            re.I,
        ):
            continue
        primaries = [
            p
            for p in projected
            if p.output.vat_basis == "NET"
            and p.anchor[1] <= citation.source_start + net[1] < p.anchor[2]
            and p.anchor[2] <= citation.source_end
        ]
        if len(primaries) != 1:
            continue
        # A subjectless amount must be the gross occurrence of this very proof,
        # not another unlabelled equal-value amount elsewhere in the segment.
        if any(
            not p.output.financial_subject and not (p.anchor[1] <= citation.source_start + gross[1] < p.anchor[2])
            for p in projected
        ):
            continue
        proofs.append((citation, primaries[0], net, gross))
    unique = {p[0].identity: p for p in proofs}
    if len(unique) != 1:
        return None
    proof, primary, net, gross = next(iter(unique.values()))
    if any(p.output.currency != net[3] for p in projected):
        return None

    # Whole-context interpretation distinguishes missing time from information
    # lost by a parser. Partial recognition can never justify anchor equality.
    period_evidence = []
    for p in projected:
        anchor_quote = next(c for c in p.citations if c.identity == p.anchor)
        if proof.source_start <= p.anchor[1] and p.anchor[2] <= proof.source_end:
            source = proof
        else:
            # Clause splitting can stop at a year followed by a Roman ordinal.
            # Recover context only from its own unique verified amount quote.
            containing = {
                c.identity: c
                for c in citations
                if c.source_start <= p.anchor[1]
                and p.anchor[2] <= c.source_end
                and len([t for t in money_tokens(c.source_excerpt) if t[3] != "UNKNOWN"]) == 1
            }
            if len(containing) != 1:
                period_evidence.append(
                    {
                        "source": anchor_quote.identity,
                        "state": "UNRESOLVED",
                        "constraint": None,
                        "reason": "NO_UNIQUE_COMPLETE_AMOUNT_QUOTE",
                        "candidate_sources": list(containing),
                    }
                )
                continue
            source = next(iter(containing.values()))
        tokens = [t for t in money_tokens(source.source_excerpt) if t[3] != "UNKNOWN"]
        period_evidence.append(amount_period_evidence(source, tokens, subject))
    states = {e["state"] for e in period_evidence}
    if "UNRESOLVED" in states or len(states) != 1:
        raise AmountAnchorError("SOURCE_AMOUNT_PERIOD_UNRESOLVED", period_evidence=period_evidence)
    if states == {"RECOGNIZED"} and len({e["constraint"] for e in period_evidence}) != 1:
        raise AmountAnchorError("SOURCE_AMOUNT_PERIOD_CONFLICT", period_evidence=period_evidence)

    # Related non-monetary VAT statements can invalidate the equality too. An
    # explicit different subject or a different item heading is not this item.
    vat_sources = [proof.identity]
    vat_citations = []
    current_item = re.compile(
        rf"^(?:A|Az)\s+(?:(?:jelen|ezen|ugyanezen)\s+(?:beszerzés|tétel)\w*|"
        rf"{re.escape(subject)}(?:ra|re|nak|nek|hoz|hez|höz|ban|ben|ként)?)(?=\W|$)|"
        r"^(?:(?:A|Az)\s+)?(?:áfakulcs|áfatartalom|áfa|adókulcs)\b",
        re.I,
    )
    for citation in citations:
        for part in clauses(citation):
            if scope_at(part.source_start) is not scope or not current_item.search(part.source_excerpt):
                continue
            rates = vat_rates(part.source_excerpt)
            if any(rate != 0 for rate in rates):
                return None
            if rates:
                vat_sources.append(part.identity)
                vat_citations.append(part)
    scope_proof = replace(
        proof,
        source_start=scope.start(),
        source_end=scope.end(),
        source_excerpt=scope.group(),
        resolution_method="BACKEND_EXPLICIT_ITEM_SCOPE",
    )
    sources = list(dict.fromkeys([proof.identity, scope_proof.identity, *(p.anchor for p in projected)]))
    return replace(
        primary,
        citations=list(
            {
                c.identity: c
                for c in [*primary.citations, scope_proof, *vat_citations, *(c for p in projected for c in p.citations)]
            }.values()
        ),
        field_sources={
            **primary.field_sources,
            "amount": sources,
            "vat_basis": list(dict.fromkeys(vat_sources)),
            "currency": [proof.identity],
        },
        amount_equivalence_context={
            "version": "explicit_zero_vat_amount_views_v3",
            "rule": "CONCRETE_ITEM_SCOPE_EXPLICIT_ZERO_VAT_NET_EQUALS_GROSS",
            "canonical_view": "NET",
            "canonical_anchor": primary.anchor,
            "equivalence_source": proof.identity,
            "procurement_scope_source": scope_proof.identity,
            "item_subject": subject,
            "related_vat_sources": list(dict.fromkeys(vat_sources)),
            "period_evidence": period_evidence,
            "period_identity_basis": "MATCHING_COMPLETE_CONSTRAINT"
            if states == {"RECOGNIZED"}
            else "NO_TIME_ASSERTED_ITEM_RELATION_ONLY",
            "source_occurrences": [p.anchor for p in projected],
            "net_amount_span": [proof.source_start + net[1], proof.source_start + net[2]],
            "gross_amount_span": [proof.source_start + gross[1], proof.source_start + gross[2]],
            "no_general_tax_exemption_inferred": True,
        },
    )


def project_clause(item, clause, token, citations):
    text = clause.source_excerpt
    scope = dimension_scope(clause, token)
    dimensions, dimension_context = financial_dimensions(scope)
    subject, reference = source_subject(text, token[1] if token else len(text))
    updates = {
        "currency": token[3] if token else "UNKNOWN",
        "vat_basis": signal_value("vat_basis", scope.source_excerpt),
        **dimensions,
        "financial_subject": subject,
    }
    # Funding text must itself occur in a verified, explicitly funding-related quote.
    funding = item.funding_source
    if funding and funding.casefold() not in ("unknown", "ismeretlen"):
        supporting = [
            part
            for c in citations
            for part in clauses(c)
            if re.search(r"fedezet|finanszíroz|forrás|előirányzat", part.source_excerpt, re.I)
            and not re.search(r"nincs adat|nem ismert|ismeretlen|nincs megadva", part.source_excerpt, re.I)
            and funding.casefold() in part.source_excerpt.casefold()
            and (part.identity == clause.identity or (subject and subject.casefold() in part.source_excerpt.casefold()))
        ]
    else:
        supporting = []
    updates["funding_source"] = funding if supporting else None
    sources = {field: [clause.identity] if value not in (None, "UNKNOWN") else [] for field, value in updates.items()}
    sources["amount"] = [clause.identity]
    for field in ("vat_basis", *dimensions):
        sources[field] = [scope.identity] if updates[field] not in (None, "UNKNOWN") else []
    sources["funding_source"] = [c.identity for c in supporting]
    return EvidenceProjection(
        output=item.model_copy(update=updates),
        citations=list({c.identity: c for c in [*citations, clause, scope]}.values()),
        anchor=clause.identity,
        field_sources=sources,
        changes=[field for field, value in updates.items() if getattr(item, field) != value],
        reference=reference,
        dimension_context=dimension_context,
    )


def link_explicit_reference(projection, previous, *, source_text=None):
    if not projection.reference:
        return projection
    # Only the immediately preceding cited amount clause may be an antecedent.
    preceding = list(
        {
            p.anchor: p for p in previous if p.anchor[0] == projection.anchor[0] and p.anchor[2] <= projection.anchor[1]
        }.values()
    )
    if not preceding:
        return projection
    nearest_end = max(p.anchor[2] for p in preceding)
    nearest = [p for p in preceding if p.anchor[2] == nearest_end]
    if len(nearest) != 1:
        return projection
    target = nearest[0]
    if target.output.amount is None or projection.output.amount is None:
        return projection
    if projection.anchor[1] - nearest_end > 180:
        return projection
    if not target.output.financial_subject:
        return projection
    current_text = next(c.source_excerpt for c in projection.citations if c.identity == projection.anchor)
    prefix = re.sub(
        r"^(?:A|Az)\s+",
        "",
        current_text[
            : next(t[1] for t in money_tokens(current_text) if t[0] == Decimal(projection.output.amount))
        ].strip(),
        flags=re.I,
    )
    if re.search(r"\bmásik\b|\bkülön\b|\beltérő\b", prefix, re.I):
        return projection
    if Decimal(target.output.amount) != Decimal(projection.output.amount):
        # Different tax views are not repeated amounts: retain both anchors and VAT bases.
        same_contract = bool(re.search(r"\bugyanezen szerződés szerinti\b", prefix, re.I))
        subject_reference = bool(
            re.match(rf"^ugyanezen\s+{re.escape(target.output.financial_subject)}\s+", prefix, re.I)
        )
        if (
            same_contract
            and subject_reference
            and source_text is not None
            and not re.search(
                r"\n\s*\n|(?im:^\s*(?:projekt|program)\s*:)", source_text[nearest_end : projection.anchor[1]]
            )
            and not any(
                currency != "UNKNOWN" for *_, currency in money_tokens(source_text[nearest_end : projection.anchor[1]])
            )
            and target.output.amount_type == "CONTRACTED"
            and projection.output.amount_type == "UNKNOWN"
            and {target.output.vat_basis, projection.output.vat_basis} == {"NET", "GROSS"}
            and target.output.currency != "UNKNOWN"
            and target.output.currency == projection.output.currency
            and target.output.period != "UNKNOWN"
            and target.output.period == projection.output.period
            and target.output.fiscal_year is not None
            and target.output.fiscal_year == projection.output.fiscal_year
            and not re.search(r"\bnem\b|tervezet|feltétel|esetén", current_text, re.I)
        ):
            fields = ("financial_subject", "amount_type")
            updates = {field: getattr(target.output, field) for field in fields}
            return replace(
                projection,
                output=projection.output.model_copy(update=updates),
                field_sources={
                    **projection.field_sources,
                    **{field: [projection.anchor, *target.field_sources[field]] for field in fields},
                },
                citations=list({c.identity: c for c in [*projection.citations, *target.citations]}.values()),
                changes=sorted(set(projection.changes) | set(fields)),
            )
        return projection
    if re.match(r"^(?:aktuális|javított) becslés", prefix, re.I):
        if not re.fullmatch(r"(?:aktuális|javított) becslés", prefix, re.I):
            return projection
    elif target.output.financial_subject.casefold() not in prefix.casefold():
        return projection
    for field in ("currency", "vat_basis", "period", "fiscal_year", "amount_type"):
        a, b = getattr(projection.output, field), getattr(target.output, field)
        if a not in (None, "UNKNOWN") and b not in (None, "UNKNOWN") and a != b:
            return projection
    fields = ("financial_subject", "currency", "vat_basis", "period", "fiscal_year", "amount_type", "funding_source")
    updates = {
        field: getattr(target.output, field)
        for field in fields
        if getattr(projection.output, field) in (None, "UNKNOWN")
    }
    return replace(
        projection,
        output=projection.output.model_copy(update=updates),
        anchor=target.anchor,
        field_sources={**projection.field_sources, **{field: target.field_sources[field] for field in updates}},
        citations=list({c.identity: c for c in [*projection.citations, *target.citations]}.values()),
        changes=sorted(set(projection.changes) | set(updates)),
    )
