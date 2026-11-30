"""Retokenized morphology must round-trip through the native CHAT writer."""

import pytest

from batchalign.backends.base import BatchPolicy, Morphosyntax
from batchalign.backends.morphosyntax.ud.tokenize import japanese_tokenizer_text, retokenize_chat_words


@pytest.mark.parametrize(("tokens", "source", "expected"), [
    (["ころ", "けど"], "ころ(けど)", ["ころけど"]),
    (["て", "い", "る"], "て(い)る", ["て", "いる"]),
    (["けれ", "ど"], "け(れ)ど", ["けれ", "ど"]),
    (["そこ", "け", "ど"], "そこ(けど)", ["そこけど"]),
])
def test_shortening_stays_with_spoken_text(tokens, source, expected):
    assert retokenize_chat_words(tokens, source, preserve_spaces=True) == expected


def test_japanese_retagging_uses_the_same_model_text_and_preserves_authored_spaces():
    assert japanese_tokenizer_text("使 おう と New York") == "使おうと New York"
    assert japanese_tokenizer_text("使おう と New York") == "使おうと New York"
    assert retokenize_chat_words(["使おう", "と"], "使 おう と", preserve_spaces=True) == ["使", "おう", "と"]


@pytest.mark.parametrize("retokenize", [False, True])
def test_retokenize_commits_only_lossless_splits(tmp_path, retokenize):
    from batchalign import recipes
    from batchalign._core import CacheSpec
    from batchalign._core.proto import (
        GraTerminator, MorphosyntaxOutput, MorphosyntaxToken, MorphosyntaxUnit,
    )
    from batchalign.inputs import chat_from_path

    class SplitBackend(Morphosyntax):
        name = "test-japanese-splits"
        batch_policy = BatchPolicy.one()

        def call(self, batch, **kwargs):
            outputs = []
            for item in batch:
                assert item.retokenize == retokenize
                noun = "はしご" if item.utterance_id == 3 else "ボール"
                if item.utterance_id == 3:
                    assert item.text == ("は(し)ごを" if retokenize else "はしごを")
                tokens = []
                for i, (surface, pos, head, relation) in enumerate(
                    [(noun, "noun", 0, "ROOT"), ("を", "adp", 1, "CASE")], start=1
                ):
                    unit = MorphosyntaxUnit(
                        pos=pos, lemma=surface, features=[], index=i, head=head, deprel=relation,
                    )
                    tokens.append(MorphosyntaxToken(text=surface, units=[unit]))
                outputs.append(MorphosyntaxOutput(
                    source_id=item.source_id, utterance_id=item.utterance_id, tokens=tokens,
                    terminator=GraTerminator(index=3, head=1, deprel="PUNCT"),
                ))
            return outputs

    backend = SplitBackend()
    backend.retokenize = retokenize
    source = tmp_path / "source.cha"
    source.write_text(
        "@UTF8\n@Begin\n@Languages:\tjpn\n@Participants:\tPAR Participant\n"
        "@ID:\tjpn|test|PAR|||||Participant|||\n@Media:\tsample, audio\n"
        "*PAR:\tボール [/] ボールを ? \x15100_800\x15\n%ort:\tbooru o ?\n"
        "*PAR:\tこれを .\n"
        "*PAR:\tボールを .\n%wor:\tボールを .\n"
        "*PAR:\tは(し)ごを .\n@End\n"
    )
    pipeline = recipes.morphotag(stanza_backend=backend, cache=CacheSpec.bypass())
    outcome, = pipeline.run([chat_from_path(source)])
    assert not outcome.is_failed, outcome.error
    output = tmp_path / "result.cha"
    outcome.write(str(output))
    text = output.read_text()
    assert "*PAR:\tこれを .\n*PAR:\tボールを .\n%wor:\tボールを .\n" in text
    if retokenize:
        assert "*PAR:\tボール [/] ボール を ? \x15100_800\x15\n%ort:\tbooru o ?\n" in text
        assert "%mor:\tnoun|ボール adp|を ?\n%gra:\t1|0|ROOT 2|1|CASE 3|1|PUNCT" in text
        assert "*PAR:\tは(し)ご を .\n" in text
        assert text.count("%mor:") == text.count("%gra:") == 2
    else:
        assert "*PAR:\tボール [/] ボールを ? " in text
        assert "*PAR:\tは(し)ごを .\n" in text
        assert "%mor:" not in text and "%gra:" not in text
