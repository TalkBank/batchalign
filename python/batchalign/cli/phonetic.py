"""Acoustic phonetic transcription of timed CHAT into `%pho`."""

from __future__ import annotations

from pathlib import Path
from enum import Enum

import typer

from ._common import CHAT_EXTENSIONS, collect_chat_inputs, resolve_inputs, write_outcome
from ._options import MediaOption, cli_options, inference_device
from .tui import Interface, Task


class PhoneticEngine(str, Enum):
    phoneticxeus = "phoneticxeus"
    pasketti = "pasketti"


def register(app: typer.Typer) -> None:
    @app.command()
    def phonetic(
        ctx: typer.Context,
        paths: list[Path] | None = typer.Argument(
            None,
            exists=True,
            help="Timed CHAT files or directories with matching audio.",
        ),
        input_list: Path | None = typer.Option(
            None, "--input-list", "--file-list", "-i", exists=True, dir_okay=False
        ),
        media: MediaOption = None,
        out: Path | None = typer.Option(
            None, "--out", "-o", help="Output directory; defaults to writing in place."
        ),
        pronunciations: Path | None = typer.Option(
            None,
            "--pronunciations",
            exists=True,
            dir_okay=False,
            help="UTF-8 CSV overrides with header word,ipa and one word or CHAT unit "
            "per row. Example row: wug,wʌɡ. Overrides the generated pronunciation for that unit.",
        ),
        engine: PhoneticEngine = typer.Option(
            PhoneticEngine.phoneticxeus, "--engine", case_sensitive=False,
            help="Phonetic engine: phoneticxeus | pasketti (English child speech).",
        ),
        force_cpu: bool = typer.Option(False, "--force-cpu", help="Use CPU inference."),
        batch_size: int | None = typer.Option(
            None, "--batch-size", min=1,
            help="Audio windows per padded model batch (default: CPU 1, CUDA 2). "
            "Lower this to reduce memory use.",
        ),
    ) -> None:
        """Add a %pho tier with IPA for how main-line words were pronounced.

        Requires utterance timing bullets (run utr first if absent).
        On Phon-annotated utterances, keeps the hand transcription as %xpho
        for comparison. Use -o to keep the original files separate.
        PhoneticXeus shares approximately 20-second windows across utterances;
        Pasketti processes each English utterance separately.
        Reference IPA uses Piper Plus for supported CHAT languages and Epitran
        otherwise. Requires Python 3.11+; English needs no system G2P executable.

        Override example: --pronunciations pronunciations.csv

        CSV contents (header required):
        \b
        word,ipa
        wug,wʌɡ
        bonjour,bɔ̃ʒuʁ
        """
        import batchalign as ba
        from batchalign.backends.phonetic.utils.pronunciation import load_pronunciations

        selection = resolve_inputs(paths, input_list, CHAT_EXTENSIONS)
        opts = cli_options(ctx)
        overrides = None
        if pronunciations is not None:
            try:
                overrides = load_pronunciations(pronunciations)
            except (ValueError, OSError) as error:
                raise typer.BadParameter(
                    str(error), param_hint="--pronunciations"
                ) from error
        with Interface.open(
            command="phonetic",
            params={"engine": engine.value},
            output=out,
            verbosity=opts.verbosity,
            plain=opts.plain,
            quiet=opts.quiet,
        ) as ui:
            backend_type = (
                ba.PaskettiPhoneticBackend
                if engine is PhoneticEngine.pasketti else ba.PhoneticXeusBackend
            )
            backend = backend_type(
                device=inference_device(force_cpu=force_cpu, allow_mps=False),
                pronunciations=overrides,
                batch_size=batch_size,
            )
            pipeline = ba.recipes.phonetic(
                phonetic_backend=backend, workers=opts.parallel
            )
            inputs, root = collect_chat_inputs(selection, media=media)
            for item in inputs:
                ui.push(Task.from_input(item))
            list(
                ui.run_pipeline(
                    pipeline,
                    inputs,
                    on_outcome=lambda outcome: write_outcome(outcome, root, out),
                )
            )
        raise typer.Exit(code=ui.exit_code)
