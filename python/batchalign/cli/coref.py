"""Stanza document-level coreference."""

from enum import Enum

import typer

from ._discourse import ChatPaths, InputList, Output, run_analysis


class CorefEngine(str, Enum):
    ud = "ud"


def register(app: typer.Typer) -> None:
    @app.command()
    def coref(
        ctx: typer.Context,
        paths: ChatPaths = None,
        input_list: InputList = None,
        out: Output = None,
        engine: CorefEngine = typer.Option(CorefEngine.ud, "--engine", case_sensitive=False),
    ) -> None:
        """Resolve entity mentions across CHAT utterances with Stanza."""
        import batchalign as ba

        run_analysis(
            ctx, paths, input_list, out, command="coref", engine=engine.value,
            make_pipeline=lambda workers: ba.recipes.coref(
                coref_backend=ba.StanzaCorefBackend(), workers=workers,
            ),
        )
