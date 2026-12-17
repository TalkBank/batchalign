"""Offline regression against LCR-ADS-Lab/TAACO at ae5340c5 (TAACO 2.1.3)."""

import csv
from types import SimpleNamespace


def test_taaco_sentence_indices(tmp_path, monkeypatch):
    """Compare both CHAT and the CSV to runTAACO with the same model decisions.

    Reference input is the seven sentences below, one per line with final
    periods. Enable all word groups, overlapSentence, overlapAdjacent,
    overlapAdjacent2 and overlapSynonym. The first two and first three
    sentences run separately give the first line's w2 and w3 indices.
    """
    import batchalign as ba
    from batchalign.backends.cohesion import taaco
    from batchalign.backends.cohesion.lexicons import Lexicons
    from batchalign.backends.morphosyntax import stanza
    from batchalign.inputs import chat_from_path
    from batchalign.cli.cohesion import write_summary

    sentences = [
        "She bought a new car",
        "He purchased a new automobile",
        "She purchased a car",
        "She bought a book",
        "He bought a book",
        "They read the book",
        "They read another book",
    ]
    tags = {
        "She": "PRP", "He": "PRP", "They": "PRP", "a": "DT", "another": "DT", "the": "DT",
        "bought": "VBD", "purchased": "VBD", "read": "VBD", "new": "JJ",
    }
    lemmas = {"bought": "buy", "purchased": "purchase"}

    def annotate(lines):
        assert lines == [s.split() for s in sentences]
        return SimpleNamespace(sentences=[SimpleNamespace(words=[
            SimpleNamespace(text=w, lemma=lemmas.get(w, w.lower()), xpos=tags.get(w, "NN"),
                            upos="VERB" if tags.get(w) == "VBD" else "")
            for w in line
        ]) for line in lines])

    lexicons = Lexicons(
        set(), {n: ["car", "automobile"] for n in ("car", "automobile")},
        {v: ["buy", "purchase"] for v in ("buy", "purchase")},
    )
    monkeypatch.setattr(taaco, "load_lexicons", lambda: lexicons)
    monkeypatch.setattr(stanza, "_import_stanza_runtime", lambda: SimpleNamespace(__version__="test"))
    backend = ba.TaacoBackend()
    monkeypatch.setattr(taaco.TaacoBackend, "_pipeline", staticmethod(annotate))
    chat = tmp_path / "verbs.cha"
    chat.write_text(
        "@UTF8\n@Begin\n@Languages:\teng\n@Participants:\tCHI Target_Child\n"
        "@ID:\teng|test|CHI|||||Target_Child|||\n"
        + "".join(f"*CHI:\t{s} .\n%xcon:\told\n" for s in sentences) + "@End\n"
    )
    pipe = ba.recipes.cohesion(cohesion_backend=backend, cache=ba.CacheSpec.bypass(), workers=1)
    result, = pipe.run([chat_from_path(chat)])
    assert not result.is_failed, result.error
    rows = result.cohesion_rows
    result.write(str(chat))
    write_summary(chat, rows)
    text = chat.read_text()
    assert "old" not in text and text.count("%xcon:") == len(sentences)
    first = text.split("*CHI:")[1]
    assert "%xcon:\tbuy, new, car" in first
    assert "w2_content=0.333 w2_content_any=1 w2_content_count=1/3 w2_content_lemmas=new" in first
    assert "w3_content=0.667 w3_content_any=1 w3_content_count=2/3 w3_content_lemmas=car,new" in first
    assert "w2_verb_synonym_lemmas=buy" in first
    assert "%xcoh:" not in text.split("*CHI:")[-1]

    with chat.with_suffix(".cohesion.csv").open() as stream:
        summary = {(int(r["window"]), r["category"]): r for r in csv.DictReader(stream)}
    # TAACO adjacent_overlap, adjacent_overlap_div_seg, adjacent_overlap_binary
    # for w2 and then w3. Keep the fractions exact to catch CHAT rounding.
    expected = {
        "all": (1/2, 13/6, 1, 6/11, 12/5, 1),
        "content": (1/2, 7/6, 5/6, 1/2, 6/5, 4/5),
        "function": (1/2, 1, 5/6, 3/5, 6/5, 4/5),
        "noun": (1/2, 1/2, 1/2, 3/5, 3/5, 3/5),
        "verb": (1/2, 1/2, 1/2, 2/5, 2/5, 2/5),
        "adjective": (1/2, 1/6, 1/6, 1/2, 1/5, 1/5),
        "adverb": (0, 0, 0, 0, 0, 0),
        "pronoun": (1/3, 1/3, 1/3, 2/5, 2/5, 2/5),
        "argument": (5/12, 5/6, 2/3, 1/2, 1, 4/5),
    }
    assert len(summary) == 20
    for category, values in expected.items():
        actual = tuple(
            float(summary[width, category][key])
            for width in (2, 3)
            for key in ("overlap", "overlap_div_seg", "fraction_with_match")
        )
        assert actual == values, category
    for category in ("noun_synonym", "verb_synonym"):
        assert float(summary[2, category]["overlap_div_seg"]) == 5/6
    assert summary[2, "content"]["concepts"] == "buy, new, car, purchase, automobile, book, read"
    assert summary[3, "noun"]["matched_lemmas"] == "book, car"


def test_lexicon_download_and_offline_reuse(tmp_path, monkeypatch):
    from hashlib import sha256
    from io import BytesIO

    import pytest

    from batchalign.backends.cohesion import lexicons

    data = b"hound\tdog\thound\n"
    name = "wn_noun_2.txt"
    monkeypatch.setitem(lexicons._HASHES, name, sha256(data).hexdigest())
    monkeypatch.setattr(lexicons, "urlopen", lambda url, timeout: BytesIO(data))
    assert lexicons._read(tmp_path, name) == data.decode()
    monkeypatch.setattr(lexicons, "urlopen", lambda url, timeout: BytesIO(b"bad download"))
    assert lexicons._read(tmp_path, name) == data.decode()
    with pytest.raises(ValueError, match="checksum"):
        lexicons._read(tmp_path / "other", name)
    assert not (tmp_path / "other" / name).exists()
