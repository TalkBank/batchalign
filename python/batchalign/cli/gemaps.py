"""Per-utterance eGeMAPSv02 functionals on a selected CHAT speaker tier."""

from __future__ import annotations

import csv
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import NamedTuple

import typer

from ._common import CHAT_EXTENSIONS, collect_chat_inputs, resolve_inputs
from ._options import MediaOption, cli_options


class Segment(NamedTuple):
    number: int
    speaker: str
    start_ms: int
    end_ms: int
    text: str


def _segments(path: Path, tier: str) -> list[Segment]:
    from batchalign.chat import CHATFile

    hint = f'Run batchalign align "{path}" first.'
    try:
        with path.open(encoding="utf-8-sig") as stream:
            chat = CHATFile.read(stream)
    except ValueError as exc:
        # A linked @Media header without any bullets fails CHAT validation
        # before we can inspect the selected speaker.
        if "E544" in str(exc):
            raise typer.BadParameter(f"{path.name}: no utterance-level timing. {hint}") from exc
        raise
    segments = []
    for number, utterance in enumerate(chat.utterances, start=1):
        code = utterance.speaker.code
        if code.casefold() != tier.casefold():
            continue
        timing = utterance.timing
        if timing is None or timing[1] <= timing[0]:
            raise typer.BadParameter(
                f"{path.name}: *{code} utterance {number} needs utterance-level timing. {hint}"
            )
        segments.append(Segment(number, code, *timing, utterance.text))
    if not segments:
        raise typer.BadParameter(f"{path.name}: no utterances on speaker tier *{tier}.")
    return segments


def _export(source: Path, tier: str, media: Path | None, out: Path | None) -> tuple[Path, int]:
    import numpy as np

    from batchalign._core import prepare_audio
    from batchalign.inputs import media_from_path

    if source.is_file() and source.suffix.lower() not in CHAT_EXTENSIONS:
        raise typer.BadParameter("Expected a CHAT transcript (.cha or .chat) or a directory.")
    selection = resolve_inputs([source], None, CHAT_EXTENSIONS)
    if not selection.paths:
        raise typer.BadParameter(f"No CHAT files found in {source}")
    # Validate the entire selection before opening media or starting openSMILE.
    segments = [_segments(path, tier) for path in selection.paths]
    inputs, _ = collect_chat_inputs(selection, media=media or selection.root)
    name = f"{source.absolute().stem}.{segments[0][0].speaker}.egemaps.csv"
    target = out or (source if source.is_dir() else source.parent)
    if target.suffix.lower() != ".csv" or target.is_dir():
        target = target / name

    try:
        import opensmile
    except ImportError as exc:
        raise typer.BadParameter("Install openSMILE with pip install 'batchalign[gemaps]'") from exc

    smile = opensmile.Smile(
        feature_set=opensmile.FeatureSet.eGeMAPSv02,
        feature_level=opensmile.FeatureLevel.Functionals,
        sampling_rate=16000, resample=True, num_workers=1,
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    count = 0
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=target.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            writer = csv.writer(stream)
            writer.writerow([
                "file", "speaker", "utterance", "start_ms", "end_ms", "text",
                *smile.feature_names,
            ])
            for item, lines in zip(inputs, segments, strict=True):
                audio = prepare_audio(media_from_path(item.media))
                samples = np.frombuffer(audio.pcm_f32le, dtype="<f4")
                rate = audio.sample_rate
                path = Path(item.path).relative_to(selection.root)
                for segment in lines:
                    left = round(segment.start_ms * rate / 1000)
                    right = round(segment.end_ms * rate / 1000)
                    if right > len(samples) or left >= right:
                        raise typer.BadParameter(
                            f"{path}: utterance {segment.number} "
                            f"({segment.start_ms}–{segment.end_ms} ms) is outside "
                            f"the recording. Check the media and run batchalign align."
                        )
                    frame = smile.process_signal(samples[left:right], rate)
                    if len(frame) != 1 or list(frame.columns) != smile.feature_names:
                        raise ValueError(f"{path}: unexpected eGeMAPS output for utterance {segment.number}")
                    writer.writerow([
                        str(path), segment.speaker, segment.number, segment.start_ms,
                        segment.end_ms, segment.text, *frame.iloc[0],
                    ])
                    count += 1
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target, count


def register(app: typer.Typer) -> None:
    @app.command()
    def gemaps(
        ctx: typer.Context,
        tier: str = typer.Argument(..., help="CHAT speaker code, e.g. PAR or *PAR:."),
        source: Path = typer.Argument(..., exists=True, help="Timed CHAT file or directory."),
        media: MediaOption = None,
        out: Path | None = typer.Option(None, "--out", "-o", help="CSV file or output directory."),
    ) -> None:
        """Write 88 openSMILE eGeMAPSv02 functionals per timed utterance for one speaker."""
        tier = tier.strip().removeprefix("*").removesuffix(":")
        if not tier:
            raise typer.BadParameter("Provide a speaker code such as PAR.")
        try:
            target, count = _export(source, tier, media, out)
        except (ValueError, OSError, RuntimeError) as exc:
            raise typer.BadParameter(str(exc)) from exc
        if not cli_options(ctx).quiet:
            typer.echo(f"Wrote {count} utterances to {target}")
