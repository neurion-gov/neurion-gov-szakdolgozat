"""Content-bound source IDs: the model selects existing spans, never reconstructs quotes."""

import hashlib
import json
import re
from dataclasses import asdict, dataclass

CATALOG_VERSION = "source_elements_v1"
CATALOG_MARKER = "\nSOURCE_CATALOG_JSON:\n"
MAX_ELEMENT_CHARACTERS = 500


@dataclass(frozen=True)
class SourceElement:
    source_id: str
    segment_id: str
    source_start: int
    source_end: int
    source_excerpt: str
    page_number: int | None
    section: str | None


def source_id(segment_id, start, end, text):
    value = f"{segment_id}:{start}:{end}:{text}".encode()
    return "e" + hashlib.sha256(value).hexdigest()[:12]


def bounded_spans(text, start, end):
    while start < end:
        while start < end and text[start].isspace():
            start += 1
        stop = min(end, start + MAX_ELEMENT_CHARACTERS)
        if stop < end:
            boundary = max(text.rfind(" ", start, stop), text.rfind("\n", start, stop))
            if boundary > start:
                stop = boundary
        trimmed = stop
        while trimmed > start and text[trimmed - 1].isspace():
            trimmed -= 1
        if trimmed > start:
            yield start, trimmed
        start = stop


def source_elements(segments):
    elements = {}
    for segment in segments:
        text = segment.text
        spans = set()
        # Both wrapped paragraphs and physical lines are addressable. Even repeated
        # literal lines have distinct IDs because their source positions differ.
        for pattern in (r"[^\r\n]+", r"[^\n](?:.*?)(?=\n\s*\n|\Z)"):
            for match in re.finditer(pattern, text, re.S):
                spans.update(bounded_spans(text, match.start(), match.end()))
        # Optional exact subclauses let the model select one coordinated item,
        # rather than a line containing unrelated prices. Decimal commas are
        # never boundaries; all original line/paragraph elements remain available.
        for line in re.finditer(r"[^\r\n]+", text):
            start = line.start()
            for boundary in re.finditer(r";|\s+és\s+|,(?=\s+[^\W\d_])", line[0], re.I):
                spans.update(bounded_spans(text, start, line.start() + boundary.start()))
                start = line.start() + boundary.end()
            spans.update(bounded_spans(text, start, line.end()))
        for start, end in sorted(spans):
            quote = text[start:end]
            key = source_id(segment.id, start, end, quote)
            element = SourceElement(key, segment.id, start, end, quote, segment.page_number, segment.section)
            if key in elements and elements[key] != element:
                raise ValueError("Source catalog identity collision")
            elements[key] = element
    return elements


def render_source_catalog(segments):
    return json.dumps(
        [
            {"source_id": e.source_id, "page": e.page_number, "text": e.source_excerpt}
            for e in source_elements(segments).values()
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def source_catalog_audit(segments):
    return {
        "version": CATALOG_VERSION,
        "semantic_support_verified": False,
        "elements": [
            {
                **{k: v for k, v in asdict(e).items() if k != "source_excerpt"},
                "text_sha256": hashlib.sha256(e.source_excerpt.encode()).hexdigest(),
            }
            for e in source_elements(segments).values()
        ],
    }
