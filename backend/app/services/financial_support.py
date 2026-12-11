"""Resolve support requests from exact purpose, actor and cited budget relationships."""

import re
from dataclasses import replace

from app.services.analysis_pipeline import VerifiedCitation
from app.services.financial_context import item_anchor, source_sentences
from app.services.financial_evidence import fiscal_years, money_tokens

OUTGOING_SUPPORT_REQUEST = "OUTGOING_SUPPORT_REQUEST"
UNKNOWN_SUPPORT_DIRECTION = "SUPPORT_REQUEST_DIRECTION_UNKNOWN"
SUPPORT_ROLES = (OUTGOING_SUPPORT_REQUEST, UNKNOWN_SUPPORT_DIRECTION)
PURPOSE = re.compile(r"\bmelyet\s+(.+?)\s+(?:kíván(?:nak|ja|ják)?|tervez(?:nek|ik|i)?)\s+fordítani\b", re.I)
REQUEST = re.compile(
    r"\btámogatást\s+(?:kér(?:nek|ünk)?|igényel(?:nek|t)?|javasol(?:nak|ják|unk)?)(?!\w)|"
    r"\b(?:igényelt|javasolt)\s+támogatás\b",
    re.I,
)
PROPOSAL = re.compile(r"(?:határozati|döntési)\s+javaslat\s*[.:]?", re.I)
BUDGET_YEAR = re.compile(r"\b((?:19|20|21)\d{2})(?:\.\s*évi|-(?:as|es))\s+költségvetés\w*", re.I)


def covers(outer, inner):
    return (
        outer.segment_id == inner.segment_id
        and outer.source_start <= inner.source_start
        and inner.source_end <= outer.source_end
    )


def scoped_sentences(segments):
    project, proposal = None, None
    result = []
    for part in source_sentences(segments):
        if re.match(r"^(?:Projekt|Program|Ügy|Tárgy)\s*:", part.source_excerpt, re.I):
            project, proposal = part.identity, None
        elif PROPOSAL.fullmatch(part.source_excerpt.strip()):
            proposal = part
        elif re.fullmatch(r"(?:Elfogadott\s+)?(?:Határozat|Jegyzőkönyv|Melléklet)\s*[.:]?", part.source_excerpt, re.I):
            proposal = None
        result.append({"citation": part, "project": project, "proposal": proposal})
    return result


def grant_declaration(part, amount, currency, purpose):
    text = part.source_excerpt
    money = [t for t in money_tokens(text) if t[3] != "UNKNOWN"]
    if len(money) != 1 or money[0][0] != amount or money[0][3] != currency or purpose.casefold() not in text.casefold():
        return None
    _, start, end, _ = money[0]
    payer = text[:start].strip()
    if not re.search(r"\bÖnkormányzat(?:a|ának)?(?:\s+Képviselő-testülete)?$", payer, re.I):
        return None
    recipient = re.match(
        r"\s*(?:Ft|HUF|EUR|USD)\b(?:\s*\([^)]*\))?\s+támogatást\s+(?:biztosít|nyújt|javasol)\s+(.+?)\s+számára\b",
        text[end:],
        re.I,
    )
    if (
        not recipient
        or re.search(r"\bnem\b|elutasít|visszavon", text[: end + recipient.end()], re.I)
        or re.search(r"\b(?:másik|eltérő|külön)\b", text, re.I)
        or re.search(r"\bha\b|\bamennyiben\b|feltétel|esetén|\bvolna\b", text, re.I)
    ):
        return None
    return {"payer": payer, "recipient": recipient[1]}


def budget_source(part):
    text = part.source_excerpt
    return bool(
        re.match(r"^(?:A|Az)\s+támogatást\b", text, re.I)
        and re.search(r"\bterhére\b", text, re.I)
        and re.search(r"keret|előirányzat|költségvetés", text, re.I)
        and not re.search(r"\bnem\b|másik|eltérő|feltétel|esetén|\bha\b|amennyiben", text, re.I)
    )


def request_parties(anchor, own, parts):
    direct = re.match(r"^(?:A|Az)\s+(.+?)\s+(?:támogatási\s+)?kérelmében\b", anchor.source_excerpt, re.I)
    if direct:
        return [(direct[1], anchor)]
    parties = []
    for part in parts:
        if part is own:
            break
        match = re.match(
            r"^(?:A|Az)\s+(.+?)\s+támogatási\s+kérelemmel\s+fordult\b", part["citation"].source_excerpt, re.I
        )
        if match and part["project"] == own["project"]:
            parties.append((match[1], part["citation"]))
    return parties


def party_name(value):
    return re.sub(r"^(?:a|az)\s+", "", value.casefold()).strip()


