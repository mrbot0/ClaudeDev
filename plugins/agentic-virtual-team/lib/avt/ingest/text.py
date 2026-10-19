"""Corpo Markdown delle fonti (paragrafi, fogli) e formati di testo: md, txt, csv, html, eml."""
import codecs
import csv
import io
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

from avt.result import Detail
from avt.sources import ANCHOR_LINE_RE, anchor_line

# Limiti del corpo di una fonte: oltre, la fonte è troncata (TRUNCATED) e risulta incompleta.
MAX_COLUMNS = 256
MAX_CELLS = 200_000
MAX_BODY_CHARS = 20 * 1024 * 1024
MAX_CELL_CHARS = 32_767  # limite di Excel per una cella
MAX_NAME_CHARS = 255
_MEMO_SIZE = 64  # stringhe lunghe ricordate per non accorciarle più volte

_SEPARATORS = {",": "virgola", ";": "punto e virgola", "\t": "tabulazione", "|": "barra verticale"}
_BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt", "fieldset",
    "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
    "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table", "td", "th", "tr", "ul",
}
_HIDDEN_TAGS = {"script", "style"}


# --- limiti ---------------------------------------------------------------------------------

class BodyBudget:
    """Celle e caratteri ancora disponibili per il corpo di un documento."""

    def __init__(self):
        self.cells = 0
        self.kept = 0   # caratteri delle celle tenute
        self.chars = 0
        self._short: dict[int, tuple[str, str]] = {}  # id(valore) → (valore, valore accorciato)
        self.truncated = False      # qualcosa del documento è stato tolto
        self.unit_truncated = False  # qualcosa dell'unità corrente (foglio, pagina) è stato tolto

    def start_unit(self) -> None:
        self.unit_truncated = False

    def cut(self) -> None:
        self.truncated = self.unit_truncated = True

    def cell(self, column: int, value: str) -> str | None:
        """Valore da tenere per una cella non vuota (accorciato a MAX_CELL_CHARS), o None
        se la cella è oltre i limiti di colonne, di celle o di caratteri tenuti.

        Lo stesso oggetto stringa (per esempio una stringa condivisa usata da molte celle)
        si accorcia una volta sola: le celle tengono tutte la stessa copia accorciata.
        """
        if column > MAX_COLUMNS or self.cells >= MAX_CELLS:
            self.cut()
            return None
        if self.kept + min(len(value), MAX_CELL_CHARS) > MAX_BODY_CHARS:
            # limite raggiunto: da qui nessuna cella lunga entra più, la memoria si svuota
            self.cut()
            self._short.clear()
            return None
        if len(value) > MAX_CELL_CHARS:
            self.cut()
            cached = self._short.get(id(value))
            if cached is None or cached[0] is not value:
                cached = (value, value[:MAX_CELL_CHARS])
                if len(self._short) >= _MEMO_SIZE:  # la memoria tiene vivi gli originali
                    self._short.clear()
                self._short[id(value)] = cached
            value = cached[1]
        self.cells += 1
        self.kept += len(value)
        return value

    def name(self, value: str) -> str:
        if len(value) > MAX_NAME_CHARS:
            self.cut()
            return value[:MAX_NAME_CHARS]
        return value

    def fits(self, size: int) -> bool:
        """Ci sono ancora `size` caratteri? (troncamento se no; non li conta)."""
        if self.chars + size > MAX_BODY_CHARS:
            self.cut()
            return False
        return True

    def take(self, lines: list[str]) -> bool:
        """Conta le righe nel corpo; False (e troncamento) se superano il limite."""
        size = sum(len(line) + 1 for line in lines)
        if not self.fits(size):
            return False
        self.chars += size
        return True


def truncated_detail() -> Detail:
    return Detail("TRUNCATED", "warning",
                  f"Contenuto troncato oltre i limiti ({MAX_COLUMNS} colonne, {MAX_CELLS} celle, "
                  f"{MAX_CELL_CHARS} caratteri per cella, {MAX_NAME_CHARS} per un nome di foglio, "
                  f"{MAX_BODY_CHARS // 2**20} MB di testo): la fonte è incompleta")


# --- corpo Markdown -------------------------------------------------------------------------

def one_line(text: str) -> str:
    return " ".join(str(text).split())


def safe_line(line: str) -> str:
    """Una riga del documento che sembra un'ancora non deve diventare un'ancora finta."""
    return "\\" + line if ANCHOR_LINE_RE.match(line) else line


