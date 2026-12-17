"""Speaker selection, utterance timing and openSMILE eGeMAPSv02 parity."""

import csv

import numpy as np
import pytest
from typer.testing import CliRunner

from batchalign.cli import app


def transcript(path, body, *, media="@Media:\tVoice, audio\n"):
    path.write_text(
        "@UTF8\n@Begin\n@Languages:\teng\n@Participants:\tPAR Participant, INV Investigator\n"
        "@ID:\teng|test|PAR|||||Participant|||\n@ID:\teng|test|INV|||||Investigator|||\n"
        + media + body + "@End\n", encoding="utf-8",
    )
    return path


def test_selected_utterances_match_opensmile(tmp_path):
    import opensmile
    import soundfile as sf

    source = transcript(
        tmp_path / "Story.cha",
        "*PAR:\tfirst . \x150_750\x15\n*INV:\tmiddle . \x15750_1750\x15\n"
        "*PAR:\tlast . \x151750_3000\x15\n",
    )
    original = source.read_bytes()
    rate = 24000
    t = np.arange(3 * rate) / rate
    samples = (0.25 * np.sin(2 * np.pi * (125 * t + 30 * t**2))).astype("float32")
    sf.write(tmp_path / "Voice.wav", samples, rate, subtype="FLOAT")
    result = CliRunner().invoke(app, ["GeMaps", "pAr", str(source)])
    assert result.exit_code == 0, result.output
    assert source.read_bytes() == original
    with (tmp_path / "Story.PAR.egemaps.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert [(r["file"], r["speaker"], r["utterance"], r["text"]) for r in rows] == [
        ("Story.cha", "PAR", "1", "first ."), ("Story.cha", "PAR", "3", "last ."),
    ]
    smile = opensmile.Smile(
        feature_set=opensmile.FeatureSet.eGeMAPSv02,
        feature_level=opensmile.FeatureLevel.Functionals,
        sampling_rate=16000, resample=True,
    )
    assert len(smile.feature_names) == 88
    for row, (start, end) in zip(rows, [(0, 750), (1750, 3000)], strict=True):
        assert (int(row["start_ms"]), int(row["end_ms"])) == (start, end)
        expected = smile.process_signal(samples[start * 24:end * 24], rate)
        np.testing.assert_allclose(
            [float(row[name]) for name in smile.feature_names], expected.iloc[0], rtol=1e-6,
        )


@pytest.mark.parametrize(("body", "media"), [
    ("*PAR:\tuntimed .\n", ""),
    ("*PAR:\tuntimed .\n", "@Media:\tVoice, audio\n"),
    ("*PAR:\ttimed . \x150_500\x15\n*PAR:\tuntimed .\n", "@Media:\tVoice, audio\n"),
    ("*PAR:\tuntimed .\n%wor:\tuntimed \x150_500\x15 .\n", "@Media:\tVoice, audio\n"),
])
def test_missing_timing_recommends_align_before_media_lookup(tmp_path, body, media):
    source = transcript(tmp_path / "Story.cha", body, media=media)
    out = tmp_path / "Keep.csv"
    out.write_text("original")
    result = CliRunner().invoke(app, ["GEMAPS", "*PAR:", str(source), "--OUT", str(out)])
    assert result.exit_code != 0
    assert "batchalign align" in result.output
    assert out.read_text() == "original"


def test_declared_tier_without_utterances_fails(tmp_path):
    source = transcript(tmp_path / "Story.cha", "*INV:\thello . \x150_500\x15\n")
    result = CliRunner().invoke(app, ["gemaps", "PAR", str(source)])
    assert result.exit_code != 0
    assert "no utterances on speaker tier *PAR" in result.output
    assert not list(tmp_path.glob("*.csv"))


def test_command_names_and_nested_commands_ignore_case():
    runner = CliRunner()
    for args in (["AlIgN"], ["CACHE", "PaTh"], ["DiArIzE"]):
        result = runner.invoke(app, [*args, "--HELP"])
        assert result.exit_code == 0, result.output


def test_directory_media_and_atomic_failure(tmp_path):
    import soundfile as sf

    source = tmp_path / "Chat"
    media = tmp_path / "Media"
    for folder in (source, media):
        (folder / "nested").mkdir(parents=True)
    for folder in (source, source / "nested"):
        transcript(folder / "Story.cha", "*PAR:\thi . \x150_500\x15\n*INV:\tother .\n")
        signal = 0.2 * np.sin(np.arange(16000) * (2 * np.pi * 140 / 16000))
        sf.write(media / folder.relative_to(source) / "Voice.wav", signal, 16000)
    out = tmp_path / "Combined.CSV"
    args = ["gEMAPs", "*par:", str(source), "--MeDia", str(media), "--OUT", str(out)]
    runner = CliRunner()
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    with out.open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2
    assert {r["file"] for r in rows} == {"Story.cha", str((source / "nested/Story.cha").relative_to(source))}
    original = out.read_bytes()
    transcript(source / "nested/Story.cha", "*PAR:\thi . \x150_2500\x15\n")
    result = runner.invoke(app, args)
    assert result.exit_code != 0
    assert "outside" in result.output and "batchalign align" in result.output
    assert out.read_bytes() == original
