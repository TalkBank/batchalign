"""Acoustic regressions using generated audio and the real analysis libraries."""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from batchalign.acoustics.avqi import analyze_avqi
from batchalign.acoustics.audio import read_mono
from batchalign.acoustics.gemaps import extract_gemaps


def _has(name):
    return importlib.util.find_spec(name) is not None


@unittest.skipUnless(all(_has(n) for n in ("numpy", "soundfile", "parselmouth", "opensmile")),
                     "requires batchalign[acoustics]")
class TestAcoustics(unittest.TestCase):
    def setUp(self):
        import numpy as np
        import soundfile as sf

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.cs = self.root / "voice.cs.wav"
        self.sv = self.root / "voice.sv.wav"
        self.rate = 44100
        t = np.arange(self.rate * 4) / self.rate
        phase = 2 * np.pi * (145 * t + 0.6 * np.sin(2 * np.pi * 5 * t))
        base = sum(np.sin(k * phase) / k ** 1.8 for k in range(1, 25))
        self.vowel = 0.15 * base + 0.001 * np.random.default_rng(7).normal(size=len(t))
        self.speech = self.vowel * (0.6 + 0.4 * np.cos(2 * np.pi * 2 * t))
        sf.write(self.cs, self.speech, self.rate, subtype="FLOAT")
        sf.write(self.sv, self.vowel, self.rate, subtype="FLOAT")

    def write(self, name, samples, rate):
        import soundfile as sf

        path = self.root / name
        sf.write(path, samples, rate, subtype="FLOAT")
        return path

    def test_avqi_reference_numeric_result(self):
        # Generated FLOAT WAV pair, seed 7, Parselmouth 0.4.6 / Praat 6.1.38.
        # Compared with Parts 0-2 of the original Praat numeric script,
        # reproduced at felixbur/nkululeko, nkululeko/avqi.py,
        # commit 28cc11ac1f924f591439e16a1ac3f4d4feab2be0.
        result = analyze_avqi(self.cs, self.sv)
        expected = {
            "avqi": 0.14300022910264093,
            "cpps": 15.660718765105969,
            "hnr": 24.786,
            "shimmer_local": 1.4505228940369819,
            "shimmer_local_db": 0.19746328301973093,
            "slope": -35.79537630232101,
            "tilt": -10.28009670666516,
        }
        for key, value in expected.items():
            with self.subTest(metric=key):
                self.assertAlmostEqual(result[key], value, delta=1e-5)
        self.assertEqual(result["vowel_seconds"], 3)
        self.assertAlmostEqual(result["voiced_speech_seconds"], 2.340997732426304)
        self.assertGreater(abs(result["tilt"] - result["slope"] - 5.5), 1)

    def test_same_input_rejected(self):
        with self.assertRaisesRegex(ValueError, "separate recordings"):
            analyze_avqi(self.cs, self.cs)

    def test_short_vowel_rejected(self):
        short = self.write("short.wav", self.vowel[:self.rate * 2], self.rate)
        with self.assertRaisesRegex(ValueError, "3 seconds"):
            analyze_avqi(self.cs, short)

    def test_mismatched_rates_rejected(self):
        other = self.write("other.wav", self.vowel, 48000)
        with self.assertRaisesRegex(ValueError, "same sample rate"):
            analyze_avqi(self.cs, other)

    def test_low_rates_rejected_without_resampling(self):
        cs = self.write("low.cs.wav", self.speech, 16000)
        sv = self.write("low.sv.wav", self.vowel, 16000)
        with self.assertRaisesRegex(ValueError, "44100"):
            analyze_avqi(cs, sv)

    def test_silent_audio_rejected(self):
        import numpy as np

        silent = self.write("silent.wav", np.zeros(self.rate * 4), self.rate)
        with self.assertRaisesRegex(ValueError, "Silent"):
            analyze_avqi(silent, self.sv)

    def test_nonfinite_audio_rejected(self):
        import numpy as np

        samples = self.vowel.copy()
        samples[100] = np.nan
        bad = self.write("bad.wav", samples, self.rate)
        with self.assertRaisesRegex(ValueError, "non-finite"):
            analyze_avqi(bad, self.sv)

    def test_missing_audio_rejected(self):
        with self.assertRaisesRegex(ValueError, "not found"):
            analyze_avqi(self.root / "missing.wav", self.sv)

    def test_audio_downmix_leaves_sources_unchanged(self):
        import numpy as np

        stereo = self.write("stereo.wav", np.column_stack((self.vowel, self.vowel / 2)), self.rate)
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        mono, rate = read_mono(stereo)
        np.testing.assert_allclose(mono, self.vowel * 0.75, atol=1e-7)
        self.assertEqual(rate, self.rate)
        after = {p.name: p.read_bytes() for p in self.root.iterdir()}
        self.assertEqual(before, after)

    def test_gemaps_named_feature_sets_match_opensmile(self):
        import numpy as np
        import opensmile

        samples, rate = read_mono(self.cs)
        for name, count in [("GeMAPSv01b", 62), ("eGeMAPSv01b", 88), ("eGeMAPSv02", 88)]:
            with self.subTest(feature_set=name):
                result = extract_gemaps(self.cs, name)
                reference = opensmile.Smile(
                    feature_set=getattr(opensmile.FeatureSet, name),
                    feature_level=opensmile.FeatureLevel.Functionals,
                    sampling_rate=16000, resample=True, num_workers=1,
                ).process_signal(samples.astype("float32"), rate)
                self.assertEqual(len(result["features"]), count)
                self.assertEqual(list(result["features"]), list(reference.columns))
                np.testing.assert_allclose(list(result["features"].values()), reference.iloc[0], rtol=1e-6)

    def test_invalid_feature_set_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown feature set"):
            extract_gemaps(self.cs, "typo")

    def test_low_rate_gemaps_rejected(self):
        low = self.write("low.wav", self.speech, 8000)
        with self.assertRaisesRegex(ValueError, "16000"):
            extract_gemaps(low)

    def test_short_gemaps_rejected(self):
        short = self.write("short.wav", self.speech[:100], self.rate)
        with self.assertRaisesRegex(ValueError, "one second"):
            extract_gemaps(short)


