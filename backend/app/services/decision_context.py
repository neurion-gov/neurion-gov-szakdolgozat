"""Locate a proposal heading without treating its operative words as adopted decisions."""

import re

HEADING = re.compile(r"\b(?:határozati|döntési)\s+javaslat\b|\bszerződéstervezet\b", re.I)


def proposed_appropriation(anchor_text):
    return bool(
        re.search(r"\bjóváhagyja\b|\bbiztosítja\b|\belrendeli\b|kerüljön.{0,50}betervezésre", anchor_text, re.I)
        and not re.search(r"\bmár\b|\bkorábban\b|elfogadta|biztosította|került", anchor_text, re.I)
    )


def proposal_context(citations, segments):
    ordered = sorted(segments, key=lambda s: s.sequence)
    headings = []
    by_id = {s.id: s for s in ordered}
    for segment in ordered:
        for match in HEADING.finditer(segment.text):
            # References such as 'the proposal's approval requires...' are not headings.
            line_start = segment.text.rfind("\n", 0, match.start()) + 1
            line_end = segment.text.find("\n", match.end())
            line = segment.text[line_start : line_end if line_end >= 0 else len(segment.text)].strip()
            if line.casefold() != match[0].casefold():
                continue
            headings.append((segment.sequence, match.start(), segment.id, match.end(), match[0]))
    matches = []
    for citation in citations:
        segment = by_id[citation.segment_id]
        prior = [h for h in headings if (h[0], h[1]) <= (segment.sequence, citation.source_start)]
        if not prior:
            return None  # Mixed historical/proposed citations are not forced into one state.
        matches.append(max(prior))
    if not matches:
        return None
    heading = max(matches)
    return {
        "kind": "PROPOSAL_TEXT_NOT_PROOF_OF_ADOPTION",
        "heading_source": [heading[2], heading[1], heading[3]],
        "heading_quote": heading[4],
        "rule": "EXACT_STANDALONE_PROPOSAL_HEADING_PRECEDES_CITED_SOURCE",
        "semantic_support_verified": False,
    }
