"""GeMAPS and eGeMAPS functionals using the named openSMILE configuration."""

from __future__ import annotations

import math
from pathlib import Path

from .audio import read_mono

FEATURE_SETS = {"GeMAPSv01b": 62, "eGeMAPSv01b": 88, "eGeMAPSv02": 88}


def extract_gemaps(audio_file: str | Path, feature_set: str = "GeMAPSv01b") -> dict:
    """Return one recording-level feature row, preserving openSMILE names."""
    if feature_set not in FEATURE_SETS:
        raise ValueError(f"Unknown feature set {feature_set!r}; choose {', '.join(FEATURE_SETS)}")
    try:
        import opensmile
    except ImportError as error:
        raise ImportError("GeMAPS requires pip install 'batchalign[acoustics]'") from error
    samples, rate = read_mono(audio_file)
    if rate < 16000:
        raise ValueError("GeMAPS needs native audio at 16000 Hz or higher")
    if len(samples) < rate:
        raise ValueError("GeMAPS functionals need at least one second of audio")
    smile = opensmile.Smile(feature_set=getattr(opensmile.FeatureSet, feature_set),
                            feature_level=opensmile.FeatureLevel.Functionals,
                            sampling_rate=16000, resample=True, num_workers=1)
    table = smile.process_signal(samples.astype("float32"), rate)
    if len(table) != 1 or len(table.columns) != FEATURE_SETS[feature_set]:
        raise ValueError("Unexpected openSMILE functional output shape")
    features = {str(name): float(value) for name, value in table.iloc[0].items()}
    if not all(math.isfinite(value) for value in features.values()):
        raise ValueError("openSMILE returned undefined features")
    return dict(file=str(audio_file), feature_set=feature_set,
                feature_level="Functionals", opensmile_version=opensmile.__version__,
                source_sample_rate=rate, analysis_sample_rate=16000,
                duration_seconds=len(samples) / rate, features=features)
