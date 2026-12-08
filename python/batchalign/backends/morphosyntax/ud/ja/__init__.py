"""Manual corrections for conversational Japanese in Stanza analyses."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..render import _NormalizedWord


def normalize_spoken_forms(words: list[_NormalizedWord]) -> None:
    """Correct the renderer-owned words before POS features and dependencies are emitted."""
    for word in words:
        if word.text == "な" and word.upos == "AUX" and word.deprel == "mark":
            word.upos, word.lemma, word.feats = "PART", "な", None

        if word.text != "ま":
            continue
        if word.upos == "NOUN" and word.lemma in {"間", "ま"}:
            # A detached ま can be labelled as an oblique noun. A case
            # particle or modifier is evidence for lexical 間 (an interval).
            if word.deprel not in {"obl", "advmod", "discourse", "dep", "root"}:
                continue
            if any(child.head == word.id and child.deprel != "punct" for child in words):
                continue
        elif word.upos != "INTJ":
            continue
        word.upos, word.lemma, word.feats = "INTJ", "ま", None
        if word.head:
            word.deprel = "discourse"
