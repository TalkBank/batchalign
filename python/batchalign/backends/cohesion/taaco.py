"""TAACO 2.1.3 local sentence overlap, with one CHAT utterance per sentence."""

from __future__ import annotations

from collections import defaultdict
from functools import cached_property
from threading import Lock

from batchalign.backends.base import BatchPolicy, Cohesion

from .lexicons import REVISION, Lexicons, load_lexicons

_CATEGORIES = ("all", "content", "function", "noun", "verb", "adjective", "adverb",
               "pronoun", "argument")
_SYNONYMS = ("noun_synonym", "verb_synonym")
_PUNCTUATION = {"'", '"', ".", ",", "?", "!", ")", "(", "%", "/", "-", "_",
                "-LRB-", "-RRB-", "SYM", ":", ";", "_SP"}


def _sentence_features(words, lexicons: Lexicons):
    """TAACO uses Penn tags, with special rules for auxiliaries and demonstratives."""
    features: dict[str, list[str]] = defaultdict(list)
    arguments: list[tuple[str, str] | None] = []
    for word in words:
        arguments.append(None)
        tag = word.xpos
        if tag in _PUNCTUATION:
            continue
        lemma = word.lemma.lower()
        features["all"].append(lemma)
        content = False
        if tag in {"NN", "NNS", "NNP", "NNPS"}:
            features["noun"].append(lemma)
            arguments[-1] = ("noun", lemma)
            content = True
        elif tag in {"PRP", "PRP$"}:
            features["pronoun"].append(lemma)
            arguments[-1] = ("pronoun", lemma)
        elif tag in {"JJ", "JJR", "JJS"}:
            features["adjective"].append(lemma)
            content = True
        elif tag in {"VB", "VBD", "VBG", "VBN", "VBP", "VBZ", "MD"} and word.upos != "AUX":
            features["verb"].append(lemma)
            content = True
        elif tag in {"RB", "RBR", "RBS"}:
            features["adverb"].append(lemma)
            content = lemma in lexicons.adjectives or (
                lemma.endswith("ly") and lemma[:-2] in lexicons.adjectives
            )
        features["content" if content else "function"].append(lemma)
        if arguments[-1] is not None:
            features["argument"].append(lemma)
        # TAACO adds unattended demonstratives to the pronoun list only.
        if word.text.lower() in {"this", "that", "these", "those"} and word.deprel != "det":
            features["pronoun"].append(lemma)
    return features, arguments


def _overlap_rows(sentences, lexicons: Lexicons):
    """Score each source against the next one or two complete sentences."""
    from batchalign._core.proto import CohesionRow, CohesionScore

    markers: list[list[int | None]] = [[None] * len(args) for _, args in sentences]
    scores: list[list[CohesionScore]] = [[] for _ in sentences]
    active = [i for i, (_, arguments) in enumerate(sentences) if arguments]
    last: dict[tuple[str, str], tuple[int, list[int], int | None]] = {}
    next_group = 0
    for index, line in enumerate(active):
        current, arguments = sentences[line]
        positions: dict[tuple[str, str], list[int]] = defaultdict(list)
        for j, key in enumerate(arguments):
            if key is not None:
                positions[key].append(j)
        for key, here in positions.items():
            previous = last.get(key)
            group = None
            if previous and index - previous[0] <= 2:
                prior, there, group = previous
                if group is None:
                    group = next_group
                    next_group += 1
                    for j in there:
                        markers[active[prior]][j] = group
                for j in here:
                    markers[line][j] = group
            last[key] = (index, here, group)

        following = [sentences[i][0] for i in active[index + 1:index + 3]]
        if not following:
            continue
        for category in _CATEGORIES:
            source = set(current.get(category, ()))
            matched: set[str] = set()
            for width, target in enumerate(following, start=2):
                matched.update(source.intersection(target.get(category, ())))
                scores[line].append(CohesionScore(
                    window=width, category=category, matched=len(matched),
                    total=len(source), matched_lemmas=sorted(matched),
                ))

        # Each occurrence in the next sentence contributes separately. A
        # single target token may also match several distinct source lemmas.
        for category, lookup in (("noun", lexicons.nouns), ("verb", lexicons.verbs)):
            source = set(current.get(category, ()))
            hits = 0
            matched = set()
            for token in following[0].get(category, ()):
                matches = source.intersection(lookup.get(token, [token]))
                hits += len(matches)
                matched.update(matches)
            scores[line].append(CohesionScore(
                window=2, category=category + "_synonym", matched=hits,
                total=1, matched_lemmas=sorted(matched),
            ))
    return [
        CohesionRow(markers=m, scores=s, concepts=list(dict.fromkeys(features.get("content", ()))))
        for (features, _), m, s in zip(sentences, markers, scores, strict=True)
    ]


class TaacoBackend(Cohesion):
    """English local cohesion using Stanza and the TAACO 2.1.3 lexicons."""

    def __init__(self):
        from batchalign.backends.morphosyntax.stanza import _import_stanza_runtime

        self._stanza = _import_stanza_runtime()
        self._lock = Lock()

    @property
    def name(self):
        return f"taaco:local-en:stanza-{self._stanza.__version__}:{REVISION}:v2"

    @property
    def batch_policy(self):
        return BatchPolicy.one()

    @cached_property
    def _pipeline(self):
        from stanza.pipeline.core import DownloadMethod

        return self._stanza.Pipeline(
            lang="en", processors="tokenize,pos,lemma,depparse", tokenize_pretokenized=True,
            download_method=DownloadMethod.REUSE_RESOURCES,
        )

    def call(self, batch, *, progress=None, **kwargs):
        from batchalign._core.proto import CohesionOutput

        outputs = []
        for item in batch:
            if item.language not in {None, "eng", "en"}:
                raise ValueError(f"TAACO cohesion requires English, got {item.language!r}")
            tokens = [text.split() for text in item.utterances]
            positions = [i for i, words in enumerate(tokens) if words]
            features = [({}, []) for _ in tokens]
            with self._lock:
                lexicons = load_lexicons()
                if positions:
                    doc = self._pipeline([tokens[i] for i in positions])
                    for i, sentence in zip(positions, doc.sentences, strict=True):
                        if [word.text for word in sentence.words] != tokens[i]:
                            raise ValueError("Stanza changed CHAT word boundaries during cohesion")
                        features[i] = _sentence_features(sentence.words, lexicons)
            outputs.append(CohesionOutput(
                source_id=item.source_id, rows=_overlap_rows(features, lexicons),
            ))
        return outputs
