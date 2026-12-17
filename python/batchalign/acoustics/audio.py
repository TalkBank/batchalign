"""Read native-rate audio without temporary files beside the recording."""

from __future__ import annotations

from pathlib import Path


def read_mono(path: str | Path):
    import numpy as np
    import soundfile as sf

    path = Path(path)
    if not path.is_file():
        raise ValueError(f"Audio file not found: {path}")
    try:
        samples, rate = sf.read(str(path), dtype="float64", always_2d=True)
    except (OSError, RuntimeError) as error:
        raise ValueError(f"Cannot read {path}: {error}") from error
    if not samples.size or not np.isfinite(samples).all():
        raise ValueError(f"Empty or non-finite audio: {path}")
    mono = samples.mean(axis=1)
    if not np.any(mono):
        raise ValueError(f"Silent audio after channel averaging: {path}")
    return mono, rate
