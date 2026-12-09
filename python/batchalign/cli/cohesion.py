"""Measure local lexical cohesion in CHAT transcripts."""

import typer

from .coref import ChatPaths, CorefEngine, InputList, Output, _run


def register(app: typer.Typer) -> None:
    @app.command()
    def cohesion(
        ctx: typer.Context,
        paths: ChatPaths = None,
        input_list: InputList = None,
        out: Output = None,
    ) -> None:
        """Mark repeated arguments and measure local lemma overlap with TAACO."""
        _run(ctx, paths, input_list, out, CorefEngine.taaco)
