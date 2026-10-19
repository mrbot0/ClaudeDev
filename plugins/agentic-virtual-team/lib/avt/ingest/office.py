"""Documenti Office Open XML (docx, xlsx, pptx) letti come archivi di XML, senza librerie."""
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from avt.ingest.text import (column_number, paragraphs_body, safe_line, sheet_lines,
                             title_lines)
from avt.sources import anchor_line

OLE_SIGNATURE = b"\xd0\xcf\x11\xe0"  # Office salva così i documenti cifrati con password
MAX_PART_BYTES = 100 * 1024 * 1024
_CHUNK = 1024 * 1024
_CELL_REF = re.compile(r"([A-Z]{1,3})(\d+)\Z")
_SLIDE = re.compile(r"ppt/slides/slide(\d+)\.xml\Z")


def _ln(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _attr(el, local: str) -> str | None:
    for key, value in el.attrib.items():
        if _ln(key) == local:
            return value
    return None


def _open(path: Path) -> zipfile.ZipFile:
    from avt.ingest import Unreadable
    with open(path, "rb") as f:
        if f.read(4) == OLE_SIGNATURE:
            raise Unreadable("PASSWORD_PROTECTED", "protetto da password",
                             "Documento Office cifrato (firma OLE): serve la password")
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise Unreadable("FILE_DAMAGED", "file danneggiato",
                         "Documento Office non leggibile: non è un archivio valido") from None


def _xml(zf: zipfile.ZipFile, name: str):
    """Radice XML di una parte dell'archivio (None se manca); al massimo MAX_PART_BYTES."""
    from avt.ingest import Unreadable
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.flag_bits & 0x1:
        raise Unreadable("PASSWORD_PROTECTED", "protetto da password",
                         "Parte del documento cifrata: serve la password")
    data = bytearray()
    with zf.open(info) as f:
        while chunk := f.read(_CHUNK):
            data += chunk
            if len(data) > MAX_PART_BYTES:
                raise Unreadable("ARCHIVE_LIMIT", "contenuto oltre 100 MB",
                                 f"La parte {name} supera 100 MB una volta estratta")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        # le parti OOXML non hanno mai una DTD: niente entità (espansioni, riferimenti esterni)
        raise Unreadable("FILE_DAMAGED", "file danneggiato",
                         f"La parte {name} contiene una DTD, non ammessa")
    return ET.fromstring(bytes(data))


def _required(zf: zipfile.ZipFile, name: str):
    from avt.ingest import Unreadable
    root = _xml(zf, name)
    if root is None:
        raise Unreadable("FILE_DAMAGED", "file danneggiato", f"Manca la parte {name}")
    return root


def _text(el, skip: frozenset = frozenset()) -> str:
    """Testo dei `t` discendenti, senza entrare nei paragrafi annidati né in `skip`."""
    out = []

    def walk(node):
        for child in node:
            name = _ln(child.tag)
            if name == "p" or name in skip:
                continue
            if name == "t":
                out.append(child.text or "")
            elif name == "tab":
                out.append("\t")
            elif name in ("br", "cr"):
                out.append(" ")
            walk(child)

    walk(el)
    return "".join(out)


def _heading_level(p) -> int | None:
    for el in p:
        if _ln(el.tag) != "pPr":
            continue
        for style in el:
            if _ln(style.tag) == "pStyle":
                value = (_attr(style, "val") or "").lower()
                if value.startswith(("heading", "titolo")):
                    digits = "".join(c for c in value if c.isdigit())
                    return min(int(digits), 5) if digits else 1
    return None


def convert_docx(path: Path, title: str):
    from avt.ingest import Converted
    with _open(path) as zf:
        root = _required(zf, "word/document.xml")
    paras = []
    for p in root.iter():
        if _ln(p.tag) != "p":
            continue
        text = _text(p).strip()
        if not text:
            continue
        level = _heading_level(p)
        paras.append(f"{'#' * (level + 1)} {text}" if level else text)
    return Converted("docx", 1, 1, paragraphs_body(title, paras))


def _part_path(target: str | None) -> str | None:
    if not target:
        return None
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join("xl", target))


def _cell_value(c, shared: list[str]) -> str:
    kind = c.get("t")
    v = next((ch.text or "" for ch in c if _ln(ch.tag) == "v"), None)
    if kind == "inlineStr":
        inline = next((ch for ch in c if _ln(ch.tag) == "is"), None)
        return _text(inline, frozenset({"rPh"})) if inline is not None else ""
    if v is None:
        return ""
    if kind == "s":
        try:
            return shared[int(v)]
        except (ValueError, IndexError):
            return ""
    if kind == "b":
        return "TRUE" if v.strip() == "1" else "FALSE"
    return v


def convert_xlsx(path: Path, title: str):
    from avt.ingest import Converted
    with _open(path) as zf:
        workbook = _required(zf, "xl/workbook.xml")
        rels = _xml(zf, "xl/_rels/workbook.xml.rels")
        targets = {} if rels is None else {
            r.get("Id"): r.get("Target") for r in rels.iter() if _ln(r.tag) == "Relationship"}
        sst = _xml(zf, "xl/sharedStrings.xml")
        shared = [] if sst is None else [
            _text(si, frozenset({"rPh"})) for si in sst if _ln(si.tag) == "si"]
        sheets = [el for el in workbook.iter() if _ln(el.tag) == "sheet"]
        lines = title_lines(title)
        extracted = 0
        for index, sheet in enumerate(sheets, 1):
            name = sheet.get("name") or f"Foglio{index}"
            part = _part_path(targets.get(_attr(sheet, "id"))) or f"xl/worksheets/sheet{index}.xml"
            ws = _xml(zf, part)
            cells = {}
            if ws is not None:
                extracted += 1
                for c in ws.iter():
                    if _ln(c.tag) != "c":
                        continue
                    m = _CELL_REF.match(c.get("r") or "")
                    value = _cell_value(c, shared) if m else ""
                    if value.strip():
                        cells[(int(m.group(2)), column_number(m.group(1)))] = value
            lines += sheet_lines(name, cells)
    return Converted("xlsx", len(sheets), extracted, "\n".join(lines) + "\n")


def convert_pptx(path: Path, title: str):
    from avt.ingest import Converted
    with _open(path) as zf:
        names = sorted((n for n in zf.namelist() if _SLIDE.match(n)),
                       key=lambda n: int(_SLIDE.match(n).group(1)))
        lines = title_lines(title)
        extracted = 0
        for number, name in enumerate(names, 1):
            root = _xml(zf, name)
            texts = []
            if root is not None:
                extracted += 1
                for p in root.iter():
                    if _ln(p.tag) == "p":
                        text = _text(p).strip()
                        if text:
                            texts.append(safe_line(text))
            lines += [anchor_line(f"slide{number}"), f"## Slide {number}", "", *texts, ""]
    return Converted("pptx", len(names), extracted, "\n".join(lines) + "\n")