def apply_support_context(items, segments, model_citations):
    """Link evidence before missingness checks; proximity alone never establishes identity."""
    parts = scoped_sentences(segments)
    updated, logs = [], []
    candidates = {}
    for item in items:
        anchor = item_anchor(item)
        if not anchor or item.table_context or item.correction_context or item.amount is None:
            continue
        purpose = PURPOSE.search(anchor.source_excerpt)
        if (
            not purpose
            or not REQUEST.search(anchor.source_excerpt)
            or re.search(
                r"\bnem\s+(?:\w+\s+){0,3}(?:támogatást|kér|igényel)|elutasít|visszavon", anchor.source_excerpt, re.I
            )
        ):
            continue
        own = next((p for p in parts if covers(p["citation"], anchor)), None)
        if not own:
            continue
        parties = request_parties(anchor, own, parts)
        names = {party_name(name) for name, _ in parties}
        matches = []
        for index, scope in enumerate(parts):
            if scope["project"] != own["project"]:
                continue
            actors = grant_declaration(scope["citation"], item.amount, item.output.currency, purpose[1])
            if names and (len(names) != 1 or not actors or party_name(actors["recipient"]) not in names):
                continue
            own_years, grant_years = fiscal_years(anchor.source_excerpt), fiscal_years(scope["citation"].source_excerpt)
            if own_years and grant_years and own_years != grant_years:
                continue
            if actors:
                matches.append((index, scope, actors))
        candidates[item.output_id] = (anchor, purpose[1], own, matches, parties)

    for item in items:
        if item.output_id not in candidates:
            updated.append(item)
            continue
        anchor, purpose, own, matches, parties = candidates[item.output_id]
        fields = {"financial_subject": purpose, "amount_type": "PLANNED"}
        sources = {field: [anchor.identity] for field in fields}
        rules = {field: "EXPLICIT_SUPPORT_REQUEST_PURPOSE" for field in fields}
        context = {
            "version": "support_evidence_relationship_v1",
            "request_state": "PROPOSED" if re.search(r"\bjavasol\w*", anchor.source_excerpt, re.I) else "REQUESTED",
            "economic_direction": "NOT_ESTABLISHED",
            "decision_status": "NOT_ESTABLISHED",
            "coverage": "NOT_ESTABLISHED",
            "active_source": False,
            "semantic_support_verified": False,
            "payer": None,
            "recipient": None,
            "role_sources": [],
            "funding_link": None,
            "model_quote_sources": [c.identity for c in model_citations[item.output_id]],
            "backend_relationship_sources": [],
            "unresolved": [],
        }
        proof = [anchor, *(p for _, p in parties)]
        role = UNKNOWN_SUPPORT_DIRECTION
        if len(matches) == 1:
            index, scope, actors = matches[0]
            shared = sum(
                any(p[1]["citation"].identity == scope["citation"].identity for p in c[3]) for c in candidates.values()
            )
            if shared == 1:
                role = OUTGOING_SUPPORT_REQUEST
                context.update(
                    **actors,
                    economic_direction="PROPOSED_OUTFLOW" if scope["proposal"] else "OUTFLOW_STATUS_UNCONFIRMED",
                    role_sources=[anchor.identity, scope["citation"].identity, *(p.identity for _, p in parties)],
                )
                proof.append(scope["citation"])
                if scope["proposal"]:
                    proof.append(scope["proposal"])
                    context["decision_status"] = "NOT_ESTABLISHED_FROM_PROPOSAL"
                # The source must explicitly refer to this immediately preceding,
                # purpose/amount/actor-matched declaration, inside the same proposal.
                following = parts[index + 1] if index + 1 < len(parts) else None
                competing_sources = []
                for further in parts[index + 1 :]:
                    if further["proposal"] != scope["proposal"] or not budget_source(further["citation"]):
                        break
                    competing_sources.append(further)
                if (
                    following
                    and len(competing_sources) == 1
                    and scope["proposal"]
                    and following["proposal"] == scope["proposal"]
                    and budget_source(following["citation"])
                    and any(covers(c, following["citation"]) for c in model_citations[item.output_id])
                ):
                    source = following["citation"]
                    years = {int(m[1]) for m in BUDGET_YEAR.finditer(source.source_excerpt)}
                    own_years = fiscal_years(anchor.source_excerpt)
                    grant_years = fiscal_years(scope["citation"].source_excerpt)
                    if len(years) > 1 or (years and (own_years or grant_years) and years != (own_years or grant_years)):
                        context["unresolved"].append(
                            {"reason": "CONFLICTING_ITEM_AND_BUDGET_YEAR", "source": source.identity}
                        )
                    else:
                        proof.append(source)
                        fields["funding_source"] = source.source_excerpt
                        sources["funding_source"] = [p.identity for p in proof]
                        rules["funding_source"] = "PROPOSED_INTERNAL_BUDGET_SOURCE_NOT_INBOUND_GRANT"
                        if len(years) == 1 and item.output.period != "MULTI_YEAR":
                            fields["fiscal_year"] = next(iter(years))
                            sources["fiscal_year"] = [source.identity, scope["citation"].identity, anchor.identity]
                            rules["fiscal_year"] = "EXPLICIT_CITED_BUDGET_YEAR_FOR_SAME_SUPPORT"
                        transfers = []
                        reserve_names = re.findall(r"[„\"]([^”\"]+)[”\"]", source.source_excerpt)
                        for n, p in enumerate(parts):
                            c = p["citation"]
                            money = [
                                (v, currency)
                                for v, *_, currency in money_tokens(c.source_excerpt)
                                if currency != "UNKNOWN"
                            ]
                            if (
                                n
                                and p["project"] == own["project"]
                                and p["proposal"] == own["proposal"]
                                and covers(parts[n - 1]["citation"], anchor)
                                and re.search(r"\b(?:jelen|ezen|ugyanezen)\s+támogatás\b", c.source_excerpt, re.I)
                                and re.search(r"átcsoportosít", c.source_excerpt, re.I)
                                and money == [(item.amount, item.output.currency)]
                                and any(name in c.source_excerpt for name in reserve_names)
                            ):
                                transfers.append(c)
                        if len(transfers) == 1:
                            proof.append(transfers[0])
                            sources["funding_source"].append(transfers[0].identity)
                        context["funding_link"] = {
                            "item_id": item.output_id,
                            "component_item_id": None,
                            "subject": purpose,
                            "funding_state": "PLANNED",
                            "historical_state": None,
                            "decision_status": "NOT_ESTABLISHED_FROM_PROPOSAL",
                            "coverage": "NOT_ESTABLISHED",
                            "coverage_extent": "UNSPECIFIED",
                            "active_source": False,
                            "relation_status": "LINKED",
                            "method": "EXPLICIT_SUPPORT_PURPOSE_ACTORS_AND_CITED_PROPOSAL_SOURCE",
                            "scope_fiscal_year": fields.get("fiscal_year", item.output.fiscal_year),
                            "scope_period": item.output.period,
                            "funding_fiscal_year": next(iter(years)) if len(years) == 1 else None,
                            "funding_period": "UNKNOWN",
                            "source": source.identity,
                            "sources": [p.identity for p in proof],
                            "state_sources": [scope["proposal"].identity],
                            "economic_direction": "PROPOSED_OUTFLOW",
                            "transfer_required": bool(transfers) if len(transfers) == 1 else None,
                            "transfer_executed": "NOT_ESTABLISHED",
                            "free_budget_balance": "NOT_ESTABLISHED",
                        }
                else:
                    context["unresolved"].append(
                        {
                            "reason": "NO_UNAMBIGUOUS_CITED_PROPOSAL_BUDGET_SOURCE",
                            "candidate_sources": [p["citation"].identity for p in competing_sources],
                        }
                    )
            else:
                context["unresolved"].append({"reason": "MULTIPLE_ITEMS_SHARE_DECLARATION"})
        else:
            context["unresolved"].append({"reason": "NO_UNIQUE_PURPOSE_AND_ACTOR_MATCH", "matches": len(matches)})
        context["backend_relationship_sources"] = [
            p.identity for p in proof if not any(covers(c, p) for c in model_citations[item.output_id])
        ]
        context["fields"] = {
            field: {"value": value, "rule": rules[field], "sources": sources[field]} for field, value in fields.items()
        }
        updated.append(
            replace(
                item,
                output=item.output.model_copy(update=fields),
                economic_role=role,
                citations=list({c.identity: c for c in [*item.citations, *proof]}.values()),
                support_context=context,
            )
        )
        logs.append({"output_id": item.output_id, **context})
    return updated, logs


def support_funding_links(items, segments):
    by_id = {s.id: s for s in segments}
    links, references = [], []
    for item in items:
        context = item.support_context
        if not context or not context["funding_link"]:
            continue
        link = context["funding_link"]
        sid, start, end = link["source"]
        segment = by_id[sid]
        citation = VerifiedCitation(sid, segment.page_number, segment.section, start, end, segment.text[start:end])
        links.append({**link, "citation": citation})
        references.append(
            {
                **{
                    k: link[k]
                    for k in (
                        "funding_state",
                        "decision_status",
                        "historical_state",
                        "coverage",
                        "coverage_extent",
                        "relation_status",
                        "source",
                        "state_sources",
                    )
                },
                "component_item_id": None,
                "target_item_ids": [item.output_id],
                "project_source": None,
                "economic_direction": "PROPOSED_OUTFLOW",
            }
        )
    return links, references
