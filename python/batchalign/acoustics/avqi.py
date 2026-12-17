"""AVQI 03.01 from paired connected speech and a sustained vowel.

Ports the numeric steps of Maryn and Corthals' Praat script, including
the 30 ms energy/zero-crossing gate. No estimated replacement metrics.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

from .audio import read_mono


def _voiced_speech(sound, call):
    rate = float(sound.sampling_frequency)
    grid = call(sound, "To TextGrid (silences)", 50, 0.003, -25, 0.1, 0.1,
                "silence", "sounding")
    intervals = call([sound, grid], "Extract intervals where", 1, False,
                     "does not contain", "silence")
    if not intervals:
        raise ValueError("Connected speech contains no sounding intervals")
    loud = call(intervals, "Concatenate")
    threshold = float(call(loud, "Get power in air")) * 0.3
    left = float(loud.xmin)
    end = float(loud.xmax)
    # The original script starts with a 1 ms silent buffer and excludes
    # the final 30 ms window. Retain both details for numeric parity.
    parts = [call("Create Sound", "onlyVoice", 0, 0.001, rate, "0")]
    while left + 0.03 < end - 0.03:
        part = call(loud, "Extract part", left, left + 0.03,
                    "Rectangular", 1.0, False)
        left += 0.03
        if float(call(part, "Get power in air")) <= threshold:
            continue
        first = float(call(part, "Get nearest zero crossing", 1, 0.0025))
        current = first
        probe = first + 1 / rate
        count = 0
        distance = float("nan")
        # Bound the searches so a malformed signal cannot stall a run.
        for _ in range(int(rate * 0.03) + 2):
            if not math.isfinite(current) or current >= 0.0275:
                break
            following = float(call(part, "Get nearest zero crossing", 1, probe))
            while math.isfinite(following) and following == current and probe <= 0.03:
                probe += 1 / rate
                following = float(call(part, "Get nearest zero crossing", 1, probe))
            distance = following - first
            count += 1
            current = following
            probe = following + 1 / rate
        crossing_rate = count / distance if distance > 0 else float("nan")
        if math.isfinite(crossing_rate) and crossing_rate < 3000:
            parts.append(part)
    if len(parts) == 1:
        raise ValueError("Connected speech contains no usable voiced segments")
    return call(parts, "Concatenate")


def analyze_avqi(cs_file: str | Path, sv_file: str | Path) -> dict:
    """Return the score, six components, input labels, and analysis versions.

    Both files must share a native sample rate of at least 44.1 kHz.
    The vowel must contain at least three seconds; its last three are used.
    The caller must select appropriate language-specific speech material.
    """
    try:
        import parselmouth
        from parselmouth.praat import call
    except ImportError as error:
        raise ImportError("AVQI requires pip install 'batchalign[acoustics]'") from error

    if Path(cs_file).resolve() == Path(sv_file).resolve():
        raise ValueError("Connected speech and sustained vowel must be separate recordings")
    cs, cs_rate = read_mono(cs_file)
    sv, sv_rate = read_mono(sv_file)
    if cs_rate != sv_rate:
        raise ValueError("AVQI recordings must have the same sample rate")
    if cs_rate < 44100:
        raise ValueError("AVQI needs native audio at 44100 Hz or higher; do not upsample")
    if len(sv) < 3 * sv_rate:
        raise ValueError("AVQI needs at least 3 seconds of sustained vowel")
    cs_sound = parselmouth.Sound(cs, sampling_frequency=cs_rate)
    sv_sound = parselmouth.Sound(sv, sampling_frequency=sv_rate)
    cs_filtered = call(cs_sound, "Filter (stop Hann band)", 0, 34, 0.1)
    sv_filtered = call(sv_sound, "Filter (stop Hann band)", 0, 34, 0.1)
    voiced = _voiced_speech(cs_filtered, call)
    vowel = call(sv_filtered, "Extract part", sv_filtered.xmax - 3,
                 sv_filtered.xmax, "Rectangular", 1.0, False)
    combined = call([voiced, vowel], "Concatenate")
    cepstrum = call(combined, "To PowerCepstrogram", 60, 0.002, 5000, 50)
    cpps = call(cepstrum, "Get CPPS", False, 0.01, 0.001, 60, 330, 0.05,
                "Parabolic", 0.001, 0, "Straight", "Robust")
    ltas = call(combined, "To Ltas", 1)
    slope = call(ltas, "Get slope", 0, 1000, 1000, 10000, "energy")
    # Compute trend line creates a NEW Ltas; it does not mutate the input.
    trend = call(ltas, "Compute trend line", 1, 10000)
    tilt = call(trend, "Get slope", 0, 1000, 1000, 10000, "energy")
    pulses = call(combined, "To PointProcess (periodic, cc)", 50, 400)
    shimmer = call([combined, pulses], "Get shimmer (local)",
                   0, 0, 0.0001, 0.02, 1.3, 1.6) * 100
    shimmer_db = call([combined, pulses], "Get shimmer (local_dB)",
                      0, 0, 0.0001, 0.02, 1.3, 1.6)
    pitch = call(combined, "To Pitch (cc)", 0, 75, 15, False,
                 0.03, 0.45, 0.01, 0.35, 0.14, 600)
    pulses2 = call([combined, pitch], "To PointProcess (cc)")
    report = call([combined, pitch, pulses2], "Voice report",
                  0, 0, 75, 600, 1.3, 1.6, 0.03, 0.45)
    match = re.search(r"Mean harmonics-to-noise ratio:\s*([-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?)", report)
    if match is None:
        raise ValueError("Praat could not measure harmonics-to-noise ratio")
    hnr = float(match.group(1))
    metrics = dict(cpps=float(cpps), hnr=hnr, shimmer_local=float(shimmer),
                   shimmer_local_db=float(shimmer_db), slope=float(slope), tilt=float(tilt))
    if not all(math.isfinite(value) for value in metrics.values()):
        raise ValueError("Praat returned an undefined AVQI component")
    score = (4.152 - 0.177 * cpps - 0.006 * hnr - 0.037 * shimmer
             + 0.941 * shimmer_db + 0.01 * slope + 0.093 * tilt) * 2.8902
    return dict(avqi=float(score), **metrics, avqi_version="03.01",
                praat_version=parselmouth.PRAAT_VERSION,
                parselmouth_version=parselmouth.__version__,
                sample_rate=cs_rate, voiced_speech_seconds=voiced.duration,
                vowel_seconds=vowel.duration, cs_file=str(cs_file), sv_file=str(sv_file))
