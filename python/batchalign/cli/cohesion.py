"""Measure local lexical cohesion in CHAT transcripts."""

import csv
from collections import defaultdict
from pathlib import Path

import typer

from ._discourse import ChatPaths, InputList, Output, run_analysis


def write_summary(target: Path, rows: list[dict]) -> None:
    """Pool exact counts, including denominators for matches omitted from CHAT."""
    from batchalign.backends.cohesion.taaco import _CATEGORIES, _SYNONYMS

    groups: dict[tuple[int, str], list[dict]] = defaultdict(list)
    concepts: dict[str, None] = {}
    utterances = 0
    for row in rows:
        if row["markers"]:
            utterances += 1
        concepts.update(dict.fromkeys(row["concepts"]))
        for score in row["scores"]:
            groups[score["window"], score["category"]].append(score)

    with target.with_suffix(".cohesion.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow([
            "window", "category", "windows", "mean_overlap", "fraction_with_match",
            "overlap", "overlap_div_seg", "matched", "total", "matched_lemmas", "concepts",
        ])
        for width in (2, 3):
            count = max(0, utterances - width + 1)
            for category in _CATEGORIES + (_SYNONYMS if width == 2 else ()):
                scores = groups[width, category]
                matched = sum(s["matched"] for s in scores)
                total = sum(s["total"] for s in scores)
                hits = sum(s["matched"] > 0 for s in scores)
                ratios = sum(s["matched"] / s["total"] for s in scores if s["total"])
                lemmas = sorted({word for s in scores for word in s["matched_lemmas"]})
                writer.writerow([
                    width, category, count,
                    ratios / count if count else 0.0,
                    hits / count if count else 0.0,
                    matched / total if total else 0.0,
                    matched / count if count else 0.0,
                    matched, total, ", ".join(lemmas),
                    ", ".join(concepts) if category == "content" else "",
                ])


def register(app: typer.Typer) -> None:
    @app.command()
    def cohesion(
        ctx: typer.Context,
        paths: ChatPaths = None,
        input_list: InputList = None,
        out: Output = None,
        # Compatibility with 0.10.15. Cohesion always writes a CSV.
        csv_summary: bool = typer.Option(False, "--csv", hidden=True),
    ) -> None:
        """Measure local lexical overlap with TAACO and write a CSV beside each CHAT file."""
        import batchalign as ba

        run_analysis(
            ctx, paths, input_list, out, command="cohesion", engine="taaco",
            make_pipeline=lambda workers: ba.recipes.cohesion(
                cohesion_backend=ba.TaacoBackend(), workers=workers,
            ),
            summary=write_summary,
        )
