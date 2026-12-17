"""Document-level coreference and lexical cohesion commands."""

from pathlib import Path
from typing import Annotated

import typer

from ._common import CHAT_EXTENSIONS, collect_chat_inputs, resolve_inputs, write_outcome
from ._options import cli_options
from .tui import Interface, Task


ChatPaths = Annotated[list[Path] | None, typer.Argument(exists=True, help="CHAT files or directories.")]
InputList = Annotated[Path | None, typer.Option("--input-list", "--file-list", "-i", exists=True, dir_okay=False)]
Output = Annotated[Path | None, typer.Option("--out", "-o", help="Output folder. Defaults to updating inputs in place.")]


def run_analysis(ctx, paths, input_list, out, *, command, engine, make_pipeline, summary=None):
    selection = resolve_inputs(paths, input_list, CHAT_EXTENSIONS)
    opts = cli_options(ctx)

    def write_result(result):
        # Writing consumes the outcome, so collect the exact counts first.
        rows = result.cohesion_rows if summary else None
        target = write_outcome(result, root, out)
        if summary:
            summary(target, rows)

    with Interface.open(
        command=command,
        params={"engine": engine},
        output=out,
        verbosity=opts.verbosity,
        plain=opts.plain,
        quiet=opts.quiet,
    ) as ui:
        pipe = make_pipeline(opts.parallel)
        inputs, root = collect_chat_inputs(selection)
        for inp in inputs:
            ui.push(Task.from_input(inp))
        list(ui.run_pipeline(pipe, inputs, on_outcome=write_result))
    raise typer.Exit(code=ui.exit_code)
