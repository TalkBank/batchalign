"""Kazakh CHAT verb analyses for the small TalkBank Stanza model.

Only use a suffix when the model also supports the stem or construction.
Keep derived lemmas intact. In particular, a final -т or -ір does not by
itself license splitting a causative.
"""

from __future__ import annotations

import re

Analysis = tuple[str, str, list[str]]

# Exceptional surface/lemma pairs, limited to attested participle errors.
_PARTICIPLES = {
    ("өскенде", "өскен"): ("өс", "Loc"),
    ("ұрғанда", "ұрған"): ("ұр", "Loc"),
    ("сөйлегенімді", "сөйлекен"): ("сөйле", "Acc", "S1"),
}
_PART = re.compile(r"(?:ған|ген|қан|кен|атын|етін|йтын|йтін)(да|де|ын|ін)?")
_NEGATIVE = re.compile(
    r"(.+?)([мбп][ае])й(мын|мін|мыз|міз|сың|сің|сыңдар|сіңдер|ды|ді)"
)
_PRESENT_PERSON = {
    "мын": "S1",
    "мін": "S1",
    "мыз": "P1",
    "міз": "P1",
    "сың": "S2",
    "сің": "S2",
    "сыңдар": "P2",
    "сіңдер": "P2",
    "ды": "3",
    "ді": "3",
}
_PAST = re.compile(r"(.+?)(ды|ді|ты|ті)(м|ң|ңдар|ңдер|қ|к)?")
_PAST_PERSON = {
    None: "3",
    "м": "S1",
    "ң": "S2",
    "ңдар": "P2",
    "ңдер": "P2",
    "қ": "P1",
    "к": "P1",
}


def _surface(text: str) -> str:
    return text.casefold().replace("(", "").replace(")", "")


def correct(
    text: str, following: str, unit: Analysis, feats: dict[str, str]
) -> Analysis:
    """Correct a rendered unit without changing word boundaries or dependencies."""
    pos, lemma, features = unit
    surface, stem = _surface(text), lemma.casefold()
    if pos not in {"verb", "aux", "noun"} or not stem:
        return unit

    # Never erase explicit voice, polarity or other independent annotations
    # while replacing a conflicting tense / agreement analysis.
    if any(feats.get(key) for key in ("Voice", "Polarity", "Polite")):
        return unit
    # The model emits Evident=Fh for екен. The CHAT convention is specific
    # to this auxiliary, not a general equivalence between Fh and Evid.
    if (pos, stem, surface) == ("aux", "е", "екен"):
        return pos, stem, ["Evid"]
    if feats.get("Evident"):
        return unit

    # In -ғым кел- the following verb carries finiteness. Require adjacency,
    # including when Stanza has treated the first word as a noun.
    if surface.endswith(("ғым", "гім", "қым", "кім")) and len(surface) > 3:
        if _surface(following) in {"келе", "келеді", "келіп"}:
            return "verb", surface[:-3], ["Opt", "S1"]

    exception = _PARTICIPLES.get((surface, stem))
    if exception:
        base, *ending = exception
        return "verb" if pos == "noun" else pos, base, ["Part", *ending]
    if pos == "noun":
        return unit

    suffix = surface[len(stem) :] if surface.startswith(stem) else ""
    if features == ["Inf", "Perf", "S"]:
        # The same model signature occurs on nouns and lexicalized adverbs.
        if surface in {"әріп", "бүйтіп", "сөйтіп"}:
            return unit
        if suffix in {"п", "ып", "іп"} or (
            stem.endswith("п") and surface == stem[:-1] + "уып"
        ):
            return pos, stem, ["Conv"]

    form = feats.get("VerbForm")
    tense = feats.get("Tense")
    if form == "Fin" and tense == "Pres" and feats.get("Mood") == "Ind":
        negative = _NEGATIVE.fullmatch(surface)
        if negative:
            base, marker, ending = negative.groups()
            if stem in {base, base + marker, base + marker + "й"}:
                return pos, base, ["Fin", "Ind", "Pres", "Neg", _PRESENT_PERSON[ending]]

    if suffix in {"шы", "ші"}:
        return pos, stem, ["Fin", "Imp", "Pol", "S2"]

    if form in {"Part", "Ger"} or (form == "Fin" and tense == "Past"):
        part = _PART.fullmatch(suffix)
        if part:
            case = part.group(1)
            if case in {"да", "де"}:
                return pos, stem, ["Part", "Loc"]
            if case in {"ын", "ін"}:
                return pos, stem, ["Part", "Acc", "S3"]
            return pos, stem, ["Part"]

    if form == "Ger" and suffix in {"у", "уға", "уге"}:
        return pos, stem, ["Vnoun"] if suffix == "у" else ["Vnoun", "Dat"]
    if feats.get("Mood") == "Cnd" and suffix in {"са", "се"} and "S3" in features:
        return pos, stem, ["Cnd", "3"]

    if form not in {"Fin", "Ger"} or feats.get("Mood") not in {None, "", "Ind"}:
        return unit

    past = _PAST.fullmatch(surface)
    if past:
        base, marker, person = past.groups()
        # A present stem extended with а/е/й also ends in -ды/-ді (ұрады).
        if (person or not base.endswith(("а", "е", "й"))) and (
            stem == base or (person and stem == base + marker)
        ):
            return pos, base, ["Fin", "Ind", "Past", _PAST_PERSON[person]]

    if suffix in {"айын", "ейін", "йын", "йін"}:
        return pos, stem, ["Fin", "Imp", "S1"]
    if suffix in {"айық", "ейік", "йық", "йік"}:
        return pos, stem, ["Fin", "Imp", "P1"]
    if tense == "Pres" and suffix in {"сың", "сің", "асың", "есің", "йсың", "йсің"}:
        return pos, stem, ["Fin", "Ind", "Pres", "S2"]
    return unit
