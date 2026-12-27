"""Lettore di una pagina Markdown: titoli, collegamenti, ancore e testo che si vede.

Segue la struttura di CommonMark in due passate: prima i blocchi (citazioni, elenchi, codice recintato e
rientrato, `<pre>`, commenti, titoli, paragrafi), poi il testo di ogni blocco da sinistra a destra (caratteri
protetti, codice in linea, tag, parentesi quadre). In un blocco HTML, fino alla riga vuota, contano solo i tag:
lì il Markdown non si interpreta. Il costo è lineare anche su testo ostile."""
import bisect
import html
import re
import unicodedata
from collections import deque
from dataclasses import dataclass, field

from avt import options

MAX_DEPTH = 100          # citazioni ed elenchi uno dentro l'altro
MAX_HEADING_CHARS = 1000
MAX_LABEL_CHARS = 999
MAX_FRONT_LINES = 1000
MAX_FRONT_CHARS = 64 * 1024

_QUOTE = re.compile(r" {0,3}>")
_ITEM = re.compile(r"( {0,3}(?:[-*+]|(\d{1,9})[.)]))([ \t]+|$)")
_RULE = re.compile(r" {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)$")
_HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*))?$")
_UNDERLINE = re.compile(r" {0,3}(=+|-+)[ \t]*$")
_COMMENT = re.compile(r" {0,3}<!--")
_LITERAL = re.compile(r" {0,3}<(pre|script|style|textarea)(?=[\s>]|$)", re.I)
_LITERAL_END = re.compile(r"</(?:pre|script|style|textarea)>", re.I)
# un blocco HTML finisce alla prima riga vuota: comincia con uno di questi tag, o con un tag solo sulla riga
_HTML = re.compile(
    r" {0,3}</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir"
    r"|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link"
    r"|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead"
    r"|title|tr|track|ul)(?=\s|/?>|$)", re.I)
_NOTE = re.compile(r" {0,3}\[\^[^\s\[\]]{1,100}\]:")

