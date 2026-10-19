"""Documenti Office minimi per i test (solo zipfile e XML scritto a mano)."""
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

_PKG_RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def _rels(items: list[tuple[str, str, str]]) -> str:
    body = "".join(f'<Relationship Id="{i}" Type="{_OFFICE_REL}/{t}" Target="{target}"/>'
                   for i, t, target in items)
    return f'{_HEAD}<Relationships xmlns="{_PKG_RELS_NS}">{body}</Relationships>'


def _types(overrides: list[tuple[str, str]]) -> str:
    body = ('<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>')
    body += "".join(f'<Override PartName="{p}" ContentType="{c}"/>' for p, c in overrides)
    return f'{_HEAD}<Types xmlns="{_CT_NS}">{body}</Types>'


def _write(path: Path, parts: dict[str, str]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in parts.items():
            zf.writestr(name, text)
    return path


def make_docx(path, paragraphs: list[str], heading: str | None = None) -> Path:
    def para(text, style=None):
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        return f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'

    body = (para(heading, "Heading1") if heading else "") + "".join(para(p) for p in paragraphs)
    doc = f'{_HEAD}<w:document xmlns:w="{_W}"><w:body>{body}<w:sectPr/></w:body></w:document>'
    main = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    return _write(path, {
        "[Content_Types].xml": _types([("/word/document.xml", main)]),
        "_rels/.rels": _rels([("rId1", "officeDocument", "word/document.xml")]),
        "word/document.xml": doc,
    })


def _col(n: int) -> str:
    letters = ""
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def make_xlsx(path, sheets: dict[str, list[list[str | int | float | None]]]) -> Path:
    shared: list[str] = []
    parts: dict[str, str] = {}
    entries, rels, overrides = [], [], []
    ws_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
    for i, (name, rows) in enumerate(sheets.items(), 1):
        xml_rows = []
        for r, row in enumerate(rows, 1):
            cells = []
            for c, value in enumerate(row, 1):
                ref = f"{_col(c)}{r}"
                if value is None:
                    continue
                if isinstance(value, str):
                    shared.append(value)
                    cells.append(f'<c r="{ref}" t="s"><v>{len(shared) - 1}</v></c>')
                else:
                    cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            if cells:
                xml_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
        parts[f"xl/worksheets/sheet{i}.xml"] = (
            f'{_HEAD}<worksheet xmlns="{_S}"><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
        entries.append(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>')
        rels.append((f"rId{i}", "worksheet", f"worksheets/sheet{i}.xml"))
        overrides.append((f"/xl/worksheets/sheet{i}.xml", ws_type))
    n = len(sheets) + 1
    rels.append((f"rId{n}", "sharedStrings", "sharedStrings.xml"))
    sst = "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
    parts["xl/sharedStrings.xml"] = (
        f'{_HEAD}<sst xmlns="{_S}" count="{len(shared)}" uniqueCount="{len(shared)}">{sst}</sst>')
    parts["xl/workbook.xml"] = (
        f'{_HEAD}<workbook xmlns="{_S}" xmlns:r="{_OFFICE_REL}">'
        f'<sheets>{"".join(entries)}</sheets></workbook>')
    parts["xl/_rels/workbook.xml.rels"] = _rels(rels)
    overrides += [
        ("/xl/workbook.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"),
        ("/xl/sharedStrings.xml",
         "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"),
    ]
    parts["[Content_Types].xml"] = _types(overrides)
    parts["_rels/.rels"] = _rels([("rId1", "officeDocument", "xl/workbook.xml")])
    return _write(path, parts)


_THEME = (f'{_HEAD}<a:theme xmlns:a="{_A}" name="T"><a:themeElements>'
          '<a:clrScheme name="T">'
          + "".join(f'<a:{k}><a:srgbClr val="000000"/></a:{k}>' for k in (
              "dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4",
              "accent5", "accent6", "hlink", "folHlink"))
          + '</a:clrScheme><a:fontScheme name="T">'
          '<a:majorFont><a:latin typeface="Arial"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
          '<a:minorFont><a:latin typeface="Arial"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont>'
          '</a:fontScheme><a:fmtScheme name="T">'
          '<a:fillStyleLst>' + '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>' * 3
          + '</a:fillStyleLst><a:lnStyleLst>' + '<a:ln><a:noFill/></a:ln>' * 3
          + '</a:lnStyleLst><a:effectStyleLst>' + '<a:effectStyle><a:effectLst/></a:effectStyle>' * 3
          + '</a:effectStyleLst><a:bgFillStyleLst>'
          + '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>' * 3
          + '</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')

_EMPTY_TREE = ('<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
               '</p:nvGrpSpPr><p:grpSpPr/>{shapes}</p:spTree></p:cSld>')


def make_pptx(path, slides: list[list[str]]) -> Path:
    ns = f'xmlns:a="{_A}" xmlns:r="{_OFFICE_REL}" xmlns:p="{_P}"'
    pml = "application/vnd.openxmlformats-officedocument.presentationml"
    parts = {
        "ppt/theme/theme1.xml": _THEME,
        "ppt/slideMasters/slideMaster1.xml": (
            f'{_HEAD}<p:sldMaster {ns}>{_EMPTY_TREE.format(shapes="")}'
            '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
            'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" '
            'folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/>'
            '</p:sldLayoutIdLst></p:sldMaster>'),
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels([
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"),
            ("rId2", "theme", "../theme/theme1.xml")]),
        "ppt/slideLayouts/slideLayout1.xml": (
            f'{_HEAD}<p:sldLayout {ns}>{_EMPTY_TREE.format(shapes="")}</p:sldLayout>'),
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _rels([
            ("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")]),
    }
    overrides = [
        ("/ppt/presentation.xml", f"{pml}.presentation.main+xml"),
        ("/ppt/slideMasters/slideMaster1.xml", f"{pml}.slideMaster+xml"),
        ("/ppt/slideLayouts/slideLayout1.xml", f"{pml}.slideLayout+xml"),
        ("/ppt/theme/theme1.xml", "application/vnd.openxmlformats-officedocument.theme+xml"),
    ]
    pres_rels = [("rId1", "slideMaster", "slideMasters/slideMaster1.xml"),
                 ("rId2", "theme", "theme/theme1.xml")]
    ids = []
    for i, lines in enumerate(slides, 1):
        paras = "".join(f"<a:p><a:r><a:t>{escape(t)}</a:t></a:r></a:p>" for t in lines)
        shape = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Testo"/><p:cNvSpPr txBox="1"/><p:nvPr/>'
                 f'</p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/>{paras}</p:txBody></p:sp>')
        parts[f"ppt/slides/slide{i}.xml"] = (
            f'{_HEAD}<p:sld {ns}>{_EMPTY_TREE.format(shapes=shape)}</p:sld>')
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = _rels([
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")])
        pres_rels.append((f"rId{i + 2}", "slide", f"slides/slide{i}.xml"))
        ids.append(f'<p:sldId id="{255 + i}" r:id="rId{i + 2}"/>')
        overrides.append((f"/ppt/slides/slide{i}.xml", f"{pml}.slide+xml"))
    parts["ppt/presentation.xml"] = (
        f'{_HEAD}<p:presentation {ns}><p:sldMasterIdLst>'
        '<p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f'<p:sldIdLst>{"".join(ids)}</p:sldIdLst>'
        '<p:sldSz cx="9144000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/>'
        '</p:presentation>')
    parts["ppt/_rels/presentation.xml.rels"] = _rels(pres_rels)
    parts["[Content_Types].xml"] = _types(overrides)
    parts["_rels/.rels"] = _rels([("rId1", "officeDocument", "ppt/presentation.xml")])
    return _write(path, parts)


def make_zip(path, members: dict[str, bytes]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(zipfile.ZipInfo(name), data)  # ZipInfo: il nome resta com'è (anche "../")
    return path


def make_encrypted_office(path) -> Path:
    """File con la firma OLE (D0 CF 11 E0): così Office salva i documenti cifrati."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 504)
    return path
