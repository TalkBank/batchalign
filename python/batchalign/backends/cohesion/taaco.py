"""English local lexical overlap from Crossley, Kyle & McNamara (2016)."""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from threading import Lock

from batchalign.backends.base import BatchPolicy, Cohesion

# NLTK tag prefixes mapped to the paper's POS overlap categories and WordNet.
_POS = {"N": ("noun", "n"), "V": ("verb", "v"), "J": ("adjective", "a"), "R": ("adverb", "r")}
_CATEGORIES = ("all", "content", "argument", "noun", "pronoun", "verb", "adjective", "adverb",
               "noun_synonym", "verb_synonym")


@lru_cache(maxsize=16384)
def _synonyms(lemma, pos):
    from nltk.corpus import wordnet

    return frozenset(name.casefold() for synset in wordnet.synsets(lemma, pos=pos)
                     for name in synset.lemma_names())


def _sentence_features(tagged, lemmatizer):
    features = defaultdict(set)
    arguments = []
    for word, tag in tagged:
        word = word.casefold()
        category, pos = _POS.get(tag[:1], ("", None))
        if tag in {"PRP", "PRP$", "WP", "WP$"}:
            category = "pronoun"
        lemma = lemmatizer.lemmatize(word, pos) if pos else word
        features["all"].add(lemma)
        if category:
            features[category].add(lemma)
        if pos:
            features["content"].add(lemma)
        if category in {"noun", "pronoun"}:
            features["argument"].add(lemma)
            arguments.append((category, lemma))
        else:
            arguments.append(None)
        if category in {"noun", "verb"}:
            features[category + "_synonym"].update(_synonyms(lemma, pos))
    return features, arguments


def _overlap_rows(sentences):
    """Return aligned word markers and directional two-/three-utterance scores."""
    from batchalign._core.proto import CohesionRow, CohesionScore

    markers = [[None] * len(arguments) for _, arguments in sentences]
    scores = [[] for _ in sentences]
    last = {}
    next_group = 0
    for index, (current, arguments) in enumerate(sentences):
        positions = defaultdict(list)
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
                        markers[prior][j] = group
                for j in here:
                    markers[index][j] = group
            last[key] = (index, here, group)

        for width in (2, 3):
            if index + 1 < width:
                continue
            context = sentences[index + 1 - width:index]
            for category in _CATEGORIES:
                base = category.removesuffix("_synonym")
                candidates = current.get(base, set())
                antecedents = set().union(*(features.get(category, ()) for features, _ in context))
                scores[index].append(CohesionScore(
                    window=width, category=category, matched=len(candidates & antecedents),
                    total=len(candidates),
                ))
    return [CohesionRow(markers=m, scores=s) for m, s in zip(markers, scores, strict=True)]


class TaacoBackend(Cohesion):
    """Local English cohesion using NLTK tagging and WordNet lemmatization."""

    def __init__(self):
        from nltk import __version__

        self._version = __version__
        self._lock = Lock()

    @property
    def name(self):
        return f"taaco:local-en:nltk-{self._version}:v1"

    @property
    def batch_policy(self):
        return BatchPolicy.one()

    def call(self, batch, *, progress=None, **kwargs):
        from nltk import pos_tag_sents
        from nltk.stem import WordNetLemmatizer
        from batchalign._core.proto import CohesionOutput

        outputs = []
        for item in batch:
            if item.language not in {None, "eng", "en"}:
                raise ValueError(f"TAACO cohesion requires English, got {item.language!r}")
            with self._lock:
                try:
                    tagged = pos_tag_sents([text.split() for text in item.utterances])
                    lemmatizer = WordNetLemmatizer()
                    features = [_sentence_features(sent, lemmatizer) for sent in tagged]
                except LookupError as exc:
                    raise RuntimeError("TAACO needs NLTK data. Run python -m nltk.downloader "
                                       "averaged_perceptron_tagger_eng wordnet") from exc
            outputs.append(CohesionOutput(source_id=item.source_id, rows=_overlap_rows(features)))
        return outputs
