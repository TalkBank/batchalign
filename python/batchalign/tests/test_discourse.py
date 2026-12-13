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


def test_taaco_local_windows_and_group_boundaries(monkeypatch):
    from batchalign.backends.cohesion import taaco

    monkeypatch.setattr(taaco, "_synonyms", lambda lemma, pos: {"hound", "dog"} if lemma == "dog" else set())
    lemmatizer = SimpleNamespace(lemmatize=lambda word, pos: {"dogs": "dog"}.get(word, word))
    sentences = [
        [("dogs", "NNS"), ("dog", "NN")], [("the", "DT")],
        [("hound", "NN"), ("dog", "NN"), ("it", "PRP")], [], [], [("dog", "NN")],
        [("dogs", "NNS"), ("it", "PRP")],
    ]
    rows = taaco._overlap_rows([taaco._sentence_features(s, lemmatizer) for s in sentences])
    assert [r.model_dump()["markers"] for r in rows] == [[0, 0], [None], [None, 0, None], [], [], [1], [1, None]]
    scores = {(s.window, s.category): (s.matched, s.total) for s in rows[2].scores}
    assert scores[2, "noun"] == (0, 2)
    assert scores[3, "noun"] == (1, 2)
    assert scores[3, "noun_synonym"] == (2, 2)
    assert scores[3, "verb"] == (0, 0)
    assert rows[0].scores == []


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

    chat = tmp_path / "example.cha"
    chat.write_text("*A:\tdog .\n*B:\tdog cat .\n%xcoh:\tw2_noun=0.500\n"
                    "\tw2_noun_any=1\n*A:\tfish .\n")
    write_summary(chat)
    with chat.with_suffix(".cohesion.csv").open() as summary:
        rows = list(csv.reader(summary))
    assert ["2", "noun", "2", "0.25", "0.5"] in rows
    assert ["3", "noun", "1", "0.0", "0.0"] in rows


@pytest.mark.parametrize("args", [
    ["cohesion"], ["coref", "--engine", "taaco"], ["cohesion", "--csv"], ["coref"],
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
    if args == ["coref"]:
        assert not summary.exists()
    else:
        assert "2,noun,1,1.0,1.0" in summary.read_text()
    if not in_place:
        assert not source.with_suffix(".cohesion.csv").exists()
