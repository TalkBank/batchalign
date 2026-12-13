"""Document-level coreference and lexical cohesion commands."""

from enum import Enum
from pathlib import Path
from typing import Annotated

import typer

from ._common import CHAT_EXTENSIONS, collect_chat_inputs, resolve_inputs, write_outcome
from ._options import cli_options
from .tui import Interface, Task


class CorefEngine(str, Enum):
    ud = "ud"
    taaco = "taaco"


ChatPaths = Annotated[list[Path] | None, typer.Argument(exists=True, help="CHAT files or directories.")]
InputList = Annotated[Path | None, typer.Option("--input-list", "--file-list", "-i", exists=True, dir_okay=False)]
Output = Annotated[Path | None, typer.Option("--out", "-o", help="Output folder. Defaults to updating inputs in place.")]


# Keep scripts written for 0.10.15 working. TAACO always emits the summary.
CsvSummary = Annotated[bool, typer.Option("--csv", hidden=True)]


def _run(ctx, paths, input_list, out, engine, csv_summary=False):
    import batchalign as ba

    selection = resolve_inputs(paths, input_list, CHAT_EXTENSIONS)
    opts = cli_options(ctx)
    lexical = engine is CorefEngine.taaco
    if csv_summary and not lexical:
        raise typer.BadParameter("--csv requires cohesion or coref --engine taaco")

    def write_result(result):
        target = write_outcome(result, root, out)
        if lexical:
            from .cohesion import write_summary

            write_summary(target)

    with Interface.open(
        command="cohesion" if lexical else "coref",
        params={"engine": engine.value},
        output=out,
        verbosity=opts.verbosity,
        plain=opts.plain,
        quiet=opts.quiet,
    ) as ui:
        if lexical:
            pipe = ba.recipes.cohesion(cohesion_backend=ba.TaacoBackend(), workers=opts.parallel)
        else:
            pipe = ba.recipes.coref(coref_backend=ba.StanzaCorefBackend(), workers=opts.parallel)
        inputs, root = collect_chat_inputs(selection)
        for inp in inputs:
            ui.push(Task.from_input(inp))
        list(ui.run_pipeline(pipe, inputs, on_outcome=write_result))
    raise typer.Exit(code=ui.exit_code)


def register(app: typer.Typer) -> None:
    @app.command()
    def coref(
        ctx: typer.Context,
        paths: ChatPaths = None,
        input_list: InputList = None,
        out: Output = None,
        csv_summary: CsvSummary = False,
        engine: CorefEngine = typer.Option(CorefEngine.ud, "--engine", case_sensitive=False),
    ) -> None:
        """Resolve entity mentions with Stanza. Select taaco for lexical cohesion and a CSV summary."""
        _run(ctx, paths, input_list, out, engine, csv_summary)
