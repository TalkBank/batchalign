"""Document boundaries, lexical windows, and independent CHAT tiers."""

from types import SimpleNamespace

import pytest


def test_stanza_mentions_preserve_positions_and_speakers(monkeypatch):
    from batchalign._core.proto import CorefInput
    from batchalign.backends.coref import StanzaCorefBackend
    from batchalign.backends.morphosyntax import stanza

    def ref(start, end):
        return SimpleNamespace(chain=SimpleNamespace(index=3), is_start=start, is_end=end)

    def processor(data, *, processors):
        if processors == "tokenize":
            assert data == [["Mary", "Ann"], ["she"]]
            return SimpleNamespace(sentences=[
                SimpleNamespace(words=[SimpleNamespace(text=w) for w in sentence])
                for sentence in data
            ])
        assert processors == "coref"
        assert [s.speaker for s in data.sentences] == ["A", "B"]
        data.sentences[0].words[0].coref_chains = [ref(True, False)]
        data.sentences[0].words[1].coref_chains = [ref(False, True)]
        data.sentences[1].words[0].coref_chains = [ref(True, True)]
        return data

    monkeypatch.setattr(stanza, "_import_stanza_runtime", lambda: SimpleNamespace(__version__="test"))
    model = StanzaCorefBackend()
    monkeypatch.setattr(model, "_pipeline", lambda lang: processor if lang == "en" else None)
    first, second = model.call([
        CorefInput(source_id="one", language="eng", utterances=["Mary Ann", "", "she"], speakers=["A", "A", "B"]),
        CorefInput(source_id="two", utterances=[""]),
    ])
    assert first.annotations == ["(3, 3)", "", "(3)"]
    assert second.annotations == [""] and second.source_id == "two"


def test_taaco_local_windows_and_group_boundaries():
    from batchalign.backends.cohesion import taaco
    from batchalign.backends.cohesion.lexicons import Lexicons

    lexicons = Lexicons(set(), {"dog": ["hound", "dog"]}, {})
    sentences = [
        [("dog", "NNS"), ("dog", "NN")], [("the", "DT")],
        [("hound", "NN"), ("dog", "NN"), ("it", "PRP")], [], [("dog", "NN"), ("dog", "NN")],
        [("a", "DT")], [("the", "DT")], [("dog", "NN")], [("dog", "NN")],
    ]
    rows = taaco._overlap_rows([
        taaco._sentence_features([SimpleNamespace(text=w, lemma=w, xpos=t) for w, t in sent], lexicons)
        for sent in sentences
    ], lexicons)
    assert [r.model_dump()["markers"] for r in rows] == [
        [0, 0], [None], [None, 0, None], [], [0, 0], [None], [None], [1], [1],
    ]
    assert rows[0].concepts == ["dog"]
    assert rows[2].concepts == ["hound", "dog"]
    scores = {(s.window, s.category): s for s in rows[0].scores}
    assert (scores[2, "noun"].matched, scores[2, "noun"].total) == (0, 1)
    assert (scores[3, "noun"].matched, scores[3, "noun"].total) == (1, 1)
    assert scores[3, "noun"].matched_lemmas == ["dog"]
    assert (3, "noun_synonym") not in scores
    assert scores[3, "verb"].total == 0
    # Two distinct source lemmas match each of the two following dog tokens.
    syn = next(s for s in rows[2].scores if s.category == "noun_synonym")
    assert (syn.matched, syn.total, syn.matched_lemmas) == (4, 1, ["dog", "hound"])
    assert rows[3].scores == rows[-1].scores == []
    assert {s.window for s in rows[-2].scores} == {2}


def test_taaco_pos_categories():
    from batchalign.backends.cohesion.lexicons import Lexicons
    from batchalign.backends.cohesion.taaco import _sentence_features

    def word(text, tag, upos="", dep=""):
        return SimpleNamespace(text=text, lemma=text, xpos=tag, upos=upos, deprel=dep)

    words = [
        word("This", "DT", dep="det"), word("dog", "NN"), word("be", "VBZ", "AUX"),
        word("not", "RB"), word("run", "VBG", "VERB"), word("quickly", "RB"),
        word("who", "WP"), word("it", "PRP"), word("that", "DT"), word(".", "."),
    ]
    features, args = _sentence_features(words, Lexicons({"quick"}, {}, {}))
    assert features["content"] == ["dog", "run", "quickly"]
    assert features["function"] == ["this", "be", "not", "who", "it", "that"]
    assert features["adverb"] == ["not", "quickly"]
    assert features["pronoun"] == ["it", "that"]
    assert features["argument"] == ["dog", "it"]
    assert features["verb"] == ["run"]
    assert "." not in features["all"] and len(args) == len(words)