def title_lines(title: str) -> list[str]:
    return [f"# {one_line(title)}", ""]


def paragraphs_body(title: str, paragraphs: list[str]) -> tuple[str, bool]:
    """(corpo, troncato): titolo e un'ancora `par<N>` per ogni paragrafo non vuoto."""
    budget = BodyBudget()
    out = title_lines(title)
    n = 0
    for para in paragraphs:
        if not para.strip():
            continue
        block = [anchor_line(f"par{n + 1}"), *(safe_line(l) for l in para.split("\n")), ""]
        if not budget.take(block):
            break
        n += 1
        out += block
    return "\n".join(out) + "\n", budget.truncated


def paragraph_source(fmt: str, title: str, paragraphs: list[str],
                     details: list[Detail] | None = None, hidden_text: str = ""):
    """Fonte di un documento senza pagine: una sola unità, incompleta se troncata."""
    from avt.ingest import Converted
    body, cut = paragraphs_body(title, paragraphs)
    details = list(details or []) + ([truncated_detail()] if cut else [])
    return Converted(fmt, 1, 0 if cut else 1, body, details=details, hidden_text=hidden_text)


def split_paragraphs(text: str) -> list[str]:
    """Paragrafi: blocchi di righe separati da righe vuote."""
    paras, current = [], []
    for line in text.split("\n"):
        if line.strip():
            current.append(line.rstrip())
        elif current:
            paras.append("\n".join(current))
            current = []
    if current:
        paras.append("\n".join(current))
    return paras


def column_letters(n: int) -> str:
    letters = ""
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def column_number(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - ord("A") + 1
    return n


def _cell(value: str) -> str:
    return one_line(value).replace("|", "\\|")


def sheet_lines(name: str, cells: dict[tuple[int, int], str], budget: BodyBudget) -> list[str]:
    """`## Foglio <nome>` e una tabella; prima di ogni riga, un'ancora per cella non vuota.

    Le celle arrivano già filtrate e accorciate da `budget.cell`; la dimensione di ogni riga
    si calcola dalle lunghezze prima di costruirla, e le righe oltre il limite di caratteri
    non si scrivono (troncamento nel budget).
    """
    name = budget.name(name)
    out = [f"## Foglio {one_line(name)}", ""]
    if not budget.take(out):
        return []
    if not cells:
        return out
    rows: dict[int, dict[int, str]] = {}
    for (r, c), value in cells.items():
        rows.setdefault(r, {})[c] = value
    width = max(c for _, c in cells)
    cols = range(1, width + 1)
    header = ["| Riga | " + " | ".join(column_letters(c) for c in cols) + " |",
              "|---" * (width + 1) + "|"]
    if not budget.take(header):
        return out
    out += header
    anchor_size = len(anchor_line(f"{name}!XFD1048576")) + 1  # per eccesso
    for r in sorted(rows):
        row = rows[r]
        size = (len(row) * anchor_size + len(str(r)) + 4 + 3 * width
                + sum(2 * len(v) for v in row.values()))  # "|" diventa "\|"
        if not budget.fits(size):  # stima per eccesso, prima di costruire la riga
            break
        block = [anchor_line(f"{name}!{column_letters(c)}{r}") for c in sorted(row)]
        block.append("| " + " | ".join([str(r)] + [_cell(row.get(c, "")) for c in cols]) + " |")
        if not budget.take(block):
            break
        out += block
    out.append("")
    return out


def number_text(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


# --- codifica -------------------------------------------------------------------------------

def decode(data: bytes) -> tuple[str, str, bool]:
    """(testo, codifica, indovinata): BOM (UTF-8, UTF-16), UTF-8, altrimenti cp1252 o Latin-1."""
    text = None
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            text, encoding, guessed = data.decode("utf-16"), "utf-16", False
        except UnicodeDecodeError:
            text = None
    if text is None:
        try:
            text, encoding, guessed = data.decode("utf-8-sig"), "utf-8", False
        except UnicodeDecodeError:
            try:
                text, encoding, guessed = data.decode("cp1252"), "cp1252", True
            except UnicodeDecodeError:
                text, encoding, guessed = data.decode("latin-1"), "latin-1", True
    return text.replace("\r\n", "\n").replace("\r", "\n"), encoding, guessed


def _encoding_detail(encoding: str) -> Detail:
    return Detail("ENCODING_GUESSED", "warning",
                  f"Testo non in UTF-8: letto come {encoding}, controllare i caratteri accentati")


def _read_text(path: Path) -> tuple[str, str, list[Detail]]:
    text, encoding, guessed = decode(Path(path).read_bytes())
    return text, encoding, [_encoding_detail(encoding)] if guessed else []


# --- formati --------------------------------------------------------------------------------

def convert_plain(path: Path, title: str, fmt: str):
    text, _, details = _read_text(path)
    return paragraph_source(fmt, title, split_paragraphs(text), details)


def convert_csv(path: Path, title: str):
    from avt.ingest import Converted
    text, encoding, details = _read_text(path)
    try:
        delimiter = csv.Sniffer().sniff(text[:65536], delimiters="".join(_SEPARATORS)).delimiter
    except csv.Error:
        delimiter = ","
    budget = BodyBudget()
    cells = {}
    for r, row in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter), 1):
        for c, value in enumerate(row, 1):
            if value.strip() and (kept := budget.cell(c, value)) is not None:
                cells[(r, c)] = kept
    lines = title_lines(title) + [
        f"Codifica: {encoding}; separatore: {_SEPARATORS.get(delimiter, delimiter)}", ""]
    lines += sheet_lines(Path(title).stem, cells, budget)
    if budget.truncated:
        details.append(truncated_detail())
    return Converted("csv", 1, 0 if budget.truncated else 1, "\n".join(lines) + "\n",
                     details=details)


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paragraphs: list[list[str]] = [[]]
        self.comments: list[str] = []
        self._hidden = 0

    def _break(self):
        if self.paragraphs[-1]:
            self.paragraphs.append([])

    def handle_starttag(self, tag, attrs):
        if tag in _HIDDEN_TAGS:
            self._hidden += 1
        elif tag in _BLOCK_TAGS:
            self._break()

    def handle_startendtag(self, tag, attrs):
        if tag in _BLOCK_TAGS:
            self._break()

    def handle_endtag(self, tag):
        if tag in _HIDDEN_TAGS:
            self._hidden = max(0, self._hidden - 1)
        elif tag in _BLOCK_TAGS:
            self._break()

    def handle_data(self, data):
        if not self._hidden and data.strip():
            self.paragraphs[-1].append(data)

    def handle_comment(self, data):
        self.comments.append(data)


