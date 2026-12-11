"""Conservative context for single-value-column pipe tables in original source text."""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.services.analysis_pipeline import VerifiedCitation
from app.services.financial_evidence import CURRENCY, SIGNALS, EvidenceProjection, fiscal_years, signal_value

UNIT = re.compile(r"(?<!\w)(?:(ezer|millió)\s+)?(Ft|HUF|EUR|USD)(?!\w)", re.I)
CELL = re.compile(r"(?P<number>[+\-−]?\s*\d+(?:[ \u00a0]\d{3})*(?:[,.]\d{1,2})?)\s*(?P<unit>.*?)")
TOTAL = re.compile(r"^(?:összesen\b|mindösszesen\b|végösszeg\b|összesítés\b|teljes\b)", re.I)
FUNDING = re.compile(r"\btámogatás\w*|\bfinanszírozási forrás\b", re.I)
CONTEXT = re.compile(r"^(?:(?:Minden|A|Az)\s+)?táblázat\w*\b|^mértékegység\s*:|^pénznem\s*:", re.I)
COUNT = {"két": 2, "kettő": 2, "három": 3, "négy": 4, "öt": 5}


@dataclass(frozen=True)
class TableRow:
    citation: VerifiedCitation
    subject: str
    number_text: str
    value: Decimal
    inline_unit: str


@dataclass(frozen=True)
class TableScope:
    table_id: str
    headers: list[VerifiedCitation]
    rows: list[TableRow]
    relation: VerifiedCitation | None
    component_count: int | None
    expense_scope: bool


def source_lines(segment):
    position = 0
    lines = []
    for line in segment.text.splitlines(keepends=True):
        left, right = len(line) - len(line.lstrip()), len(line.rstrip())
        lines.append(
            VerifiedCitation(
                segment.id, segment.page_number, segment.section, position + left, position + right, line[left:right]
            )
        )
        position += len(line)
    return lines


def cells(text):
    parts = text.strip().strip("|").split("|") if "|" in text else []
    return [part.strip() for part in parts] if len(parts) == 2 else []


def is_header(parts):
    return (
        len(parts) == 2
        and bool(re.search(r"összeg|érték|költség|kiadás|díj|ár\b|\b(?:Ft|HUF|EUR|USD)\b", parts[1], re.I))
        and not CELL.fullmatch(parts[1])
    )


def parse_tables(segments):
    tables = []
    for segment in segments:
        lines = source_lines(segment)
        for index, header in enumerate(lines):
            if not is_header(cells(header.source_excerpt)):
                continue
            headers = [header]
            cursor, blanks = index - 1, 0
            while cursor >= 0 and len(headers) < 5:
                candidate = lines[cursor]
                if not candidate.source_excerpt:
                    blanks += 1
                    if blanks > 1:
                        break
                elif CONTEXT.search(candidate.source_excerpt) and "|" not in candidate.source_excerpt:
                    headers.insert(0, candidate)
                else:
                    break
                cursor -= 1
            rows = []
            cursor = index + 1
            if cursor < len(lines) and re.fullmatch(r"[| :\-]+", lines[cursor].source_excerpt):
                cursor += 1
            while cursor < len(lines):
                citation = lines[cursor]
                parts = cells(citation.source_excerpt)
                if not parts or is_header(parts):
                    break
                match = CELL.fullmatch(parts[1])
                if not match or not parts[0]:
                    break
                number = match["number"]
                value = Decimal(re.sub(r"\s", "", number).replace(",", ".").replace("−", "-"))
                rows.append(TableRow(citation, parts[0], number, value, match["unit"]))
                cursor += 1
            if not rows:
                continue
            if cursor < len(lines) and not lines[cursor].source_excerpt:
                cursor += 1
            relation, count = None, None
            if cursor < len(lines):
                candidate = lines[cursor]
                match = re.search(
                    r"(?:előző|megelőző)\s+(két|kettő|három|négy|öt|[2-9])\s+sor\s+összege",
                    candidate.source_excerpt,
                    re.I,
                )
                if (
                    match
                    and re.search(r"nem további(?:\s+önálló)?\s+kiadás", candidate.source_excerpt, re.I)
                    and not re.search(
                        r"nem\s+(?:az\s+)?(?:előző|megelőző)|talán|esetleg|nem biztos|feltétel|\bmásik\b|\beltérő\b",
                        candidate.source_excerpt,
                        re.I,
                    )
                ):
                    relation, count = (
                        candidate,
                        COUNT.get(match[1].casefold(), int(match[1]) if match[1].isdigit() else None),
                    )
            text = "\n".join(c.source_excerpt for c in headers)
            expense = (
                bool(re.search(r"táblázat\w*\s+(?:kiadás|költség)|költségterv|^kiadás\s*\|", text, re.I))
                or relation is not None
            )
            tables.append(TableScope(f"{segment.id}:{header.source_start}", headers, rows, relation, count, expense))
    return tables


