"""Read the visible grid from bounded OOXML parts. No external resolution or calculation."""

import posixpath
import re
from datetime import datetime, timedelta

from ..model import MAX_ROWS, Block, Document, Reject, Relationship, Source
from ..rules import check_cards
from .office import local, members, xml

MAX_GRID = 2_000_000
MAX_COLUMNS = 2**14


def rich(node):
    return "".join(t.text or "" for t in node.findall(".//{*}t"))


def position(ref):
    match = re.fullmatch(r"([A-Z]{1,3})([1-9]\d*)", ref)
    if not match:
        raise Reject()
    column = 0
    for ch in match[1]:
        column = column * 26 + ord(ch) - 64
    if column > MAX_COLUMNS or int(match[2]) > MAX_ROWS:
        raise Reject("too_large")
    return int(match[2]), column


def value(cell, shared, formats, epoch):
    typ = cell.get("t", "n")
    if cell.find("{*}f") is not None:
        raise Reject("unsupported_type")
    raw = cell.findtext("{*}v", "")
    if typ == "inlineStr":
        return rich(cell)
    if typ == "s":
        if not raw.isdecimal():
            raise Reject()
        return shared[int(raw)]
    if typ == "b" and raw in {"0", "1"}:
        return "TRUE" if raw == "1" else "FALSE"
    if typ not in {"n", "d", "str"}:
        raise Reject()
    style = int(cell.get("s", "0"))
    if raw and typ == "n" and style in formats:
        stamp = epoch + timedelta(days=float(raw))
        return (
            stamp.date().isoformat()
            if not stamp.time().isoformat().strip("0:")
            else stamp.isoformat()
        )
    return raw


def grid(tree, shared, formats, epoch, table, part, visible):
    hidden = set()
    for col in tree.findall(".//{*}cols/{*}col"):
        if col.get("hidden") in ("true", "1") or col.get("width") == "0":
            first, last = int(col.get("min")), int(col.get("max"))
            if not 1 <= first <= last <= MAX_COLUMNS:
                raise Reject()
            hidden.update(range(first, last + 1))
    rows = []
    width = previous = 0
    for row in tree.findall(".//{*}sheetData/{*}row"):
        index = int(row.get("r", str(previous + 1)))
        if index <= previous or index > MAX_ROWS:
            raise Reject("too_large")
        previous = index
        values = {}
        for cell in row.findall("{*}c"):
            i, col = position(cell.attrib["r"])
            if i != index or col in values:
                raise Reject()
            text = value(cell, shared, formats, epoch)
            check_cards(text)
            values[col] = text
            width = max(width, col)
        if visible and row.get("hidden") not in ("true", "1") and row.get("ht") != "0":
            rows.append((index, values))
    if not visible or not rows:
        return []
    columns = [c for c in range(1, width + 1) if c not in hidden]
    if len(columns) * len(rows) > MAX_GRID:
        raise Reject("too_large")
    if tree.find("{*}mergeCells") is not None:
        raise Reject("unsupported_type")
    return [
        Block("cell", row.get(col, ""), Source(part, line=index, row=i, column=col), table)
        for i, (index, row) in enumerate(rows, 1)
        for col in columns
    ]


def spreadsheet(data):
    files = members(data)
    parts = {}
    for name, raw in files.items():
        if not name.endswith((".xml", ".rels")):
            raise Reject("ocr_low_confidence" if "/media/" in name else "unsupported_type")
        node = xml(raw)
        parts[name] = node
        for cell in node.iter():
            if cell.text:
                check_cards(cell.text)
            for attr in cell.attrib.values():
                check_cards(attr)
    book = parts["xl/workbook.xml"]
    date1904 = book.find("{*}workbookPr")
    epoch = (
        datetime(1904, 1, 1)
        if date1904 is not None and date1904.get("date1904") in ("true", "1")
        else datetime(1_8_99, 12, 30)
    )
    formats = set()
    if "xl/styles.xml" in parts:
        for i, style in enumerate(parts["xl/styles.xml"].findall(".//{*}cellXfs/{*}xf")):
            if int(style.get("numFmtId", 0)) in {14, 15, 16, 17, 22}:
                formats.add(i)
    shared = [
        rich(entry) for entry in parts.get("xl/sharedStrings.xml", ()) if local(entry) == "si"
    ]
    for text in shared:
        check_cards(text)
    links = {}
    for rel in parts["xl/_rels/workbook.xml.rels"]:
        if rel.get("TargetMode") == "External":
            raise Reject("unsupported_type")
        if rel.attrib["Type"].endswith("/worksheet"):
            target = posixpath.normpath(posixpath.join("xl", rel.attrib["Target"])).lstrip("/")
            if not target.startswith("xl/worksheets/") or rel.attrib["Id"] in links:
                raise Reject()
            links[rel.attrib["Id"]] = target
    blocks = []
    rels = []
    for i, sheet in enumerate(book.findall(".//{*}sheets/{*}sheet"), 1):
        reference = next(v for k, v in sheet.attrib.items() if k.endswith("}id"))
        part = links.pop(reference)
        visible = sheet.get("state", "visible") == "visible"
        rows = grid(parts[part], shared, formats, epoch, i, part, visible)
        if rows:
            rels.append(Relationship("xl/workbook.xml", part, "worksheet", reference))
            blocks.append(Block("heading", sheet.attrib["name"], Source(part)))
            blocks.extend(rows)
    if not blocks or links:
        raise Reject()
    return Document("xlsx", tuple(blocks), tuple(rels))