def html_text(markup: str) -> tuple[list[str], str]:
    """(paragraphs di testo visibile, commenti HTML da controllare ma non da copiare)."""
    parser = _VisibleText()
    parser.feed(markup)
    parser.close()
    paras = [one_line(" ".join(p)) for p in parser.paragraphs]
    hidden = "\n".join(f"<!--{c}-->" for c in parser.comments)
    return [p for p in paras if p], hidden


def convert_html(path: Path, title: str):
    text, _, details = _read_text(path)
    paras, hidden = html_text(text)
    return paragraph_source("html", title, paras, details, hidden)


def mail_body(head: list[str], content: str, is_html: bool,
              attachments: list[str]) -> tuple[list[str], str]:
    """Paragrafi di un messaggio: intestazioni, corpo, elenco degli allegati."""
    hidden = ""
    if is_html:
        paras, hidden = html_text(content)
    else:
        paras = split_paragraphs(content.replace("\r\n", "\n").replace("\r", "\n"))
    out = ["\n".join(head), *paras]
    if attachments:
        out.append("Allegati: " + ", ".join(one_line(a) for a in attachments))
    return out, hidden


def convert_eml(path: Path, title: str):
    msg = BytesParser(policy=policy.default).parsebytes(Path(path).read_bytes())
    head = [f"{label}: {one_line(msg.get(key, '') or '')}" for label, key in (
        ("Da", "From"), ("A", "To"), ("Data", "Date"), ("Oggetto", "Subject"))]
    part = msg.get_body(preferencelist=("plain", "html"))
    content, is_html = "", False
    if part is not None:
        is_html = part.get_content_type() == "text/html"
        try:
            content = part.get_content()
        except (LookupError, UnicodeError):
            content = decode(part.get_payload(decode=True) or b"")[0]
    names = [a.get_filename() or "(senza nome)" for a in msg.iter_attachments()]
    paras, hidden = mail_body(head, content, is_html, names)
    return paragraph_source("eml", title, paras, hidden_text=hidden)
