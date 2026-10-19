"""Formati con librerie facoltative (F7): PDF (pypdf), XLS (xlrd), Outlook .msg (extract_msg).

Le librerie si importano solo dentro la funzione che le usa: senza la libreria il file
diventa una fonte `unreadable` con `LIB_MISSING`, mai un errore dello script.
"""
from pathlib import Path

from avt.ingest.text import (decode, mail_body, number_text, paragraphs_body, safe_line,
                             sheet_lines, title_lines)
from avt.sources import anchor_line

PACKAGES = {"pypdf": "pypdf", "xlrd": "xlrd", "extract_msg": "extract-msg"}


def _missing(module: str):
    from avt.ingest import Unreadable
    return Unreadable("LIB_MISSING", f"libreria mancante: {module}",
                      f"Manca la libreria {module}: installare il pacchetto {PACKAGES[module]} "
                      "(requirements.txt della skill document-ingestion)")


def _protected():
    from avt.ingest import Unreadable
    return Unreadable("PASSWORD_PROTECTED", "protetto da password",
                      "Documento cifrato: serve la password")


def convert_pdf(path: Path, title: str):
    from avt.ingest import Converted
    try:
        import pypdf
    except ImportError:
        raise _missing("pypdf") from None
    reader = pypdf.PdfReader(str(path))
    if reader.is_encrypted:
        try:
            opened = reader.decrypt("")  # cifratura senza password di apertura
        except Exception:  # noqa: BLE001 - algoritmo non supportato: il file resta chiuso
            opened = 0
        if not opened:
            raise _protected()
    lines = title_lines(title)
    vision = []
    pages = reader.pages
    for number, page in enumerate(pages, 1):
        text = (page.extract_text() or "").replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            vision.append(number)  # pagina senza testo: da leggere con la visione
        lines += [anchor_line(f"p{number}"), f"## Pagina {number}", "",
                  *(safe_line(l) for l in text.split("\n") if l.strip()), ""]
    return Converted("pdf", len(pages), len(pages), "\n".join(lines) + "\n",
                     vision_pages=vision)


def _xls_value(xlrd, book, cell) -> str:
    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
        return ""
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        return number_text(cell.value)
    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            return xlrd.xldate.xldate_as_datetime(cell.value, book.datemode).isoformat()
        except Exception:  # noqa: BLE001 - data fuori intervallo: si tiene il numero
            return number_text(cell.value)
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return "TRUE" if cell.value else "FALSE"
    if cell.ctype == xlrd.XL_CELL_ERROR:
        return xlrd.error_text_from_code.get(cell.value, "#ERR")
    return str(cell.value)


def convert_xls(path: Path, title: str):
    from avt.ingest import Converted
    try:
        import xlrd
    except ImportError:
        raise _missing("xlrd") from None
    try:
        book = xlrd.open_workbook(str(path))
    except xlrd.XLRDError as exc:
        if "encrypt" in str(exc).lower():
            raise _protected() from None
        raise
    lines = title_lines(title)
    for sheet in book.sheets():
        cells = {}
        for r in range(sheet.nrows):
            for c in range(sheet.ncols):
                value = _xls_value(xlrd, book, sheet.cell(r, c))
                if value.strip():
                    cells[(r + 1, c + 1)] = value
        lines += sheet_lines(sheet.name, cells)
    return Converted("xls", book.nsheets, book.nsheets, "\n".join(lines) + "\n")


def convert_msg(path: Path, title: str):
    from avt.ingest import Converted
    try:
        import extract_msg
    except ImportError:
        raise _missing("extract_msg") from None
    msg = extract_msg.openMsg(str(path))
    try:
        head = [f"Da: {msg.sender or ''}", f"A: {msg.to or ''}", f"Data: {msg.date or ''}",
                f"Oggetto: {msg.subject or ''}"]
        content, is_html = msg.body or "", False
        if not content.strip() and getattr(msg, "htmlBody", None):
            raw = msg.htmlBody
            content, is_html = (decode(raw)[0] if isinstance(raw, bytes) else str(raw)), True
        names = [getattr(a, "longFilename", None) or getattr(a, "shortFilename", None)
                 or "(senza nome)" for a in msg.attachments]
    finally:
        msg.close()
    paras, hidden = mail_body(head, content, is_html, names)
    return Converted("msg", 1, 1, paragraphs_body(title, paras), hidden_text=hidden)
