"""Stanza `tokenize_postprocessor` — faithful port of BA2.

BA2 forces Stanza's tokenizer to honor the upstream (space-split) word
boundaries when `retokenize=False`, and applies a set of per-language clitic
/ MWT fixes. This matters for parity on contractions (English `it's`), Italian
`lei`, French `aujourd'hui`, and CJK languages where Stanza's own
segmentation would otherwise diverge from the main-tier tokenization.

Port of `batchalign2/batchalign/pipelines/morphosyntax/ud.py`:
`tokenizer_processor`, `conform`, `matches`, `matches_in`, `front_matches`,
`adlist_postprocessor`. Character alignment uses the shared `batchalign.utils.dp` wrapper.

A Stanza `tokenize_postprocessor` receives a list of sentences, each a list of
tokens (a token is a `str`, or a `(text, is_mwt)` tuple). We rewrite each
sentence's token list so it aligns to the original passage's whitespace split.
"""

from __future__ import annotations

import copy
import re
from itertools import groupby

from batchalign.utils.dp import PayloadTarget, ReferenceTarget, align
from .it.workarounds import NATIVE_MWT_SURFACES


_ENGLISH_APOSTROPHELESS_MWT = re.compile(
    r"^(?:(?:ai|are|ca|could|did|does|do|had|has|have|is|must|need|sha|should|was|were|wo|would)nt"
    r"|(?:could|might|must|should|they|we|would|you)ve"
    r"|cannot|heres|im|ive|thats|theres|theyre|whats|youre)$"
)

_ENGLISH_CONVENTIONAL_WORDS = frozenset(
    "cmon dunno gimme gonna gotta kinda lemme lotta outta sorta wanna whatnot".split()
)


def conform(i):
    """A token may be a bare string or a `(text, is_mwt)` tuple; get its text."""
    return i[0] if isinstance(i, tuple) else i


def matches(i, word):
    return (isinstance(i, tuple) and i[0] == word) or (i == word)


def matches_in(i, fragment):
    return (isinstance(i, tuple) and fragment in i[0]) or (fragment in i)


def front_matches(i, word):
    return (isinstance(i, tuple) and i[: len(word)] == word) or (i[: len(word)] == word)


# Stanza's Japanese tokenizer sees ordinary unspaced Japanese on every
# pass, including after we have written its word boundaries into CHAT.
_JAPANESE_LETTER = r"[ぁ-ヿ㐀-䶿一-鿿々ヶ\U00020000-\U000323AF]"
_JAPANESE_SPACE = re.compile(rf"(?<={_JAPANESE_LETTER}) +(?={_JAPANESE_LETTER})")


def japanese_tokenizer_text(text: str) -> str:
    return _JAPANESE_SPACE.sub("", text)


def retokenize_chat_words(tokens, source: str, *, preserve_spaces: bool):
    """Overlay CHAT word boundaries and shortenings on native tokenizer output."""
    if not preserve_spaces and "(" not in source:
        return tokens
    words = source.split()
    text = "".join(conform(token) for token in tokens)
    if text != "".join(words).replace("(", "").replace(")", ""):
        return tokens

    # Keep native MWT metadata on every token whose boundaries survive.
    original = {}
    boundaries = {0}
    offset = 0
    for token in tokens:
        end = offset + len(conform(token))
        original[offset, end] = token
        boundaries.add(end)
        offset = end

    offset = 0
    for word in words:
        end = offset + len(word.replace("(", "").replace(")", ""))
        if preserve_spaces:
            boundaries.update((offset, end))
        parens = 0
        for match in re.finditer(r"(?:\([^()]+\))+", word):
            start = offset + match.start() - parens
            annotation = match[0]
            length = len(annotation.replace("(", "").replace(")", ""))
            stop = start + length
            boundaries.difference_update(range(start + 1, stop))
            if start in boundaries and stop in boundaries:
                # Never isolate a fully unspoken word such as (けど).
                if stop < end:
                    boundaries.discard(stop)
                elif start > offset:
                    boundaries.discard(start)
            parens += len(annotation) - length
        offset = end

    cuts = sorted(boundaries)
    return [original.get((left, right), text[left:right])
            for left, right in zip(cuts, cuts[1:])]


