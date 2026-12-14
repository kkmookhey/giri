"""Docling archive and grid primitives with strict OOXML text and media adapters."""

import re
from io import BytesIO
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from docling.backend.utils.archive_limits import (
    ArchiveLimitError,
    ArchiveLimits,
    check_archive_limits,
    read_member,
)
from docling.backend.utils.table_spans import table_width

from ..model import (
    MAX_BYTES,
    MAX_PAGES,
    Block,
    Document,
    ImageRef,
    Reject,
    Relationship,
    Source,
    cells,
)
from ..rules import PERSON, check_cards


def members(data):
    with ZipFile(BytesIO(data)) as z:
        try:
            if any(i.flag_bits & 1 for i in z.infolist()):
                raise Reject("encrypted")
            check_archive_limits(z, ArchiveLimits(MAX_BYTES, 1_000_000_000, 2_000))
            files = {}
            for info in z.infolist():
                name = info.filename
                path = PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts or "\\" in name or name in files:
                    raise Reject("archive_limit")
                if not info.is_dir():
                    check_cards(name)
                    files[name] = read_member(z, info, MAX_BYTES)
            return files
        except ArchiveLimitError:
            raise Reject("archive_limit") from None


def xml(data):
    if b"\x00" in data or re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", data, re.I):
        raise Reject()
    return ET.fromstring(data.decode("utf-8-sig"))


def local(node):
    return node.tag.rsplit("}", 1)[-1]


def content(node):
    if local(node) in {"del", "moveFrom", "comment", "instrText", "delText"}:
        return ""
    if local(node) == "r" and node.find(".//{*}vanish") is not None:
        return ""
    if local(node) == "t":
        return node.text or ""
    if local(node) in {"tab", "br", "cr"}:
        return " " if local(node) == "tab" else "\n"
    return "".join(content(child) for child in node)


def table(node):
    rows = []
    spans = []
    for row in node.findall("{*}tr"):
        fields = []
        sizes = []
        for cell in row.findall("{*}tc"):
            span = cell.find(".//{*}gridSpan")
            count = (
                int(next(iter(span.attrib.values())))
                if span is not None
                else int(cell.get("gridSpan", 1))
            )
            if not 1 <= count <= 1_000:
                raise Reject()
            sizes.append((count, 1))
            fields.append("\n".join(content(p) for p in cell.findall(".//{*}p")))
        rows.append(fields)
        spans.append(sizes)
    width = table_width(spans)
    if any(sum(n for n, _ in s) != width for s in spans):
        raise Reject()
    return [
        [value for value, (n, _) in zip(row, s, strict=True) for value in [value] + [""] * (n - 1)]
        for row, s in zip(rows, spans, strict=True)
    ]


def office(kind, data):
    files = members(data)
    rels = []
    images = []
    blocks = []
    for name, raw in files.items():
        if name.endswith((".xml", ".rels")):
            tree = xml(raw)
            # Include revision history, comments and author properties in card preflight.
            check_cards("".join(tree.itertext()))
            for element in tree.iter():
                for value in element.attrib.values():
                    check_cards(value)
            if name.endswith(".rels"):
                for e in tree:
                    kind_name = e.attrib["Type"].rsplit("/", 1)[-1]
                    rels.append(Relationship(name, e.attrib["Target"], kind_name, e.attrib["Id"]))
                    if kind_name == "image":
                        if e.get("TargetMode") == "External":
                            raise Reject("unsupported_type", 2)
        elif "/media/" in name:
            images.append(ImageRef(Source(name), name, raw))
        else:
            raise Reject("unsupported_type")
    import posixpath

    targets = {
        posixpath.normpath(
            posixpath.join(posixpath.dirname(posixpath.dirname(r.parent)), r.target)
        ).lstrip("/")
        for r in rels
        if r.kind == "image"
    }
    if not targets.issubset({ref.reference for ref in images}):
        raise Reject("unsupported_type", 2)
    if kind == "docx":
        parts = ["word/document.xml"]
    else:
        links = {
            r.reference: r.target
            for r in rels
            if r.kind == "slide" and r.parent == "ppt/_rels/presentation.xml.rels"
        }
        slides = xml(files["ppt/presentation.xml"]).findall(".//{*}sldId")
        parts = [
            "ppt/" + links[next(v for k, v in s.attrib.items() if k.endswith("}id"))]
            for s in slides
        ]
    if len(parts) > MAX_PAGES:
        raise Reject("too_large")
    number = 0

    def visit(node, part, page):
        nonlocal number
        tag = local(node)
        if tag in {"del", "moveFrom"}:
            return
        if tag == "tbl":
            number += 1
            blocks.extend(cells(table(node), part, number, page))
        elif tag == "p":
            text = content(node)
            style = node.find(".//{*}pStyle")
            heading = style is not None and any(
                "heading" in x.lower() for x in style.attrib.values()
            )
            if text:
                source = Source(part, page, len(blocks) + 1)
                # A wrapped attribution can cross OOXML paragraph boundaries.
                prior = blocks[-1] if blocks else None
                match = (
                    PERSON.fullmatch(prior.text) if prior and prior.source.part == part else None
                )
                if (
                    match
                    and len(match[1].split()) == 1
                    and re.fullmatch(r"[^\W\d_][\w.'’-]*", text)
                ):
                    blocks[-1] = Block(prior.kind, prior.text + "\n" + text, prior.source)
                    rels.append(
                        Relationship(part, str(source.line), "continuation", str(prior.source.line))
                    )
                else:
                    blocks.append(Block("heading" if heading else "paragraph", text, source))
        else:
            for child in node:
                visit(child, part, page)

    for i, part in enumerate(parts, 1):
        visit(xml(files[part]), part, i if kind == "pptx" else None)
    return Document(kind, tuple(blocks), tuple(rels), tuple(images))
