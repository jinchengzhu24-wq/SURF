"""Locate a quoted evidence span in the text it quotes."""

from __future__ import annotations

import unicodedata


def _folded(text: str) -> tuple[str, list[int]]:
    """NFKC + casefold with whitespace removed, plus each folded char's source index."""
    chars: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        for folded in unicodedata.normalize("NFKC", char).casefold():
            if not folded.isspace():
                chars.append(folded)
                origin.append(index)
    return "".join(chars), origin


def align_span(span: str, source: str) -> str | None:
    """The exact substring of `source` that `span` quotes.

    A model copying "右下角，加两格墙" as "右下角,加两格墙" or with changed spacing or case
    still quotes the player; the span is snapped back to the player's own characters. Returns
    None when `span` is blank or quotes nothing in `source`.
    """
    if not span or not span.strip():
        return None
    if span in source:
        return span
    folded_span, _ = _folded(span)
    folded_source, origin = _folded(source)
    if not folded_span:
        return None
    position = folded_source.find(folded_span)
    if position < 0:
        return None
    return source[origin[position] : origin[position + len(folded_span) - 1] + 1]