def units(text):
    values = set()
    for match in UNIT.finditer(text):
        multiplier = {None: Decimal(1), "ezer": Decimal(1000), "millió": Decimal(1000000)}[
            (match[1] or "").casefold() or None
        ]
        values.add((CURRENCY[match[2].casefold()], multiplier))
    return values


def resolved_row(table, row):
    declarations = set()
    unit_sources = []
    for header in table.headers:
        # Only the value column of the column header may declare an amount unit.
        parts = cells(header.source_excerpt)
        text = parts[1] if parts else header.source_excerpt
        found = units(text)
        if re.search(r"\d[\d\s.,]*\s*(?:ezer\s+|millió\s+)?(?:Ft|HUF|EUR|USD)\b", text, re.I):
            raise ValueError("Numeric table unit coefficients are not supported")
        if any(
            not any(match.start() <= scale.start() < match.end() for match in UNIT.finditer(text))
            for scale in re.finditer(r"\b(?:ezer|millió|milliárd)\b", text, re.I)
        ):
            raise ValueError("Table multiplier lacks an unambiguous currency")
        if found and re.search(r"\bnem\b|nincs|ismeretlen|talán|\bvagy\b|például|milliárd|\bmrd\b|/", text, re.I):
            raise ValueError("Table unit declaration is negated, conditional or unsupported")
        declarations.update(found)
        if found:
            unit_sources.append(header.identity)
    inline = units(row.inline_unit)
    if row.inline_unit and (not inline or not UNIT.fullmatch(row.inline_unit.strip())):
        raise ValueError("Unrecognized table value unit")
    if len(declarations) > 1 or len(inline) > 1 or (inline and declarations and inline != declarations):
        raise ValueError("Conflicting table amount units")
    available = inline or declarations
    if len(available) != 1:
        raise ValueError("Table row has no unambiguous currency and multiplier")
    currency, multiplier = next(iter(available))
    amount = row.value * multiplier
    try:
        if abs(amount) >= Decimal("10000000000000000") or amount != amount.quantize(Decimal("0.01")):
            raise ValueError("Table amount exceeds supported precision")
    except InvalidOperation as exc:
        raise ValueError("Invalid table amount precision") from exc
    text = "\n".join(h.source_excerpt for h in table.headers)
    years = fiscal_years(text)
    updates = {
        "amount": format(amount, ".2f"),
        "currency": currency,
        "vat_basis": signal_value("vat_basis", text),
        "period": signal_value("period", text),
        "amount_type": signal_value("amount_type", text),
        "fiscal_year": next(iter(years)) if len(years) == 1 else None,
        "financial_subject": row.subject,
        "funding_source": None,
    }
    sources = {
        field: [h.identity for h in table.headers] if value not in (None, "UNKNOWN") else []
        for field, value in updates.items()
    }
    sources["amount"] = [row.citation.identity, *([row.citation.identity] if inline else unit_sources)]
    sources["currency"] = [row.citation.identity] if inline else unit_sources
    sources["financial_subject"] = [row.citation.identity]
    for field in ("vat_basis", "period", "amount_type"):
        explicit = {value for value, pattern in SIGNALS[field].items() if re.search(pattern, row.subject, re.I)}
        if not explicit:
            continue
        local = signal_value(field, row.subject)
        declared = {value for value, pattern in SIGNALS[field].items() if re.search(pattern, text, re.I)}
        if local == "UNKNOWN" or (declared and updates[field] != local):
            raise ValueError("Table row financial dimension conflicts with its header")
        updates[field], sources[field] = local, [row.citation.identity]
    local_years = fiscal_years(row.subject)
    if len(local_years) > 1 or (local_years and years and local_years != years):
        raise ValueError("Table row year conflicts with its header")
    if local_years:
        updates["fiscal_year"], sources["fiscal_year"] = next(iter(local_years)), [row.citation.identity]
    role = "EXPENSE_COMPONENT" if table.expense_scope else "UNCLASSIFIED"
    if FUNDING.search(row.subject):
        if table.expense_scope:
            raise ValueError("Funding row conflicts with expense-only table context")
        role = "FUNDING_SOURCE"
    elif TOTAL.search(row.subject):
        role = (
            "EXPENSE_TOTAL"
            if table.relation and row is table.rows[-1] and table.component_count == len(table.rows) - 1
            else "UNRESOLVED_TOTAL"
        )
    return amount, multiplier, updates, sources, role


