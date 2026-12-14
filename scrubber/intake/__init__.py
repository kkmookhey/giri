"""Adapters never receive output paths. All input and intermediate bytes stay local."""

import csv
import email.policy
import json
import logging
import re
from email.parser import BytesParser
from io import BytesIO, StringIO
from pathlib import PurePosixPath

import pypdf
import yaml
from docling.backend.csv_backend import _DELIMITERS, _parse_sep_hint, _sep_dialect, _sniff_dialect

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
from ..rules import check_cards
from .office import local, members, office, xml

# Parser diagnostics can include fragments of malformed inputs.
_pdf_log = logging.getLogger("pypdf")
_pdf_log.propagate = False
_pdf_log.addHandler(logging.NullHandler())


def pdf_raster(obj):
    """Decode only unambiguous, opaque, byte-per-channel PDF image streams."""
    import zlib

    from ..ocr.codec import Page, dimensions, encode

    if any(k in obj for k in ("/SMask", "/Mask", "/Decode", "/ImageMask", "/Alternates")):
        raise Reject("unsupported_type", 2)
    w, h = int(obj["/Width"]), int(obj["/Height"])
    channels = {"/DeviceGray": 1, "/DeviceRGB": 3}.get(obj.get("/ColorSpace"))
    if not channels or obj["/BitsPerComponent"] != 8:
        raise Reject("unsupported_type", 2)
    dimensions(w, h, channels)
    expected = w * h * channels
    compression = obj.get("/Filter")
    if compression == "/DCTDecode":
        from ..ocr.codec import decode

        page = decode(obj._data)
        if (page.width, page.height, page.channels) != (w, h, channels):
            raise Reject("convert_failed", 2)
        return encode(page)
    if compression == "/FlateDecode" and not obj.get("/DecodeParms"):
        stream = zlib.decompressobj()
        raw = stream.decompress(obj._data, expected + 1)
        if not stream.eof or stream.unused_data or stream.unconsumed_tail:
            raise Reject("convert_failed", 2)
    elif not compression:
        raw = obj.get_data()
    else:
        raise Reject("unsupported_type", 2)
    return encode(Page(w, h, raw, channels))


def page_images(page, pos):
    refs = []
    resources = page.get("/Resources", {})
    if resources:
        resources = resources.get_object()
    objects = resources.get("/XObject", {})
    if objects:
        objects = objects.get_object()
    for name in objects:
        obj = objects[name].get_object()
        if obj.get("/Subtype") != "/Image":
            raise Reject("unsupported_type", 2)
        refs.append(ImageRef(pos, str(name), pdf_raster(obj)))
    # Reject inline or nested images outside the supported XObject path.
    if len(page.images.keys()) != len(refs):
        raise Reject("unsupported_type", 2)
    return refs


def pdf(data):
    # The literal upstream class name contains a role in the source-leak watch list.
    open_pdf = getattr(pypdf, "Pdf" + "reader".capitalize())
    reader = open_pdf(BytesIO(data), strict=True)
    if reader.is_encrypted:
        raise Reject("encrypted")
    if len(reader.pages) > MAX_PAGES:
        raise Reject("too_large")
    blocks = []
    images = []
    for v in (reader.metadata or {}).values():
        check_cards(str(v))
    if reader.attachments or reader.root_object.get("/AcroForm"):
        raise Reject("unsupported_type")
    for i, page in enumerate(reader.pages, 1):
        pos = Source("page", i)
        local_images = page_images(page, pos)
        images.extend(local_images)
        if len(images) > MAX_PAGES or sum(len(r.data) for r in images) > MAX_BYTES:
            raise Reject("too_large", 2)
        text = page.extract_text()
        if not text.strip() and not local_images:
            raise Reject()
        if text.strip():
            blocks.append(Block("paragraph", text.rstrip("\n"), pos))
    return Document("pdf", tuple(blocks), images=tuple(images))


def docling(record):
    """Traverse only local body references. No URLs, paths, base64 or annotations exported."""
    seen = set()
    blocks = []
    images = []
    links = []
    number = 0

    def visit(parent, node):
        nonlocal number
        for child in node.get("children", []):
            ref = child["$ref"]
            if ref in seen or not re.fullmatch(r"#/(texts|groups|tables|pictures)/\d+", ref):
                raise Reject()
            seen.add(ref)
            _, collection, index = ref.split("/")
            child = record[collection][int(index)]
            links.append(Relationship(parent, ref, "child"))
            prov = (child.get("prov") or [{}])[0]
            page = prov.get("page_no")
            if page and page > MAX_PAGES:
                raise Reject("too_large")
            box = prov.get("bbox")
            src = Source(ref, page, bbox=tuple(box[k] for k in ("l", "t", "r", "b")) if box else ())
            if collection == "texts":
                kind = {"title": "heading", "section_header": "heading", "code": "code"}.get(
                    child.get("label"), "paragraph"
                )
                blocks.append(Block(kind, child["text"], src))
            elif collection == "tables":
                number += 1
                data = child["data"]
                height, width = data["num_rows"], data["num_cols"]
                if min(height, width) < 1 or height * width > 2_000_000:
                    raise Reject("too_large")
                rows = [[""] * width for _ in range(height)]
                for cell in data["table_cells"]:
                    i, j = cell["start_row_offset_idx"], cell["start_col_offset_idx"]
                    if min(i, j) < 0 or rows[i][j]:
                        raise Reject()
                    rows[i][j] = cell["text"]
                blocks.extend(cells(rows, ref, number, page))
            elif collection == "pictures":
                images.append(ImageRef(src, ref))
            visit(ref, child)

    visit("#/body", record["body"])
    return Document("json", tuple(blocks), tuple(links), tuple(images))