def tokenizer_processor(tokenized, lang, sent):
    """Re-align Stanza's tokenization of one sentence to `sent`'s word split.

    `lang` is a list of language codes (BA2 passes `list(langs_alpha2)`), so the
    per-language branches use `"en" in lang` membership tests.
    """
    # Split candidates that contain spaces, but retain Stanza's MWT marker
    # when the candidate itself remains intact. The marker authorizes the MWT
    # processor to analyze components *inside* one authoritative CHAT word;
    # the alignment below still prevents native tokenization from changing
    # boundaries between CHAT words.
    split_candidates = []
    for candidate in tokenized:
        fragments = conform(candidate).split(" ")
        if len(fragments) == 1:
            split_candidates.append(candidate)
        else:
            split_candidates.extend(fragments)
    tokenized = split_candidates
    res: list = []
    split_passage = sent.split(" ")

    # char-level alignment backplates: split_passage is reference, tokenized is payload
    targets: list[PayloadTarget] = []
    refs: list[ReferenceTarget] = []
    for indx, i in enumerate(tokenized):
        for char in conform(i):
            if char.strip() != "":
                targets.append(PayloadTarget(char.strip(), indx))
    for indx, i in enumerate(split_passage):
        for char in i:
            if char.strip() != "":
                refs.append(ReferenceTarget(char.strip(), indx))

    # group tokenized indices that map to the same reference word → combine
    groups = []
    alignment = align(targets, refs, tqdm=False)
    alignments = groupby(alignment, lambda x: x.reference_payload)
    for key, grp in alignments:
        group = []
        for elem in grp:
            group.append(elem.payload)
        groups.append(list(sorted(set(group))))

    seen = []
    new_toks = []
    for i in groups:
        i = list(filter(lambda x: x not in seen, i))
        if len(i) == 1:
            new_toks.append(tokenized[i[0]])
        elif len(i) == 0:
            continue
        else:
            text = "".join(conform(tokenized[j]) for j in i)
            if "it" in lang and ("'" in text or "’" in text):
                # Keep Stanza's native prefix+noun tokenization so its MWT
                # model expands only the marked prefix (``sull'`` → ``su`` +
                # ``l'``), not the recombined CHAT word. The renderer groups
                # these adjacent tokens back under the authoritative word.
                new_toks.extend(tokenized[j] for j in i)
            else:
                is_mwt = any(
                    isinstance(tokenized[j], tuple) and tokenized[j][1] is True
                    for j in i
                )
                new_toks.append((text, is_mwt))
        seen += i

    tokenized = new_toks

    indx = 0
    while indx < len(tokenized):
        i = tokenized[indx]
        if (
            isinstance(i, tuple)
            and i[1] is True
            and (
                (("it" in lang) and i[0].casefold() == "dai")
                or (("en" in lang) and i[0].casefold() in _ENGLISH_CONVENTIONAL_WORDS)
            )
        ):
            # Preserve the established whole-word analyses for conventional
            # English CHAT spellings. ``dunno`` is not the unrelated verb
            # ``dun`` plus ``no``; ``whatnot`` is lexical; and ``gonna`` /
            # ``wanna`` are dictionary-recognized informal spellings. Italian
            # ``dai`` is ambiguous between the verb ``dare`` and ``da + i``.
            # Keep these intact for contextual POS tagging.
            res.append(i[0])
        elif (
            ("en" in lang)
            and isinstance(i, tuple)
            and i[1] is True
            and "'" not in i[0]
            and _ENGLISH_APOSTROPHELESS_MWT.fullmatch(i[0].casefold()) is None
        ):
            # GUM's tokenizer occasionally marks ordinary words and names as
            # MWT candidates (observed examples include ``connor`` and
            # ``anna``). Admit punctuation-free English candidates only when
            # their surface is a known contraction; otherwise retain the
            # authoritative CHAT word without authorizing an internal split.
            res.append(i[0])
        elif (
            ("it" in lang)
            and isinstance(i, tuple)
            and i[1] is True
            and "'" not in i[0]
            and "’" not in i[0]
            and i[0].casefold() not in NATIVE_MWT_SURFACES
        ):
            # Italian's tokenizer can mark ordinary inflected words as MWT
            # candidates.  The MWT model then invents components: observed
            # ``bianche`` became ``bia + nce + he`` and even emitted the
            # invalid dependency label ``iob``. Admit only the closed Italian
            # inventory whose resulting analysis is covered by regression
            # tests; suffix inference confuses nouns such as ``pistola`` with
            # productive verb/pronominal clitics.
            res.append(i[0])
        elif ("it" in lang) and isinstance(i, tuple) and ("'" in i[0] or "’" in i[0]):
            # Preserve Stanza's native MWT marker on an elided preposition
            # prefix such as ``sull'``. The following noun remains a separate
            # Stanza token until the renderer groups both under the CHAT word.
            res.append(i)
        elif (
            ("it" in lang)
            and matches(i, "i")
            and len(res) != 0
            and matches(res[-1], "le")
        ):
            res.pop(-1)
            res.append("lei")
        elif ("pt" in lang) and matches(i, "d'água"):
            res.append(("d'água", True))
        elif ("fr" in lang) and matches(i, "aujourd'hui"):
            res.append("aujourd'hui")
        elif ("fr" in lang) and matches(i, "aujourd'"):
            res.append("aujourd'hui")
            indx += 1
        elif ("fr" in lang) and matches(i, "au"):
            res.append((conform(i), True))
        elif ("fr" in lang) and re.match(r"(\w')+\w+", conform(i)):
            parts = conform(i).split("'")
            with_clitic, without = parts[:-1], parts[-1]
            for elem in with_clitic:
                res.append((f"{elem}'", False))
            res.append((f"{without}", False))
        elif ("fr" in lang) and conform(i).split("'")[0] in [
            "jusqu",
            "puisqu",
            "quelqu",
            "aujourd",
        ]:
            before, after = conform(i).split("'")
            res.append((f"{before}'", False))
            res.append((after, False))
        elif (
            ("en" in lang)
            and matches_in(i, "'")
            and not (
                len(conform(i).split("'")) > 1
                and conform(i).split("'")[0].strip() == "o"
            )
        ):
            res.append((conform(i), True))
        elif ("nl" in lang) and conform(i).endswith("'s"):
            res.append((conform(i), False))
        else:
            res.append(i)
        indx += 1

    return res


def adlist_postprocessor(i, lang, adlist):
    """Apply a custom MWT lexicon (`adlist`) to a tokenized sentence."""
    cpy = copy.deepcopy(i)
    adlist = {k.lower(): v for k, v in adlist.items()}

    for indx, tok in enumerate(cpy):
        if conform(tok).lower() in adlist:
            cpy[indx] = (conform(tok), list(adlist[conform(tok).lower()]))

    return cpy


__all__ = [
    "conform",
    "matches",
    "matches_in",
    "front_matches",
    "tokenizer_processor",
    "adlist_postprocessor",
]