def project_table_item(item, amount, citations, tables):
    candidates = []
    for table in tables:
        for row in table.rows:
            if not any(
                c.segment_id == row.citation.segment_id
                and c.source_start <= row.citation.source_start
                and c.source_end >= row.citation.source_end
                for c in citations
            ):
                continue
            normalized, multiplier, updates, sources, role = resolved_row(table, row)
            if amount in (row.value, normalized):
                candidates.append((table, row, normalized, multiplier, updates, sources, role))
    if not candidates:
        if any(
            "\n" not in c.source_excerpt and cells(c.source_excerpt) and CELL.fullmatch(cells(c.source_excerpt)[1])
            for c in citations
        ):
            raise ValueError("Table value has no proven row/header scope or matching amount")
        return None
    if len(candidates) != 1:
        raise ValueError("Table quote identifies multiple candidate financial rows")
    table, row, normalized, multiplier, updates, sources, role = candidates[0]
    backend_sources = [*table.headers, *([table.relation] if table.relation and role == "EXPENSE_TOTAL" else [])]
    metadata = {
        "version": "scoped_table_context_v1",
        "table_id": table.table_id,
        "role": role,
        "original_cell": row.number_text,
        "original_value_cell": cells(row.citation.source_excerpt)[1],
        "cell_value": str(row.value),
        "raw_model_amount": item.amount,
        "multiplier": str(multiplier),
        "normalized_amount": format(normalized, ".2f"),
        "row_source": row.citation.identity,
        "table_rows": [r.citation.identity for r in table.rows],
        "model_quote_sources": [c.identity for c in citations],
        "backend_header_sources": [h.identity for h in table.headers],
        "backend_relation_sources": [table.relation.identity] if table.relation and role == "EXPENSE_TOTAL" else [],
    }
    return EvidenceProjection(
        item.model_copy(update=updates),
        list({c.identity: c for c in [*citations, row.citation, *backend_sources]}.values()),
        row.citation.identity,
        sources,
        [field for field, value in updates.items() if getattr(item, field) != value],
        False,
        metadata,
    )


def table_arithmetic(items):
    checks = []
    for total in items:
        context = total.table_context
        if not context or total.economic_role != "EXPENSE_TOTAL":
            continue
        expected = [tuple(anchor) for anchor in context["table_rows"][:-1]]
        components = [
            item
            for item in items
            if item.table_context
            and item.table_context["table_id"] == context["table_id"]
            and item.economic_role == "EXPENSE_COMPONENT"
        ]
        complete = {item.source_anchor for item in components} == set(expected) and len(components) == len(expected)
        fields = ("currency", "vat_basis", "period", "amount_type", "fiscal_year")
        known = all(
            getattr(total.output, field) not in (None, "UNKNOWN")
            and all(getattr(item.output, field) == getattr(total.output, field) for item in components)
            for field in fields
        )
        amount = sum((item.amount for item in components), Decimal(0)) if complete and known else None
        checks.append(
            {
                "status": "INCOMPLETE_COMPONENTS"
                if not complete
                else "INSUFFICIENT_DIMENSIONS"
                if not known
                else "VERIFIED"
                if amount == total.amount
                else "MISMATCH",
                "content_status": "DRAFT",
                "table_id": context["table_id"],
                "total_item_id": total.output_id,
                "component_item_ids": [item.output_id for item in components],
                "component_sum": format(amount, ".2f") if amount is not None else None,
                "stated_total": str(total.amount),
                "currency": total.output.currency,
                "excluded_from_additive_costs": [
                    total.output_id,
                    *[item.output_id for item in items if item.economic_role == "FUNDING_SOURCE"],
                ],
                "relation_sources": context["backend_relation_sources"],
                "arithmetic": "DECIMAL_SUM_COMPONENTS_ONLY",
            }
        )
    return checks
