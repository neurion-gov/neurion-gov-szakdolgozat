"""Quote anchoring v1: exact first, whitespace-only fallback, original-text offsets."""

from dataclasses import dataclass


@dataclass(frozen=True)
class QuoteMatch:
    start: int
    end: int
    method: str


def whitespace_projection(text: str) -> tuple[str, list[tuple[int, int]]]:
    characters, spans = [], []
    for index, character in enumerate(text):
        if character.isspace():
            if characters and characters[-1] == " ":
                spans[-1] = (spans[-1][0], index + 1)
            else:
                characters.append(" ")
                spans.append((index, index + 1))
        else:
            characters.append(character)
            spans.append((index, index + 1))
    return "".join(characters), spans


def occurrences(text: str, quote: str) -> list[int]:
    positions = []
    start = text.find(quote)
    while start >= 0:
        positions.append(start)
        if len(positions) > 1:
            break
        start = text.find(quote, start + 1)
    return positions


def resolve_quote(text: str, quote: str) -> QuoteMatch | None:
    if not quote or not quote.strip():
        return None
    exact = occurrences(text, quote)
    if len(exact) == 1:
        return QuoteMatch(exact[0], exact[0] + len(quote), "EXACT")
    if exact:
        return None
    normalized, spans = whitespace_projection(text)
    normalized_quote, _ = whitespace_projection(quote)
    if normalized_quote.startswith(" ") or normalized_quote.endswith(" "):
        return None
    matches = occurrences(normalized, normalized_quote)
    if len(matches) != 1:
        return None
    start = matches[0]
    end = start + len(normalized_quote)
    return QuoteMatch(spans[start][0], spans[end - 1][1], "WHITESPACE_ONLY")