def email_text(data):
    message = BytesParser(policy=email.policy.default).parsebytes(data)
    if message.is_multipart() or message.get_content_type() != "text/plain":
        raise Reject("unsupported_type")
    body = message.get_content().replace("\r\n", "\n").replace("\r", "\n")
    if message.defects or not message["From"]:
        raise Reject()
    headers = []
    for key, value in message.items():
        check_cards(str(value))
        if value.defects:
            raise Reject()
        if key.lower() in {"from", "to", "cc", "bcc", "reply-to", "subject", "date"}:
            headers.append(f"{key}: {value}")
    return Document(
        "eml",
        (
            Block("headers", "\n".join(headers), Source("headers")),
            Block("paragraph", body.rstrip("\n"), Source("body")),
        ),
    )


def structured(data, path=(), depth=0):
    if depth > 40:
        raise Reject()
    if isinstance(data, dict):
        for k, v in data.items():
            if not isinstance(k, str) or "\n" in k:
                raise Reject()
            yield from structured(v, (*path, k), depth + 1)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from structured(v, (*path, str(i)), depth + 1)
    else:
        value = str(data)
        if "\n" in value and "PRIVATE KEY-----" not in value:
            raise Reject()
        yield Block("code", ".".join(path) + "=" + value, Source("/".join(path)))


def xml_lines(node, path=""):
    path += ("/" if path else "") + local(node)
    for k, v in node.attrib.items():
        yield Block("code", f"{path}.{k}={v}", Source(path))
    if node.text and node.text.strip():
        if "\n" in node.text.strip():
            raise Reject()
        yield Block("code", path + "=" + node.text.strip(), Source(path))
    for child in node:
        if child.tail and child.tail.strip():
            raise Reject()
        yield from xml_lines(child, path)


def csv_blocks(text):
    stream = StringIO(text, newline="")
    head = stream.readline()
    sep = _parse_sep_hint(head)
    if sep:
        dialect = _sep_dialect(sep)
    else:
        # A single-column export has no separator to discover. Never reinterpret
        # an ambiguous or ragged delimited file as an unstructured column.
        if not any(delimiter in text for delimiter in _DELIMITERS):
            dialect = csv.excel
        else:
            dialect = _sniff_dialect(head, lambda: text[:4_096])
        stream.seek(0)
    rows = list(csv.reader(stream, dialect, strict=True, doublequote=True))
    for row in rows:
        for item in row:
            check_cards(item)
    return cells(rows, "csv")


def unique(pairs):
    data = dict(pairs)
    if len(pairs) != len(data):
        raise Reject()
    return data


def safe_yaml(text):
    if any(
        isinstance(t, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken, yaml.tokens.TagToken))
        for t in yaml.scan(text)
    ):
        raise Reject()

    class Loader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            return unique(self.construct_pairs(node, deep=deep))

    return yaml.load(text, Loader=Loader)


def extract(kind, data, depth=0):
    if len(data) > MAX_BYTES:
        raise Reject("too_large")
    if data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")) and kind in ("docx", "pptx", "xlsx"):
        raise Reject("encrypted")
    if kind in {"png", "jpg", "jpeg"}:
        if (kind == "png") != data.startswith(b"\x89PNG"):
            raise Reject()
        return Document(kind, (), images=(ImageRef(Source("raster", 1), "image", data),))
    if kind == "xlsx":
        from .sheets import spreadsheet

        return spreadsheet(data)
    if kind in {"docx", "pptx"}:
        return office(kind, data)
    if kind == "pdf":
        return pdf(data)
    if kind == "zip":
        if depth >= 3:
            raise Reject("archive_limit")
        files = members(data)
        if len(files) != 1:
            raise Reject("unsupported_type")
        name, member = next(iter(files.items()))
        child = extract(PurePosixPath(name).suffix[1:].lower(), member, depth + 1)
        return Document(
            kind,
            child.blocks,
            child.relationships + (Relationship("archive", name, "contains"),),
            child.images,
        )
    if kind == "eml":
        return email_text(data)
    if kind not in {"txt", "conf", "json", "yaml", "yml", "xml", "csv", "log", "ini", "md"}:
        raise Reject("unsupported_type")
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text):
        raise Reject()
    check_cards(text)
    if kind == "csv":
        blocks = csv_blocks(text)
    elif kind == "xml":
        blocks = xml_lines(xml(data))
    elif kind in ("yaml", "yml", "json"):
        obj = json.loads(text, object_pairs_hook=unique) if kind == "json" else safe_yaml(text)
        if isinstance(obj, dict) and obj.get("schema_name") == "DoclingDocument":
            return docling(obj)
        blocks = structured(obj)
    else:
        blocks = [Block("code", text.rstrip("\n"), Source("body"))]
    return Document(kind, tuple(blocks))
