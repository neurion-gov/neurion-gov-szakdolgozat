"""Complete, source-bound temporal constraints for repeated amount views only."""

import re
from datetime import date

MONTHS = "január február március április május június július augusztus szeptember október november december".split()
YEAR = r"(?:19|20|21)\d{2}"
DATE = rf"{YEAR}[.-]\s*\d{{1,2}}[.-]\s*\d{{1,2}}\.?"
CURRENCY = r"(?:Ft|forint|HUF|EUR|USD|€|\$)"
POLICY_VERSION = "complete_period_context_v1"


def calendar_date(value):
    return date(*(int(n) for n in re.findall(r"\d+", value))).isoformat()


def complete_period(value):
    """Positive whole-expression grammar: never discard an unrecognized suffix."""
    text = re.sub(r"\s+", " ", value.casefold()).strip()
    text = re.sub(r"^(?:a|az)\s+", "", text)
    try:
        match = re.fullmatch(rf"({DATE})\s*[–−-]\s*({DATE})(?:\s+(?:közötti\s+)?időszakra)?", text)
        if match:
            start, end = calendar_date(match[1]), calendar_date(match[2])
            return ("DATE_RANGE", start, end) if start <= end else None
        match = re.fullmatch(rf"({YEAR})\s*[–−-]\s*({YEAR})\.?\s+(?:évi\s+)?időszakra", text)
        if match:
            start, end = int(match[1]), int(match[2])
            return ("YEAR_RANGE", start, end) if start <= end else None
        match = re.fullmatch(rf"({YEAR})\.?\s+(iv|iii|ii|i|[1-4])\.?\s+(félév|negyedév)(?:re|ben)", text)
        if match:
            ordinal = {"i": 1, "ii": 2, "iii": 3, "iv": 4}.get(match[2], int(match[2]) if match[2].isdigit() else 0)
            kind = "HALF_YEAR" if match[3] == "félév" else "QUARTER"
            return (kind, int(match[1]), ordinal) if ordinal <= (2 if kind == "HALF_YEAR" else 4) else None
        match = re.fullmatch(rf"({DATE})(?:\s+napra)?", text)
        if match:
            return ("DATE", calendar_date(match[1]))
        for month, name in enumerate(MONTHS, 1):
            match = re.fullmatch(rf"({YEAR})\.?\s+{name}\s+(\d{{1,2}})\.?(?:\s+napra)?", text)
            if match:
                return ("DATE", date(int(match[1]), month, int(match[2])).isoformat())
            match = re.fullmatch(rf"({YEAR})\.?\s+{name}i?(?:\s+időszakra)?", text)
            if match:
                return ("MONTH", int(match[1]), month)
        match = re.fullmatch(r"(\d+)\s*[- ]?\s*(hónapos|napos|hetes|éves)(?:\s+időszakra)?", text)
        if match and int(match[1]) > 0:
            return ("DURATION", int(match[1]), match[2])
        match = re.fullmatch(rf"({YEAR})\.?\s*(?:évi|évre|évben)", text)
        if match:
            return ("YEAR", int(match[1]))
        if text in ("egyszeri", "havi", "éves", "többéves"):
            return ("FREQUENCY", text)
    except ValueError:
        return None
    return None


def amount_period_evidence(source, tokens, subject):
    """Account for all context around the price; unknown context is not missing time."""
    result = {
        "policy_version": POLICY_VERSION,
        "source": source.identity,
        "state": "UNRESOLVED",
        "constraint": None,
        "fragments": [],
    }
    if len(tokens) not in (1, 2):
        return {**result, "reason": "UNSUPPORTED_AMOUNT_CONTEXT"}
    aliases = {subject, "beszerzés", "szolgáltatás megrendelés", "szolgáltatás megrendelése"}
    names = "|".join(re.escape(s) for s in sorted(aliases, key=len, reverse=True))
    prefix = re.fullmatch(
        rf"\s*(?:\d+\.\s*)?(?:A|Az)\s+(?:{names})\s+(?P<period>.*?)"
        r"(?:becsült\s+(?:értéke|ára|költsége)|tervezett\s+(?:értéke|ára|költsége)|értéke|ára|díja|költsége)"
        r"\s*:?\s*nettó\s*",
        source.source_excerpt[: tokens[0][1]],
        re.I | re.S,
    )
    tail_start = tokens[-1][2]
    suffix = re.fullmatch(
        rf"(?:,[-–])?\s*{CURRENCY}\s*"
        + (r"\)\s*" if len(tokens) == 2 else r"(?:\+\s*0(?:[,.]0+)?\s*%\s*Áfa\s*)?")
        + r"(?P<period>.*?)\s*",
        source.source_excerpt[tail_start:],
        re.I | re.S,
    )
    if not prefix or not suffix:
        return {**result, "reason": "UNSUPPORTED_OR_INCOMPLETE_AMOUNT_CONTEXT"}
    for match, origin in ((prefix, 0), (suffix, tail_start)):
        raw = match["period"]
        left = len(raw) - len(raw.lstrip(" \r\n\t,;."))
        trimmed = raw.strip(" \r\n\t,;.")
        if not trimmed:
            continue
        start = source.source_start + origin + match.start("period") + left
        constraint = complete_period(trimmed)
        result["fragments"].append(
            {
                "segment_id": source.segment_id,
                "source_start": start,
                "source_end": start + len(trimmed),
                "source_excerpt": trimmed,
                "constraint": constraint,
            }
        )
    if not result["fragments"]:
        return {**result, "state": "ABSENT", "reason": "NO_TIME_QUALIFIER_IN_COMPLETE_AMOUNT_CONTEXT"}
    constraints = [f["constraint"] for f in result["fragments"]]
    if any(c is None for c in constraints) or len(set(constraints)) != 1:
        return {**result, "reason": "PRESENT_CONTEXT_NOT_COMPLETELY_INTERPRETED"}
    return {**result, "state": "RECOGNIZED", "constraint": constraints[0], "reason": "COMPLETE_TIME_QUALIFIER"}