class TestAcousticsCorpus(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def touch(self, path):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch()
        return p

    def test_recursive_pairs_preserve_missing_inputs(self):
        from batchalign.cli.acoustics import _avqi_pairs

        cs = self.touch("a/one.cs.wav")
        sv = self.touch("a/one.sv.wav")
        missing_vowel = self.touch("b/two.cs.wav")
        orphan_vowel = self.touch("c/three.sv.wav")
        self.touch("ignore.wav")
        pairs = _avqi_pairs(self.root, None)
        self.assertEqual(set(pairs), {
            (cs, sv),
            (missing_vowel, self.root / "b/two.sv.wav"),
            (self.root / "c/three.cs.wav", orphan_vowel),
        })

    def test_duplicate_paths_export_once(self):
        from batchalign.cli.acoustics import _audio_files

        path = self.touch("one.wav")
        self.assertEqual(_audio_files([path, self.root, path]), [path])

    def test_existing_output_preserved(self):
        import typer
        from batchalign.cli.acoustics import _check_output, _write_rows

        out = self.root / "exists.csv"
        out.write_text("original")
        with self.assertRaises(typer.BadParameter):
            _check_output(out)
        with self.assertRaises(typer.BadParameter):
            _write_rows(out, [{"status": "ok"}])
        self.assertEqual(out.read_text(), "original")

    def test_failures_have_no_fabricated_numeric_values(self):
        import typer
        from batchalign.cli.acoustics import _write_rows

        out = self.root / "results.csv"
        with self.assertRaises(typer.Exit) as raised:
            _write_rows(out, [
                {"file": "ok.wav", "status": "ok", "avqi": 1.2},
                {"file": "bad.wav", "status": "error", "error": "unreadable"},
            ])
        self.assertEqual(raised.exception.exit_code, 1)
        with out.open() as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[1]["avqi"], "")
        self.assertEqual(rows[1]["error"], "unreadable")

    def test_command_parsing_and_failure_continuation(self):
        import typer
        from typer.testing import CliRunner
        from batchalign.cli.acoustics import register

        app = typer.Typer()
        register(app)
        good = self.touch("a.wav")
        bad = self.touch("b.wav")
        out = self.root / "result.csv"

        def extract(path, feature_set):
            if path == bad:
                raise ValueError("bad recording")
            return {"file": str(path), "feature_set": feature_set, "features": {"feature": 2.0}}

        with patch("batchalign.acoustics.gemaps.extract_gemaps", side_effect=extract):
            result = CliRunner().invoke(app, ["gemaps", str(good), str(bad), "--out", str(out)])
        self.assertEqual(result.exit_code, 1, result.output)
        with out.open() as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([r["status"] for r in rows], ["ok", "error"])
        self.assertEqual(rows[1]["feature"], "")

    def test_explicit_avqi_pair_command(self):
        import typer
        from typer.testing import CliRunner
        from batchalign.cli.acoustics import register

        app = typer.Typer()
        register(app)
        cs = self.touch("speech.wav")
        sv = self.touch("vowel.wav")
        out = self.root / "avqi.csv"
        with patch("batchalign.acoustics.avqi.analyze_avqi", return_value={"avqi": 2.5}) as analyze:
            result = CliRunner().invoke(app, ["avqi", str(cs), str(sv), "--out", str(out)])
        self.assertEqual(result.exit_code, 0, result.output)
        analyze.assert_called_once_with(cs, sv)
        with out.open() as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["status"], "ok")
        self.assertEqual(rows[0]["avqi"], "2.5")


if __name__ == "__main__":
    unittest.main()