@pytest.mark.parametrize("task", ["coref", "cohesion"])
def test_each_runner_replaces_only_its_own_tiers(tmp_path, task):
    import batchalign as ba
    from batchalign._core.proto import CorefOutput, CohesionOutput, CohesionRow
    from batchalign.inputs import chat_from_path

    class Annotations(ba.Coref):
        name = "test:coref"
        batch_policy = ba.BatchPolicy.one()

        def call(self, batch, **kwargs):
            return [CorefOutput(source_id=b.source_id, annotations=["", "(2)"]) for b in batch]

    class Scores(ba.Cohesion):
        name = "test:cohesion"
        batch_policy = ba.BatchPolicy.one()

        def call(self, batch, **kwargs):
            assert all(b.language == "eng" for b in batch)
            return [CohesionOutput(source_id=b.source_id, rows=[
                CohesionRow(markers=[None], scores=[dict(window=2, category="noun", matched=0, total=1)]),
                CohesionRow(markers=[0], scores=[
                    dict(window=2, category="noun", matched=1, total=2),
                    dict(window=2, category="verb", matched=0, total=1),
                    dict(window=2, category="adjective", matched=0, total=0),
                ]),
            ]) for b in batch]

    path = tmp_path / "sample.cha"
    path.write_text("@UTF8\n@Begin\n@Languages:\teng\n@Participants:\tCHI Target_Child\n"
                    "@ID:\teng|test|CHI|||||Target_Child|||\n"
                    "*CHI:\tdog .\n%xcor:\told\n%xolp:\told\n%xcoh:\told\n%com:\tkeep\n"
                    "*CHI:\tshe .\n@End\n")
    kwargs = dict(cache=ba.CacheSpec.bypass(), workers=1)
    pipe = (ba.recipes.coref(coref_backend=Annotations(), **kwargs) if task == "coref" else
            ba.recipes.cohesion(cohesion_backend=Scores(), **kwargs))
    for _ in range(2):
        result, = pipe.run([chat_from_path(path)])
        assert not result.is_failed, result.error
        result.write(str(path))
    text = path.read_text()
    assert "%com:\tkeep" in text
    assert all(text.count(tier) == 1 for tier in ("%xcor:", "%xolp:", "%xcoh:"))
    if task == "coref":
        assert "%xcor:\t(2)" in text and "%xolp:\told" in text and "%xcoh:\told" in text
    else:
        assert "%xcor:\told" in text and "%xolp:\t(0)" in text
        assert [line for line in text.splitlines() if line.startswith("%xcoh:")] == [
            "%xcoh:\tw2_noun=0.500 w2_noun_any=1"
        ]


def test_cohesion_summary_includes_zero_windows(tmp_path):
    import csv
    from batchalign.cli.cohesion import write_summary

    def row(concepts, matches):
        return dict(markers=[None] * len(concepts), concepts=concepts, scores=[
            dict(window=2, category="noun", matched=len(matches), total=len(concepts),
                 matched_lemmas=matches),
        ] if matches is not None else [])

    chat = tmp_path / "example.cha"
    write_summary(chat, [
        row(["dog", "cat", "fox"], ["dog"]), row(["dog"], []), row(["fish"], None),
    ])
    with chat.with_suffix(".cohesion.csv").open() as summary:
        rows = {(r["window"], r["category"]): r for r in csv.DictReader(summary)}
    noun = rows["2", "noun"]
    assert float(noun["overlap"]) == 1 / 4
    assert float(noun["overlap_div_seg"]) == float(noun["fraction_with_match"]) == 1 / 2
    assert float(noun["mean_overlap"]) == 1 / 6
    assert noun["matched_lemmas"] == "dog"
    assert rows["2", "content"]["concepts"] == "dog, cat, fox, fish"
    assert ("3", "noun_synonym") not in rows
    assert float(rows["3", "verb"]["overlap"]) == 0


@pytest.mark.parametrize("args", [
    ["cohesion"], ["cohesion", "--csv"], ["coref"], ["coref", "--engine", "ud"],
])
@pytest.mark.parametrize("in_place", [False, True])
def test_cli_summary_follows_chat_output(tmp_path, monkeypatch, args, in_place):
    import batchalign as ba
    from batchalign._core.proto import CohesionOutput, CohesionRow, CorefOutput
    from batchalign.cli import app
    from typer.testing import CliRunner

    class Scores(ba.Cohesion):
        name = "test:summary"
        batch_policy = ba.BatchPolicy.one()

        def call(self, batch, **kwargs):
            return [CohesionOutput(source_id=b.source_id, rows=[
                CohesionRow(markers=[None], scores=[]),
                CohesionRow(markers=[None], scores=[
                    dict(window=2, category="noun", matched=1, total=1),
                ]),
            ]) for b in batch]

    class Chains(ba.Coref):
        name = "test:chains"
        batch_policy = ba.BatchPolicy.one()

        def call(self, batch, **kwargs):
            return [CorefOutput(source_id=b.source_id, annotations=["(0)", "(0)"]) for b in batch]

    monkeypatch.setattr(ba, "TaacoBackend", Scores)
    monkeypatch.setattr(ba, "StanzaCorefBackend", Chains)
    source = tmp_path / "sample.cha"
    source.write_text("@UTF8\n@Begin\n@Languages:\teng\n@Participants:\tCHI Target_Child\n"
                      "@ID:\teng|test|CHI|||||Target_Child|||\n"
                      "*CHI:\tdog .\n*CHI:\tdog .\n@End\n")
    output = tmp_path if in_place else tmp_path / "out"
    options = [] if in_place else ["-o", str(output)]
    result = CliRunner().invoke(app, [*args, str(source), *options])
    assert result.exit_code == 0, result.output
    assert (output / source.name).exists()
    summary = output / "sample.cohesion.csv"
    if args[0] == "coref":
        assert not summary.exists()
    else:
        assert "2,noun,1,1.0,1.0" in summary.read_text()
    if not in_place:
        assert not source.with_suffix(".cohesion.csv").exists()


def test_coref_rejects_taaco():
    from batchalign.cli import app
    from typer.testing import CliRunner

    runner = CliRunner()
    help_result = runner.invoke(app, ["coref", "--help"])
    assert help_result.exit_code == 0
    assert "taaco" not in help_result.output.lower()
    result = runner.invoke(app, ["coref", "--engine", "taaco"])
    assert result.exit_code == 2
    assert "taaco" in result.output.lower()
