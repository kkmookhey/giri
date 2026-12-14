"""Render only masked blocks. The gate supplies all destination paths."""

import csv
import html
import io
import re
from dataclasses import dataclass, field
from itertools import groupby
from typing import Protocol

from .model import VERSION, Document, Reject


@dataclass(frozen=True)
class Artifact:
    name: str
    kind: str
    data: bytes = field(repr=False)


class Exporter(Protocol):
    def render(self, document: Document, file_id: str) -> tuple[Artifact, ...]: ...


def fence(value):
    marker = "~" * max([3, *[len(x) + 1 for x in re.findall("~+", value)]])
    return f"{marker}\n{value}\n{marker}"


def escaped(value):
    return (
        html.escape(value, quote=False)
        .replace("\\", "\\\\")
        .replace("|", r"\|")
        .replace("\n", "<br>")
    )


def pipe(rows):
    def row(values):
        return "| " + " | ".join(escaped(c) for c in values) + " |"

    return [row(rows[0]), row(["---"] * len(rows[0])), *(row(r) for r in rows[1:])]


class Markdown:
    def render(self, document, file_id):
        lines = [
            "---",
            f'file_id: "{file_id}"',
            f"source_type: {document.kind}",
            f"scrubber: {VERSION}",
            "synthetic: true",
            f"pipeline: {document.pipeline}",
            "---",
            "",
        ]
        extras = []
        for (table, kind, page), group in groupby(
            document.blocks, lambda b: (b.table, b.kind, b.source.page)
        ):
            blocks = list(group)
            if table:
                rows = [[b.text for b in row] for _, row in groupby(blocks, lambda b: b.source.row)]
                if len(rows) - 1 > 200:
                    name = f"table-{table}.csv"
                    if any(
                        c.lstrip().startswith(("=", "+", "-", "@")) for row in rows for c in row
                    ):
                        raise Reject("unsupported_type")
                    output = io.StringIO(newline="")
                    csv.writer(output, lineterminator="\n").writerows(rows)
                    extras.append(Artifact(name, "csv", output.getvalue().encode()))
                    lines.extend([f"[{len(rows) - 1} rows]({name})", ""])
                    rows = rows[:21]
                lines.extend(pipe(rows))
            elif document.kind == "txt":
                for b in blocks:
                    lines.extend("    " + line for line in b.text.split("\n"))
            elif kind == "heading":
                lines.extend("## " + escaped(b.text) for b in blocks)
            else:
                if page:
                    lines.extend([f"## Page {page}", ""])
                # Literal blocks keep untrusted links, HTML, and instructions inert.
                lines.append(fence("\n".join(b.text for b in blocks)))
            lines.append("")
        for index, ref in enumerate(document.images, 1):
            lines.extend([f"![Redacted image {index}]({ref.reference})", ""])
        return (Artifact(file_id + ".md", "markdown", "\n".join(lines).encode()), *extras)
