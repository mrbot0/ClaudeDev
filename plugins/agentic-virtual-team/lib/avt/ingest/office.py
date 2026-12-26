"""Documenti Office Open XML (docx, xlsx, pptx) letti come archivi di XML, senza librerie."""
import io
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.parsers import expat

from avt.ingest.text import (MAX_CELL_CHARS, BodyBudget, column_number, paragraph_source, safe_line,
                             sheet_lines, title_lines, truncated_detail)
from avt.sources import anchor_line

OLE_SIGNATURE = b"\xd0\xcf\x11\xe0"  # Office salva così i documenti cifrati con password
MAX_DOC_BYTES = 100 * 1024 * 1024  # XML estratto da un documento, sommando tutte le parti
_CHUNK = 1024 * 1024
_CELL_REF = re.compile(r"([A-Z]{1,3})(\d{1,7})\Z")  # riferimenti oltre i limiti: posizione
_SLIDE = re.compile(r"ppt/slides/slide(\d+)\.xml\Z")


class _UnsafeXml(Exception):
    pass


def _ln(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _attr(el, local: str) -> str | None:
    for key, value in el.attrib.items():
        if _ln(key) == local:
            return value
    return None


def _refuse(*_args):
    raise _UnsafeXml()


def _check_no_dtd(data: bytes) -> None:
    """Rifiuta DTD ed entità a livello di parser (qualunque codifica): le parti OOXML non ne
    hanno mai. Il C di ElementTree non espone il parser expat, quindi si fa un passaggio a parte."""
    parser = expat.ParserCreate()
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = _refuse
    parser.EntityDeclHandler = _refuse
    parser.ExternalEntityRefHandler = _refuse
    parser.Parse(data, True)


class _Package:
    """Archivio OOXML aperto, con un budget di byte estratti per tutto il documento."""

    def __init__(self, path: Path):
        from avt.ingest import Unreadable
        with open(path, "rb") as f:
            if f.read(4) == OLE_SIGNATURE:
                raise Unreadable("PASSWORD_PROTECTED", "protetto da password",
                                 "Documento Office cifrato (firma OLE): serve la password")
        try:
            self.zf = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise Unreadable("FILE_DAMAGED", "file danneggiato",
                             "Documento Office non leggibile: non è un archivio valido") from None
        self.used = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.zf.close()

    def namelist(self) -> list[str]:
        return self.zf.namelist()

    def xml(self, name: str):
        """Radice XML di una parte (None se manca)."""
        data = self.raw(name)
        return None if data is None else ET.fromstring(data)

    def raw(self, name: str) -> bytes | None:
        """Byte di una parte già controllata (budget, cifratura, DTD); None se manca."""
        from avt.ingest import Unreadable
        try:
            info = self.zf.getinfo(name)
        except KeyError:
            return None
        if info.flag_bits & 0x1:
            raise Unreadable("PASSWORD_PROTECTED", "protetto da password",
                             "Parte del documento cifrata: serve la password")
        data = bytearray()
        with self.zf.open(info) as f:
            while chunk := f.read(_CHUNK):
                data += chunk
                self.used += len(chunk)
                if self.used > MAX_DOC_BYTES:  # non ci si fida della dimensione dichiarata
                    raise Unreadable("FILE_TOO_LARGE", "documento troppo grande",
                                     f"Il documento supera {MAX_DOC_BYTES // 2**20} MB di XML "
                                     "una volta estratto")
        data = bytes(data)
        try:
            _check_no_dtd(data)
        except _UnsafeXml:
            raise Unreadable("UNSAFE_XML", "documento con DTD o entità non ammesse",
                             f"La parte {name} dichiara una DTD o delle entità") from None
        return data

    def required(self, name: str):
        from avt.ingest import Unreadable
        root = self.xml(name)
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
    with _Package(path) as pkg:
        root = pkg.required("word/document.xml")
    paras = []
    for p in root.iter():
        if _ln(p.tag) != "p":
            continue
        text = _text(p).strip()
        if not text:
            continue
        level = _heading_level(p)
        paras.append(f"{'#' * (level + 1)} {text}" if level else text)
    return paragraph_source("docx", title, paras)


def _part_path(target: str | None) -> str | None:
    if not target:
        return None
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join("xl", target))


def _shared_strings(sst) -> tuple[list[str], set[int]]:
    """Stringhe condivise, accorciate una volta sola a MAX_CELL_CHARS; e gli indici accorciati."""
    shared, cut = [], set()
    for si in sst if sst is not None else ():
        if _ln(si.tag) != "si":
            continue
        text = _text(si, frozenset({"rPh"}))
        if len(text) > MAX_CELL_CHARS:
            cut.add(len(shared))
            text = text[:MAX_CELL_CHARS]
        shared.append(text)
    return shared, cut