_TITLE = r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\((?:[^()\\]|\\.)*\))"""
_ANGLE = r"<((?:[^<>\n\\]|\\.)*)>"
_DEFINITION = re.compile(rf" {{0,3}}\[((?:[^\[\]\\]|\\.){{1,{MAX_LABEL_CHARS}}})\]:[ \t]*\n?[ \t]*(?:{_ANGLE}|((?!<)\S+))"
                         rf"(?:[ \t]*\n?[ \t]*(?<=\s){_TITLE})?[ \t]*(?:\n|$)", re.S)
_DESTINATION = re.compile(
    rf"\([ \t\n]{{0,20}}(?:{_ANGLE}|(?!<)((?:[^\s()\\]|\\\S|\\(?=\s)|\((?:[^\s()\\]|\\\S|\([^\s()]*\))*\))*))"
    rf"(?:[ \t\n]{{1,20}}{_TITLE})?[ \t\n]{{0,20}}\)", re.S)
_LABEL = re.compile(rf"\[((?:[^\[\]\\]|\\.){{0,{MAX_LABEL_CHARS}}})\]", re.S)
_SPACED = re.compile(r"\(([^()\n<>\"]{1,300}\.[A-Za-z0-9]{1,5}(?:#[^()\s]{0,200})?)\)")
_TOKEN = re.compile(r"\\[!-/:-@\[-`{-~]|`+|<!--|<|!\[|\[|\]|&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z0-9]{1,31});")
_HTML_TOKEN = re.compile(r"<!--|<|&(?:#\d{1,7}|[A-Za-z0-9]{1,31});")
_MAIL = re.compile(r"<([\w.!#$%&'*+/=?^`{|}~-]{1,100}@[A-Za-z0-9.-]{1,253})>")
_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9+.-]{1,31}:[^\s<>]*)>")
_NAME = r"[A-Za-z_:][\w:.-]*"
_TAG = re.compile(rf"""<(/?)([A-Za-z][A-Za-z0-9-]*)((?:\s+{_NAME}(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))?)*)\s*(/?)>""")
_ATTRIBUTES = re.compile(rf"""({_NAME})(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?""")
_CODE_END = {name: re.compile(rf"</{name}\s{{0,20}}>", re.I) for name in ("code", "pre")}
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
_BRACE_ID = re.compile(r"\{#([\w-]+)\}")
# segni interni: un trattino basso e una graffa che stanno nel codice non sono enfasi né un'ancora
_CODE_MARKS = str.maketrans({"_": "\x01", "{": "\x02"})
_PLAIN_MARKS = str.maketrans({"\x01": "_", "\x02": "{"})
_INVISIBLE = {0x200D: None, 0xFE0E: None, 0xFE0F: None}  # varianti delle emoji


@dataclass
class Page:
    """Una riga per posizione in `raw` (senza codice) e in `said` (il testo che si vede, codice compreso)."""
    raw: list[str] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    headings: list[tuple[int, int, str]] = field(default_factory=list)  # (riga, livello, testo)
    links: list[tuple[int, str]] = field(default_factory=list)          # (riga, destinazione)
    broken: list[tuple[int, str, str]] = field(default_factory=list)    # (riga, testo, motivo)
    ids: set[str] = field(default_factory=set)
    unclosed: list[tuple[int, str]] = field(default_factory=list)


def _lead(line: str, column: int) -> str:
    """Il resto di una riga che comincia in `column`, con le tabulazioni iniziali in spazi: una tabulazione arriva
    alla prossima colonna multipla di 4, quindi dopo `- ` o `>` vale meno di 4 spazi."""
    rest = line.lstrip(" \t")
    lead = line[:len(line) - len(rest)]
    return (" " * (column % 4) + lead).expandtabs(4)[column % 4:] + rest if "\t" in lead else line


def _after_quote(rest: str, end: int, column: int) -> tuple[str, int]:
    """(resto, colonna) dopo un segno di citazione, che si prende anche uno spazio."""
    rest = _lead(rest[end:], column + end)
    space = rest.startswith(" ")
    return rest[space:], column + end + space


def _front_matter(lines: list[str]) -> int:
    """L'ultima riga dei metadati iniziali, 0 se non ci sono: tra due `---` deve esserci una mappa YAML."""
    if lines[0].rstrip() != "---":
        return 0
    end = next((n for n, line in enumerate(lines[1:MAX_FRONT_LINES], start=1) if line.rstrip() in ("---", "...")), 0)
    if sum(map(len, lines[1:end])) > MAX_FRONT_CHARS:
        return 0
    try:
        return end + 1 if end and isinstance(options.parse("\n".join(lines[1:end])), dict) else 0
    except options.PARSE_ERRORS:
        return 0


def _label(text: str) -> str:
    return " ".join(text.casefold().split())


def _target(text: str) -> str:
    return html.unescape(_ESCAPED.sub(r"\1", text))


class _Reader:
    def __init__(self, lines: list[str]):
        self.page = Page([""] * len(lines), [""] * len(lines))
        self.lines = lines
        self.stack: list[int | None] = []  # contenitori aperti: `None` citazione, numero rientro di un elenco
        self.paragraph: list[tuple[int, str]] = []
        self.blocks: list[tuple[int, list[tuple[int, str]]]] = []  # (livello del titolo o 0, righe)
        self.defined: set[str] = set()
        self.mode, self.fence, self.opened, self.depth = "", "", 0, 0  # codice, commento o HTML aperto

    # -- blocchi
    def flush(self, level: int = 0) -> None:
        lines, self.paragraph = self.paragraph, []
        if not lines:
            return
        text = "\n".join(line for _, line in lines)
        at = above = 0  # carattere e righe già lette
        while (match := _DEFINITION.match(text, at)) and not match[1].lstrip().startswith("^"):
            if match[1].strip():
                self.defined.add(_label(match[1]))
                number = lines[above + text.count("\n", at, match.start(1))][0]
                self.page.links.append((number, _target(match[2] if match[2] is not None else match[3])))
            above += text.count("\n", at, match.end())
            at = match.end()
            if at >= len(text):
                return
        self.blocks.append((level, lines[above:]))

    def enter(self, mode: str, number: int, fence: str = "") -> None:
        self.flush()
        self.mode, self.opened, self.fence, self.depth = mode, number, fence, len(self.stack)

    def inside(self, number: int, rest: str) -> None:
        """Una riga di codice recintato, di `<pre>` o di un commento."""
        if self.mode == "comment":
            self.comment(number, rest, 0)
            return
        if self.mode == "html":
            if rest.strip():
                self.blocks[-1][1].append((number, rest.strip()))
            else:
                self.mode = ""
            return
        self.page.raw[number - 1] = ""
        if self.mode == "fence":
            mark = rest.strip(" \t")
            if len(mark) >= len(self.fence) and not mark.strip(self.fence[0]) and len(rest) - len(rest.lstrip()) < 4:
                self.mode = ""
                return
        elif _LITERAL_END.search(rest):
            self.mode = ""
        self.page.said[number - 1] = rest

    def comment(self, number: int, rest: str, start: int) -> None:
        """Salta un commento che comincia in `start` (o prima di questa riga); ciò che segue è testo."""
        while True:
            end = rest.find("-->", start)
            if end < 0:
                return
            self.mode = ""
            rest = rest[end + 3:]
            if not _COMMENT.match(rest):
                break
            self.enter("comment", number)
            start = rest.index("<!--") + 2  # `<!-->` è un commento intero
        if rest.strip():
            self.paragraph.append((number, rest.strip()))

    def open_containers(self, rest: str, matched: int, column: int) -> tuple[str, bool]:
        """(riga senza i segni di citazione e di elenco nuovi, vero se se ne è aperto uno)."""
        opened = False
        while True:
            rest = _lead(rest, column)
            depth = matched if not opened else len(self.stack)
            if depth >= MAX_DEPTH or rest.startswith("    ") or _RULE.match(rest):
                return rest, opened
            quote = _QUOTE.match(rest)
            item = None if quote else _ITEM.match(rest)
            if not quote and not item:
                return rest, opened
            if item and self.paragraph and not opened and matched == len(self.stack) and (
                    item.end() == len(rest) or item[2] and int(item[2]) != 1):
                return rest, opened  # non interrompe un paragrafo
            self.flush()
            del self.stack[depth:]
            opened = True
            if quote:
                self.stack.append(None)
                rest, column = _after_quote(rest, quote.end(), column)
                continue
            tail = _lead(rest[len(item[1]):], column + len(item[1]))
            spaces = len(tail) - len(tail.lstrip(" "))
            width = 1 if spaces >= 5 or not tail.strip() else spaces
            self.stack.append(len(item[1]) + width)
            rest, column = tail[width:], column + len(item[1]) + width

    def line(self, number: int, line: str) -> None:
        rest, matched, column = line, 0, 0
        for container in self.stack:
            rest = _lead(rest, column)
            if container is None:
                quote = _QUOTE.match(rest)
                if not quote:
                    break
                rest, column = _after_quote(rest, quote.end(), column)
            elif rest.startswith(" " * container):
                rest, column = rest[container:], column + container
            elif rest.strip():
                break
            matched += 1
        if self.mode and matched >= self.depth:
            self.inside(number, rest)
            return
        self.mode = ""
        rest = _lead(rest, column)
        if not rest.strip():
            self.flush()
            del self.stack[matched:]
            return
        rest, opened = self.open_containers(rest, matched, column)
        if not rest.strip():
            return
        lazy = not opened and matched < len(self.stack)
        code = rest.startswith("    ")
        fence = None if code else _FENCE.match(rest)
        if fence and fence[1][0] == "`" and "`" in fence[2]:
            fence = None
        heading = None if code else _HEADING.match(rest)
        rule = not code and _RULE.match(rest)
        block = not code and (_HTML.match(rest) or not self.paragraph and (tag := _TAG.match(rest.strip()))
                              and tag.end() == len(rest.strip()))
        special = not code and (block or _COMMENT.match(rest) or _LITERAL.match(rest) or _NOTE.match(rest))
        if lazy:
            if self.paragraph and not (fence or heading or rule or special):
                self.paragraph.append((number, rest.strip()))  # continua il paragrafo anche senza il segno
                return
            self.flush()
            del self.stack[matched:]
        if code and not self.paragraph:
            self.page.raw[number - 1] = ""
            self.page.said[number - 1] = rest
        elif fence:
            self.page.raw[number - 1] = ""
            self.enter("fence", number, fence[1])
        elif heading:
            self.flush()
            text = (heading[2] or "").strip()
            bare = text.rstrip("#")
            text = bare.rstrip() if bare != text and bare[-1:] in ("", " ", "\t") else text
            self.blocks.append((len(heading[1]), [(number, text)]))
        elif self.paragraph and not lazy and (underline := _UNDERLINE.match(rest)):
            self.flush(1 if underline[1][0] == "=" else 2)
        elif rule:
            self.flush()
        elif not special:
            self.paragraph.append((number, rest.strip()))
        elif block and not _LITERAL.match(rest):
            self.enter("html", number)
            self.blocks.append((-1, [(number, rest.strip())]))
        elif _COMMENT.match(rest):
            self.enter("comment", number)
            self.comment(number, rest, rest.index("<!--") + 2)
        elif _LITERAL.match(rest):
            self.enter("literal", number)
            self.inside(number, rest)
        else:
            self.flush()
            self.stack.append(4)  # i paragrafi successivi di una nota sono rientrati di 4 e non sono codice
            self.paragraph.append((number, rest[_NOTE.match(rest).end():].strip()))

    # -- testo
    def text(self, level: int, lines: list[tuple[int, str]]) -> None:
        text = "\n".join(line for _, line in lines)
        starts = [0]
        for _, line in lines:
            starts.append(starts[-1] + len(line) + 1)
        inline = _Inline(self.page, self.defined, text, lambda at: lines[bisect.bisect_right(starts, at) - 1][0])
        shown = inline.read(_HTML_TOKEN if level < 0 else _TOKEN)
        self.page.ids.update(_BRACE_ID.findall(shown))
        if level > 0:
            self.page.headings.append((lines[0][0], level, " ".join(shown.split("\n"))))
        else:
            for (number, _), said in zip(lines, shown.split("\n")):
                self.page.said[number - 1] = said.translate(_PLAIN_MARKS)

    def read(self) -> Page:
        front = _front_matter(self.lines)
        for number, line in enumerate(self.lines[front:], start=front + 1):
            self.page.raw[number - 1] = line
            self.line(number, line)
        if self.mode and self.mode != "html":
            self.page.unclosed.append((self.opened, {"fence": "Blocco di codice non chiuso", "literal": "Blocco HTML "
                                                     "di testo letterale non chiuso"}.get(self.mode, "Commento HTML non chiuso")))
        self.flush()
        for level, lines in self.blocks:
            self.text(level, lines)
        self.page.links.sort()
        return self.page


class _Inline:
    """Il testo di un blocco: aggiunge alla pagina collegamenti e ancore, restituisce ciò che si vede, con gli
    stessi a capo."""

    def __init__(self, page: Page, defined: set[str], text: str, line_of):
        self.page, self.defined, self.whole, self.line_of = page, defined, text, line_of
        self.out: list[str] = []
        self.missing: set[str] = set()  # chiusure che non ci sono più avanti: non si ricercano
        self.runs: dict[int, deque[int]] = {}
        for run in re.finditer("`+", text):
            self.runs.setdefault(len(run.group()), deque()).append(run.start())

    def skip(self, start: int, end: int) -> int:
        self.out.append("\n" * self.whole.count("\n", start, end))
        return end

    def code(self, start: int, end: int) -> None:
        self.out.append(self.whole[start:end].translate(_CODE_MARKS))

    def ticks(self, start: int, end: int) -> int:
        same = self.runs.get(end - start, deque())
        while same and same[0] < end:
            same.popleft()
        if not same:
            self.out.append(self.whole[start:end])
            return end
        self.code(end, same[0])
        return same[0] + end - start

    def close(self, name: str, regex: re.Pattern, at: int) -> re.Match | None:
        found = None if name in self.missing else regex.search(self.whole, at)
        if found is None:
            self.missing.add(name)
        return found

    def angle(self, at: int) -> int:
        """Un indirizzo tra `<>`, un commento o un tag; altrimenti il segno `<` da solo."""
        if self.whole.startswith("<!--", at):
            end = self.close("comment", re.compile("-->"), at + 2)
            if end:
                return self.skip(at, end.end())
        link = _AUTOLINK.match(self.whole, at)
        if link:
            self.page.links.append((self.line_of(at), html.unescape(link[1])))
            self.out.append(link[1])
            return link.end()
        mail = _MAIL.match(self.whole, at)
        if mail:
            self.page.links.append((self.line_of(at), "mailto:" + mail[1]))
            self.out.append(mail[1])
            return mail.end()
        tag = _TAG.match(self.whole, at)
        if tag is None:
            self.out.append("<")
            return at + 1
        name = tag[2].lower()
        if name in _CODE_END and not tag[1] and not tag[4]:
            end = self.close(name, _CODE_END[name], tag.end())
            if end:
                self.skip(at, tag.end())
                self.code(tag.end(), end.start())
                return self.skip(end.start(), end.end())
        for attribute in _ATTRIBUTES.finditer(tag[3]):
            self.attribute(at, attribute[1].lower(), html.unescape(attribute[2] or attribute[3] or attribute[4] or ""))
        return self.skip(at, tag.end())

    def attribute(self, at: int, name: str, value: str) -> None:
        if name in ("id", "name") and value:
            self.page.ids.add(value)
        elif name in ("href", "src", "poster"):
            self.page.links.append((self.line_of(at), value.strip()))
        elif name == "srcset":
            for part in re.split(r",\s+|,$", value.strip()):
                if part.strip():
                    self.page.links.append((self.line_of(at), part.split()[0]))

    def bracket(self, start: int, end: int, ours: bool) -> tuple[int, bool]:
        """(fine, vero se è un collegamento) di ciò che segue la quadra chiusa in `end - 1`; `start` è l'inizio
        del testo tra le quadre, `ours` se quelle quadre non sono precedute da una parola (`m[i][j]`)."""
        text, line = self.whole, self.line_of(start - 1)
        found = _DESTINATION.match(text, end)
        if found:
            self.page.links.append((line, _target(found[1] if found[1] is not None else found[2])))
            return found.end(), True
        own = text[start:end - 1] if end - start <= MAX_LABEL_CHARS else "["
        own = "" if "[" in own.replace("\\[", "") else own
        label = _LABEL.match(text, end)
        if label:
            name = label[1].strip() or own
            if _label(name) in self.defined:
                return label.end(), True
            if name and ours and not name.startswith("^") and not own.startswith("^"):
                self.page.broken.append((line, name, "riferimento non definito"))
                return label.end(), True
            return end, False
        if own.strip() and _label(own) in self.defined:
            return end, True
        spaced = _SPACED.match(text, end)
        if spaced and " " in spaced[1].strip():
            self.page.broken.append((line, spaced[1], "uno spazio nel percorso: non è un collegamento, si scrive "
                                                      "tra < e > o con %20"))
        return end, False

    def read(self, tokens: re.Pattern) -> str:
        text, at = self.whole, 0
        openers: list[tuple[int, bool, bool]] = []  # (inizio del testo, immagine, non preceduta da una parola)
        inactive = 0  # un collegamento non ne contiene altri: le quadre aperte prima non contano più
        while token := tokens.search(text, at):
            start, end, mark = token.start(), token.end(), token.group()
            self.out.append(text[at:start])
            at = end
            if mark[0] == "\\":
                self.out.append(mark[1])
            elif mark[0] == "&":
                self.out.append(html.unescape(mark).replace("\n", " "))
            elif mark[0] == "`":
                at = self.ticks(start, end)
            elif mark[0] == "<":
                at = self.angle(start)
            elif mark != "]":
                before = text[start - 1:start]
                openers.append((end, mark == "![", not (before.isalnum() or before in ("_", "]", ")") and before != "")))
            elif openers:
                inner, image, ours = openers.pop()
                if image or len(openers) >= inactive:
                    at, linked = self.bracket(inner, end, ours)
                    if at > end:
                        self.skip(end, at)
                    if linked and not image:
                        inactive = len(openers)
                inactive = min(inactive, len(openers))
        self.out.append(text[at:])
        return "".join(self.out)


def read(text: str) -> Page:
    return _Reader(text.split("\n")).read()


# ---------------------------------------------------------------- ancore
def _inner_underscore(match: re.Match) -> str:
    text, end = match.string, match.end()
    return match.group() if text[match.start() - 1:match.start()].isalnum() and text[end:end + 1].isalnum() else ""


def _slugs(title: str) -> tuple[str, str]:
    """L'ancora che GitHub dà a un titolo; la seconda forma tiene i trattini bassi ai bordi delle parole."""
    text = _BRACE_ID.sub("", canonical(title[:MAX_HEADING_CHARS])).strip().lower()
    text = "".join(c for c in text if c.isalnum() or c in " -_\x01" or unicodedata.category(c)[0] == "M")
    return tuple(form.replace("\x01", "_").replace(" ", "-") for form in (re.sub("_+", _inner_underscore, text), text))


def canonical(anchor: str) -> str:
    """Un'ancora da confrontare: accenti composti, senza le varianti invisibili delle emoji."""
    return unicodedata.normalize("NFC", anchor).translate(_INVISIBLE)


def anchors(page: Page) -> set[str]:
    """Le ancore dei titoli e gli `id` scritti, in forma `canonical`."""
    found = {canonical(name) for name in page.ids}
    used: set[str] = set()
    seen: dict[str, int] = {}
    for _, _, title in page.headings:
        slug, other = _slugs(title)
        count = seen.get(slug, 0)
        while (f"{slug}-{count}" if count else slug) in used:
            count += 1
        seen[slug] = count + 1
        used.add(f"{slug}-{count}" if count else slug)
        found.add(f"{other}-{count}" if count else other)
    return found | used
