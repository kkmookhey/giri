"""Small codecs for the exact synthetic fixture dialects. Never parse client files here."""

import csv
import io
import re
import zlib
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .raster import decode, png, read_text


def table_text(rows):
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def archive(entries):
    sink = io.BytesIO()
    with ZipFile(sink, "w") as z:
        for name, data in entries.items():
            info = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.create_system = 3
            z.writestr(info, data)
    return sink.getvalue()


BASE = "http://schemas.openxmlformats.org/"
REL = BASE + "officeDocument/2006/relationships"
W = BASE + "wordprocessingml/2006/main"
X = BASE + "spreadsheetml/2006/main"
P = BASE + "presentationml/2006/main"
A = BASE + "drawingml/2006/main"


def relations(items):
    body = "".join(
        f'<Relationship Id="rId{i}" Type="{REL}/{typ}" Target="{path}"/>'
        for i, (typ, path) in enumerate(items, 1)
    )
    return f'<Relationships xmlns="{BASE}package/2006/relationships">{body}</Relationships>'


def office(main, types, parts):
    def override(path, kind):
        return f'<Override PartName="/{path}" ContentType="application/vnd.openxmlformats-officedocument.{kind}+xml"/>'

    parts["_rels/.rels"] = relations([("officeDocument", main)])
    parts["[Content_Types].xml"] = (
        f'<Types xmlns="{BASE}package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(override(k, v) for k, v in types.items())
        + "</Types>"
    )
    return archive(parts)


def workbook(rows, hidden, comment):
    def sheet(lines, hide_column=False):
        def row(i, cells):
            nodes = "".join(
                f'<c r="{chr(65 + j)}{i}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
                for j, v in enumerate(cells)
            )
            return f'<row r="{i}">{nodes}</row>'

        cols = (
            f'<cols><col min="{len(lines[0])}" max="{len(lines[0])}" hidden="1"/></cols>'
            if hide_column
            else ""
        )
        body = "".join(row(i, line) for i, line in enumerate(lines, 1))
        return f'<worksheet xmlns="{X}">{cols}<sheetData>{body}</sheetData></worksheet>'

    main = "xl/workbook.xml"
    one, two = "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"
    return office(
        main,
        {
            main: "spreadsheetml.sheet.main",
            one: "spreadsheetml.worksheet",
            two: "spreadsheetml.worksheet",
            "xl/comments1.xml": "spreadsheetml.comments",
        },
        {
            main: f'<workbook xmlns="{X}" xmlns:r="{REL}"><sheets>'
            '<sheet name="Records" sheetId="1" r:id="rId1"/>'
            '<sheet name="History" sheetId="2" state="hidden" r:id="rId2"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": relations(
                [("worksheet", "worksheets/sheet1.xml"), ("worksheet", "worksheets/sheet2.xml")]
            ),
            one: sheet(rows, True),
            two: sheet([[hidden]]),
            "xl/worksheets/_rels/sheet1.xml.rels": relations([("comments", "../comments1.xml")]),
            "xl/comments1.xml": f'<comments xmlns="{X}"><authors><author>Automation</author></authors>'
            f'<commentList><comment ref="A1" authorId="0"><text><t>{escape(comment)}</t></text>'
            "</comment></commentList></comments>",
        },
    )


def document(lines, author, deleted, comment):
    body = "".join(f"<w:p><w:r><w:t>{escape(line)}</w:t></w:r></w:p>" for line in lines)
    main = "word/document.xml"
    return office(
        main,
        {main: "wordprocessingml.document.main", "word/comments.xml": "wordprocessingml.comments"},
        {
            main: f'<w:document xmlns:w="{W}"><w:body>{body}<w:p>'
            f'<w:del w:id="1" w:author="{author}"><w:r><w:delText>{escape(deleted)}</w:delText></w:r></w:del>'
            '<w:r><w:commentReference w:id="0"/></w:r></w:p></w:body></w:document>',
            "word/_rels/document.xml.rels": relations([("comments", "comments.xml")]),
            "word/comments.xml": f'<w:comments xmlns:w="{W}"><w:comment w:author="{author}" w:id="0">'
            f"<w:p><w:r><w:t>{escape(comment)}</w:t></w:r></w:p></w:comment></w:comments>",
        },
    )


