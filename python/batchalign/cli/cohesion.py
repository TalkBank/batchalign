"""Measure local lexical cohesion in CHAT transcripts."""

import csv
from collections import defaultdict
from pathlib import Path

import typer

from .coref import ChatPaths, CorefEngine, CsvSummary, InputList, Output, _run


def write_summary(target: Path) -> None:
    """Average the emitted scores over all complete windows, including zeros."""
    from batchalign.backends.cohesion.taaco import _CATEGORIES

    totals: dict[str, float] = defaultdict(float)
    utterances = 0
    in_scores = False
    with target.open(encoding="utf-8") as chat:
        for line in chat:
            if line.startswith("*"):
                utterances += 1
            if not line.startswith("\t"):
                in_scores = line.startswith("%xcoh:")
            if in_scores:
                for field in line.removeprefix("%xcoh:").split():
                    key, _, value = field.partition("=")
                    totals[key] += float(value)

    with target.with_suffix(".cohesion.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(["window", "category", "windows", "mean_overlap", "fraction_with_match"])
        for width in (2, 3):
            count = max(0, utterances - width + 1)
            for category in _CATEGORIES:
                key = f"w{width}_{category}"
                writer.writerow([
                    width, category, count,
                    totals[key] / count if count else "",
                    totals[key + "_any"] / count if count else "",
                ])


def register(app: typer.Typer) -> None:
    @app.command()
    def cohesion(
        ctx: typer.Context,
        paths: ChatPaths = None,
        input_list: InputList = None,
        out: Output = None,
        csv_summary: CsvSummary = False,
    ) -> None:
        """Measure local lexical overlap with TAACO and write a CSV beside each CHAT file."""
        _run(ctx, paths, input_list, out, CorefEngine.taaco, csv_summary)