def _cell_value(c, shared: list[str], shared_cut: set[int]) -> tuple[str, bool]:
    """(valore, accorciato) di una cella."""
    kind = c.get("t")
    v = next((ch.text or "" for ch in c if _ln(ch.tag) == "v"), None)
    if kind == "inlineStr":
        inline = next((ch for ch in c if _ln(ch.tag) == "is"), None)
        return (_text(inline, frozenset({"rPh"})) if inline is not None else ""), False
    if v is None:
        return "", False
    if kind == "s":
        try:
            index = int(v)
            return shared[index], index in shared_cut
        except (ValueError, IndexError):
            return "", False
    if kind == "b":
        return ("TRUE" if v.strip() == "1" else "FALSE"), False
    return v, False


def _sheet_cells(data: bytes, shared: list[str], shared_cut: set[int],
                 budget: BodyBudget) -> dict[tuple[int, int], str]:
    """Celle non vuote, lette riga per riga (le righe lette si tolgono dall'albero).

    Senza attributo `r` una riga vale la precedente + 1 e una cella la colonna successiva
    a quella della cella precedente.
    """
    cells = {}
    row_number = 0
    parents = []
    for event, el in ET.iterparse(io.BytesIO(data), events=("start", "end")):
        if event == "start":
            parents.append(el)
            continue
        parents.pop()
        if _ln(el.tag) != "row":
            continue
        raw_row = el.get("r") or ""
        row_number = int(raw_row) if raw_row.isdigit() and len(raw_row) <= 7 else row_number + 1
        column = 0
        for c in el:
            if _ln(c.tag) != "c":
                continue
            m = _CELL_REF.match(c.get("r") or "")
            if m:
                column = column_number(m.group(1))
                r = int(m.group(2))
            else:
                column += 1
                r = row_number
            value, was_cut = _cell_value(c, shared, shared_cut)
            if not value or value.isspace():
                continue
            kept = budget.cell(column, value)
            if kept is not None:
                if was_cut:
                    budget.cut()
                cells[(r, column)] = kept
        el.clear()
        if parents:
            parents[-1].remove(el)  # memoria costante anche con molte righe
    return cells


def convert_xlsx(path: Path, title: str):
    from avt.ingest import Converted
    budget = BodyBudget()
    with _Package(path) as pkg:
        workbook = pkg.required("xl/workbook.xml")
        rels = pkg.xml("xl/_rels/workbook.xml.rels")
        targets = {} if rels is None else {
            r.get("Id"): r.get("Target") for r in rels.iter() if _ln(r.tag) == "Relationship"}
        shared, shared_cut = _shared_strings(pkg.xml("xl/sharedStrings.xml"))
        sheets = [el for el in workbook.iter() if _ln(el.tag) == "sheet"]
        lines = title_lines(title)
        extracted = 0
        for index, sheet in enumerate(sheets, 1):
            name = sheet.get("name") or f"Foglio{index}"
            part = _part_path(targets.get(_attr(sheet, "id"))) or f"xl/worksheets/sheet{index}.xml"
            budget.start_unit()
            ws = pkg.raw(part)
            cells = {} if ws is None else _sheet_cells(ws, shared, shared_cut, budget)
            lines += sheet_lines(name, cells, budget)
            if ws is not None and not budget.unit_truncated:
                extracted += 1  # un foglio vuoto conta come estratto
    details = [truncated_detail()] if budget.truncated else []
    return Converted("xlsx", len(sheets), extracted, "\n".join(lines) + "\n", details=details)


def convert_pptx(path: Path, title: str):
    from avt.ingest import Converted
    budget = BodyBudget()
    with _Package(path) as pkg:
        names = sorted((n for n in pkg.namelist() if _SLIDE.match(n)),
                       key=lambda n: int(_SLIDE.match(n).group(1)))
        lines = title_lines(title)
        extracted = 0
        for number, name in enumerate(names, 1):
            root = pkg.xml(name)
            texts = []
            if root is not None:
                for p in root.iter():
                    if _ln(p.tag) == "p":
                        text = _text(p).strip()
                        if text:
                            texts.append(safe_line(text))
            block = [anchor_line(f"slide{number}"), f"## Slide {number}", "", *texts, ""]
            if not budget.take(block):
                break
            lines += block
            extracted += root is not None
    details = [truncated_detail()] if budget.truncated else []
    return Converted("pptx", len(names), extracted, "\n".join(lines) + "\n", details=details)
