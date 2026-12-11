"""Check explicit financial dimensions in generated text against its own evidence."""

import re

from app.services.financial_evidence import money_tokens

CURRENCIES = {
    "HUF": r"\b(?:Ft|HUF|forint\w*)\b",
    "EUR": r"\b(?:EUR|euró\w*)\b|€",
    "USD": r"\b(?:USD|dollár\w*)\b|\$",
}


def text_dimensions(text):
    def asserted(pattern):
        return any(
            not re.search(r"(?:nem tartalmaz|nem ad meg|nincs megad(?:ott|va))[^.!?;]*$", text[: match.start()], re.I)
            for match in re.finditer(pattern, text, re.I)
        )

    return {
        "currency": {key for key, pattern in CURRENCIES.items() if asserted(pattern)},
        "fiscal_year": set(re.findall(r"\b(?:19|20|21|22)\d{2}\b", text)),
        "vat_basis": {key for key, word in (("NET", "nettó"), ("GROSS", "bruttó")) if asserted(rf"\b{word}\b")},
    }


def unsupported_text_dimensions(text, citations):
    source = "\n".join(c.source_excerpt for c in citations)
    claimed, supported = text_dimensions(text), text_dimensions(source)
    issues = {
        field: sorted(values - supported[field]) for field, values in claimed.items() if values - supported[field]
    }
    source_money = {(a, currency) for a, *_, currency in money_tokens(source) if currency != "UNKNOWN"}
    if any((a, currency) not in source_money for a, *_, currency in money_tokens(text) if currency != "UNKNOWN"):
        issues["money_pair"] = ["amount/currency not supported together"]

    # Approval/full coverage needs affirmative evidence, not merely a mention of a grant.
    def affirmative(value):
        return bool(re.search(r"jóváhagyott|jóváhagyták|megítélt", value, re.I)) and not re.search(
            r"\bnem\b|még|feltétel|esetén|kérelem", value, re.I
        )

    if affirmative(text) and not affirmative(source):
        issues["funding_approval"] = ["approval not established"]
    if re.search(r"teljes (?:pénzügyi )?fedezet", text, re.I) and not re.search(r"\bnem\b|nem igazol", text, re.I):
        if text.casefold() not in source.casefold():
            issues["full_coverage"] = ["full coverage not established"]
    return issues


def neutral_question(output):
    return output.model_copy(
        update={
            "question": "Mely pénzügyi adatok vagy finanszírozási feltételek igényelnek további ellenőrzést?",
            "rationale": "A megadott bizonyíték nem támasztja alá a generált kérdés minden pénzügyi adatát. Emberi ellenőrzés szükséges.",
        }
    )
