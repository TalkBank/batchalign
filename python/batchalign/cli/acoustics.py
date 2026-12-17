"""Recording-level AVQI and GeMAPS analyses, written to new CSV files."""

from __future__ import annotations

import csv
from enum import Enum
from pathlib import Path

import typer

AUDIO_EXTENSIONS = frozenset({".wav", ".flac", ".aif", ".aiff"})


class FeatureSet(str, Enum):
    gemaps = "GeMAPSv01b"
    egemaps_b = "eGeMAPSv01b"
    egemaps_2 = "eGeMAPSv02"


def _audio_files(paths: list[Path]) -> list[Path]:
    files: set[Path] = set()
    for path in paths:
        if path.is_dir():
            files.update(p.resolve() for p in path.rglob("*")
                         if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS)
        elif path.suffix.lower() in AUDIO_EXTENSIONS:
            files.add(path.resolve())
        else:
            raise typer.BadParameter(f"Unsupported audio file: {path}")
    if not files:
        raise typer.BadParameter("No WAV, FLAC, or AIFF recordings found")
    return sorted(files)


def _avqi_pairs(source: Path, vowel: Path | None) -> list[tuple[Path, Path]]:
    if vowel is not None:
        if source.is_dir() or vowel.is_dir():
            raise typer.BadParameter("Explicit CS and SV inputs must be files")
        return [(source.resolve(), vowel.resolve())]
    if not source.is_dir():
        raise typer.BadParameter("Provide both CS and SV files, or one folder of .cs/.sv pairs")
    files = _audio_files([source])
    pairs = []
    speech: set[Path] = set()
    vowels: set[Path] = set()
    for path in files:
        if path.stem.endswith(".cs"):
            sv = path.with_name(path.stem[:-3] + ".sv" + path.suffix)
            pairs.append((path, sv))
            speech.add(path)
        elif path.stem.endswith(".sv"):
            vowels.add(path)
    # Retain orphan vowels as failed pairs too, so missing inputs cannot
    # silently disappear from a corpus export.
    for sv in sorted(vowels):
        cs = sv.with_name(sv.stem[:-3] + ".cs" + sv.suffix)
        if cs not in speech:
            pairs.append((cs, sv))
    if not pairs:
        raise typer.BadParameter("No .cs.wav/.sv.wav (or FLAC/AIFF) pairs found")
    return pairs


def _check_output(out: Path) -> None:
    if out.exists() or out.is_symlink():
        raise typer.BadParameter(f"Output already exists: {out}; choose a new CSV path")
    if not out.parent.is_dir():
        raise typer.BadParameter(f"Output folder does not exist: {out.parent}")


def _write_rows(out: Path, rows: list[dict]) -> None:
    fields = list(dict.fromkeys(key for row in rows for key in row))
    try:
        with out.open("x", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    except OSError as error:
        raise typer.BadParameter(f"Cannot create output {out}: {error}") from error
    failures = sum(row["status"] == "error" for row in rows)
    typer.echo(f"Wrote {out}: {len(rows) - failures} succeeded, {failures} failed")
    if failures:
        raise typer.Exit(1)


def register(app: typer.Typer) -> None:
    @app.command()
    def avqi(
        source: Path = typer.Argument(..., exists=True, help="Connected speech file, or folder of .cs/.sv pairs."),
        vowel: Path | None = typer.Argument(None, exists=True, help="Sustained vowel file for a single pair."),
        out: Path = typer.Option(..., "--out", "-o", help="New output CSV file."),
    ) -> None:
        """Compute AVQI 03.01 from separate speech and sustained-vowel recordings."""
        from batchalign.acoustics.avqi import analyze_avqi

        _check_output(out)
        pairs = _avqi_pairs(source, vowel)
        rows = []
        for cs, sv in pairs:
            row = dict(cs_file=str(cs), sv_file=str(sv), status="ok", error="")
            try:
                row.update(analyze_avqi(cs, sv))
            except (ValueError, OSError, ImportError, RuntimeError) as error:
                row.update(status="error", error=str(error))
            rows.append(row)
        _write_rows(out, rows)

    @app.command()
    def gemaps(
        paths: list[Path] = typer.Argument(..., exists=True, help="Audio files or folders; folders are scanned recursively."),
        out: Path = typer.Option(..., "--out", "-o", help="New output CSV file."),
        feature_set: FeatureSet = typer.Option(FeatureSet.gemaps, "--feature-set"),
    ) -> None:
        """Extract GeMAPS or eGeMAPS functionals, one row per recording."""
        from batchalign.acoustics.gemaps import extract_gemaps

        _check_output(out)
        rows = []
        for path in _audio_files(paths):
            row = dict(file=str(path), feature_set=feature_set.value, status="ok", error="")
            try:
                result = extract_gemaps(path, feature_set.value)
                features = result.pop("features")
                row.update(result)
                row.update(features)
            except (ValueError, OSError, ImportError, RuntimeError) as error:
                row.update(status="error", error=str(error))
            rows.append(row)
        _write_rows(out, rows)