def slides(lines):
    main = "ppt/presentation.xml"
    slide = "ppt/slides/slide1.xml"
    paras = "".join(f"<a:p><a:r><a:t>{escape(line)}</a:t></a:r></a:p>" for line in lines)
    return office(
        main,
        {main: "presentationml.presentation.main", slide: "presentationml.slide"},
        {
            main: f'<p:presentation xmlns:p="{P}" xmlns:r="{REL}">'
            '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
            '<p:sldSz cx="9144000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>',
            "ppt/_rels/presentation.xml.rels": relations([("slide", "slides/slide1.xml")]),
            slide: f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Evidence"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="457200" y="457200"/><a:ext cx="8000000" cy="5600000"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            f"<p:txBody><a:bodyPr/><a:lstStyle/>{paras}</p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        },
    )


def pdf(lines=(), image=None, pages=1):
    """One shared page stream. Scans have no searchable text layer."""
    if image:
        w, h, raw = decode(image)
        compressed = zlib.compress(raw)
        resource = (
            (
                f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
                f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
            ).encode()
            + compressed
            + b"\nendstream"
        )
        resources = "/XObject << /Raster 3 0 R >>"
        content = b"q 516 0 0 120 40 550 cm /Raster Do Q"
    else:
        resource = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"
        resources = "/Font << /F1 3 0 R >>"
        text = "BT /F1 10 Tf 40 730 Td 16 TL\n"
        for line in lines:
            safe = re.sub(r"([\\()])", r"\\\1", line)
            text += f"({safe}) Tj T*\n"
        content = (text + "ET").encode("ascii")
    kids = " ".join(f"{5 + i} 0 R" for i in range(pages))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {pages} /Kids [{kids}] >>".encode(),
        resource,
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream",
    ]
    objects.extend(
        [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << {resources} >> /Contents 4 0 R >>".encode()
        ]
        * pages
    )
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = ["0000000000 65535 f "]
    for i, obj in enumerate(objects, 1):
        offsets.append(f"{out.tell():010d} 00000 n ")
        out.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    size = len(offsets)
    out.write(
        (
            f"xref\n0 {size}\n"
            + "\n".join(offsets)
            + f"\ntrailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{out.tell()}\n%%EOF\n"
        ).encode()
    )
    return out.getvalue()


def inspect_fixture(name, data, depth=0):
    """Project generated bytes into the evaluator. Never consult the answer key."""
    ext = name.rsplit(".", 1)[-1]
    if ext == "png":
        return read_text(data), (data,)
    if ext == "pdf":
        if b"/Subtype /Image" in data:
            w, h = map(int, re.search(rb"/Width (\d+) /Height (\d+)", data).groups())
            if w * h > 2_000_000:
                raise ValueError("oversize scan")
            raw = zlib.decompressobj().decompress(data.split(b"stream\n", 1)[1], w * h + 1)
            if len(raw) != w * h:
                raise ValueError("invalid scan")
            image = png(w, h, raw)
            return read_text(image), (image,)
        lines = re.findall(rb"^\((.*)\) Tj T\*$", data, re.M)
        return "\n".join(re.sub(r"\\([\\()])", r"\1", s.decode()) for s in lines), ()
    if ext in {"xlsx", "docx", "pptx", "zip"}:
        if depth > 3:
            return "", ()
        with ZipFile(io.BytesIO(data)) as z:
            items = z.infolist()
            if sum(i.file_size for i in items) > 4_000_000 or any(i.flag_bits & 1 for i in items):
                return "", ()
            if ext == "zip":
                children = [inspect_fixture(i.filename, z.read(i), depth + 1) for i in items]
                return "\n".join(t for t, _ in children), tuple(
                    b for _, imgs in children for b in imgs
                )

            def xml(key):
                return ET.fromstring(z.read(key))

            if ext == "xlsx":
                rows = [
                    [cell.findtext(f"{{{X}}}is/{{{X}}}t") for cell in r]
                    for r in xml("xl/worksheets/sheet1.xml").iter(f"{{{X}}}row")
                ]
                return table_text(rows), ()
            if ext == "docx":
                return "\n".join(t.text for t in xml("word/document.xml").iter(f"{{{W}}}t")), ()
            return "\n".join(t.text for t in xml("ppt/slides/slide1.xml").iter(f"{{{A}}}t")), ()
    return data.decode("utf8", errors="replace"), ()


def office_metadata(name, data):
    """Include hidden XML text and authors when testing unchanged input."""
    if name.rsplit(".", 1)[-1] not in {"xlsx", "docx", "pptx"}:
        return ()
    values = []
    with ZipFile(io.BytesIO(data)) as package:
        for item in package.infolist():
            if item.filename.endswith(".xml"):
                for node in ET.fromstring(package.read(item)).iter():
                    if node.text:
                        values.append(node.text)
                    values.extend(node.attrib.values())
    return tuple(values)
