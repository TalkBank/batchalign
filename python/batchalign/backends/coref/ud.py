"""Stanza document-level coreference on CHAT word boundaries."""

from __future__ import annotations

from functools import lru_cache
from threading import Lock
from typing import Any

from batchalign.backends.base import BatchPolicy, Coref
from batchalign.backends.morphosyntax.ud.lang import to_stanza


class StanzaCorefBackend(Coref):
    def __init__(self, *, package: str | None = None) -> None:
        from batchalign.backends.morphosyntax.stanza import _import_stanza_runtime

        self._stanza = _import_stanza_runtime()
        self._package = package
        self._lock = Lock()
        self._pipeline = lru_cache(maxsize=1)(self._load_pipeline)

    @property
    def name(self) -> str:
        return f"stanza-coref:{self._stanza.__version__}:{self._package or 'default'}:v1"

    @property
    def batch_policy(self) -> BatchPolicy:
        return BatchPolicy.one()

    def _load_pipeline(self, lang: str) -> Any:
        from stanza.pipeline.core import DownloadMethod

        pipe = self._stanza.Pipeline(
            lang=lang, processors="tokenize,coref", tokenize_pretokenized=True,
            coref_use_zeros=False, package={"coref": self._package} if self._package else "default",
            download_method=DownloadMethod.REUSE_RESOURCES,
        )
        if "coref" not in pipe.processors:
            raise ValueError(f"Stanza has no coreference processor for {lang!r}")
        return pipe

    def call(self, batch, *, progress=None, **kwargs):
        from batchalign._core.proto import CorefOutput

        outputs = []
        for item in batch:
            rows = [""] * len(item.utterances)
            positions = [i for i, text in enumerate(item.utterances) if text.strip()]
            if item.speakers and len(item.speakers) != len(rows):
                raise ValueError("Coreference requires one speaker per utterance when supplied")
            if positions:
                sentences = [item.utterances[i].split() for i in positions]
                with self._lock:
                    pipe = self._pipeline(to_stanza(item.language or "eng"))
                    doc = pipe(sentences, processors="tokenize")
                    for i, sentence in zip(positions, doc.sentences, strict=True):
                        if item.speakers:
                            sentence.speaker = item.speakers[i]
                    doc = pipe(doc, processors="coref")
                for i, words, sentence in zip(positions, sentences, doc.sentences, strict=True):
                    if [word.text for word in sentence.words] != words:
                        raise ValueError("Stanza changed CHAT word boundaries during coreference")
                    cells = []
                    for word in sentence.words:
                        refs = []
                        for ref in word.coref_chains or ():
                            left = "(" if ref.is_start else ""
                            right = ")" if ref.is_end else ""
                            refs.append(f"{left}{ref.chain.index}{right}")
                        cells.append(" ".join(refs) or "-")
                    if any(cell != "-" for cell in cells):
                        rows[i] = ", ".join(cells)
            outputs.append(CorefOutput(source_id=item.source_id, annotations=rows))
        return outputs
