"""Posta salvata in una cartella -> `messaggi.jsonl` (file 00, 16.1; decisione P1 del piano 2C).

Sola lettura: l'archivio originale non si modifica, nessun allegato si apre o si salva, nessuna
rete. Ogni file non letto finisce in `unread` col motivo e rende l'esito `not_run`; gli altri si
analizzano. Costo lineare: tetti su messaggio, intestazioni, corpo e struttura MIME."""
import base64
import codecs
import contextlib
import email
import email.header
import email.utils
import hashlib
import html
import json
import os
import quopri
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
import uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.parsers import expat

from avt import clock, inputs, options, paths, tools
from avt.errors import AvtError
from avt.ingest import Unreadable
from avt.ingest.office import _check_no_dtd, _UnsafeXml
from avt.ingest.text import decode
from avt.ignored import ignored_folder
from avt.injection import INJECTION_PATTERNS, ZERO_WIDTH, scan_text
from avt.links import is_link
from avt.locking import file_lock
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

MAX_ENTRIES = 100_000            # voci della cartella (un archivio .eml o .emlx ne ha molte)
MAX_MESSAGES = 200_000
MAX_MESSAGE_BYTES = 50 * 1024 * 1024
MAX_XML_BYTES = 100 * 1024 * 1024
MAX_MIME_COST = 20_000_000       # righe x parti multiple: il parser confronta ogni riga con tutte
MAX_BODY_CHARS = 200_000
MAX_HTML_CHARS = 2_000_000
MAX_HEADER_CHARS = 32_768
MAX_SUBJECT_CHARS = 1_000
MAX_RECIPIENTS = 500
MAX_REFERENCES = 500
MAX_ATTACHMENTS = 500
MAX_DEPTH = 20                   # parti dentro parti
MAX_NESTED = 5                   # messaggi inoltrati dentro altri
MAX_LINE_BYTES = 16 * 1024 * 1024
PST_TIMEOUT_S = 1800
COMMIT_SECONDS = 30              # ogni quanto si salva cio che e gia letto
SHOWN_UNREAD = 200
MAPPINGS = Path(__file__).resolve().parents[2] / "skills/mail-analysis/mappings"
MESSAGES = "messaggi.jsonl"
INDEX = "archivio.json"
MSG_ID = re.compile(r"MSG-\d{4,9}")
SERVICE_FILES = {"msgfilterrules.dat", "popstate.dat", "virtualfolders.dat", ".ds_store",
                 "thumbs.db", "desktop.ini"}   # accanto alla posta, senza messaggi

_ARCHIVE = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
_PREFIX = re.compile(r"\s*(re|r|rif|aw|sv|rv|fwd|fw|i|wg|tr)\s*(?:[\[(]\d{1,3}[\])]\s*)?:", re.I)
FORWARD_PREFIXES = {"fwd", "fw", "i", "wg", "tr"}
_POSTMARK = re.compile(rb"From .{0,300}\d{1,2}:\d{2}.{0,40}\b\d{4}\s*\Z")
_HEADER_LINE = re.compile(rb"[A-Za-z][\w-]{0,100}:|>From ")
_ESCAPED_FROM = re.compile(rb">+From ")
_ANY_HEADER = re.compile(rb"[A-Za-z][\w-]{0,100}:")
_FIRST_HEADER = re.compile(rb"(?:return-path|received|delivered-to|x-[\w-]{1,60}|message-id|from|date|"
                           rb"mime-version|dkim-signature|arc-[\w-]{1,60}|status):", re.I)
_MSGID = re.compile(r"<[^<>\s]{1,998}>")
# un indirizzo di posta, o il nome interno di Exchange (`/o=azienda/.../cn=anna`)
_PLAIN_ADDRESS = re.compile(r"(?=[^@]{1,256}@|/o=)[^\s<>\"()\u200b-\u200d\u2060\ufeff]{1,320}")
_ADDRESS = re.compile(r"(?<![\w.+'-])[\w.+'-]{1,64}@[\w.-]{1,255}")
_FOLD = re.compile(r"\r?\n[ \t]*|\r")
_MULTIPART = re.compile(rb"multipart/", re.I)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")
_BLANKS = re.compile(r"\n{3,}")
_PHRASE = re.compile("|".join(r"\s{1,20}".join(map(re.escape, p.split()))
                              for p in INJECTION_PATTERNS), re.I)
_KNOWN_HEADERS = {"from", "to", "date", "subject", "message-id", "received"}
_COMBINED = re.compile(r".[\u0300-\u036f\u0483-\u0487\u3099\u309a]{1,10}")
_HIDDEN = "".join(sorted(ZERO_WIDTH))
_SPLIT_WORD = re.compile(rf"[A-Za-zÀ-ÿ][{_HIDDEN}]+[A-Za-zÀ-ÿ]")
_WORD_OR_NUMBER = re.compile(r"\d+(?:[.,:/-]\d+)*|[^\W\d_]+")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
_BAD_CODECS = {"punycode", "idna"}  # costo non lineare, mai usati per un corpo
_STOPWORDS = {
    "it": {"il", "di", "che", "per", "non", "una", "sono", "della", "ti", "ciao", "con", "grazie"},
    "en": {"the", "of", "and", "for", "not", "is", "are", "you", "this", "with", "please", "to"},
    "de": {"der", "die", "und", "nicht", "ist", "ich", "sie", "mit", "das", "bitte", "wir"},
    "fr": {"le", "les", "et", "est", "pas", "vous", "nous", "pour", "une", "merci", "bonjour"},
    "es": {"el", "los", "y", "es", "para", "una", "usted", "gracias", "hola", "por", "del"},
}
_WORD = re.compile(r"[^\W\d_]+")


# --- testo ----------------------------------------------------------------------------------

def nfc(text: str) -> str:
    """Lettera e accento separati (nomi scritti da un Mac) uniti in un solo carattere."""
    return text if text.isascii() else _COMBINED.sub(
        lambda m: unicodedata.normalize("NFC", m.group()), text)


def clean_text(text: str) -> str:
    """Testo senza caratteri di controllo ne surrogati, righe rifilate, al massimo una riga vuota.
    Il separatore di firma `-- ` tiene il suo spazio: senza, sarebbe una riga qualsiasi."""
    text = _CONTROL.sub("", nfc(text).replace("\r\n", "\n").replace("\r", "\n"))
    return _BLANKS.sub("\n\n", "\n".join(line if line == "-- " else line.rstrip()
                                        for line in text.split("\n"))).strip("\n")


def subject_parts(subject: str) -> tuple[list[str], str]:
    """(prefissi di risposta o inoltro in minuscolo, oggetto normalizzato)."""
    prefixes, pos = [], 0
    while (found := _PREFIX.match(subject, pos)) is not None:
        prefixes.append(found.group(1).lower())
        pos = found.end()
    return prefixes, " ".join(subject[pos:].split()).casefold()


def language(text: str) -> str | None:
    words = [w.lower() for w in _WORD.findall(text[:3000])]
    scores = sorted(((sum(w in known for w in words), lang) for lang, known in _STOPWORDS.items()),
                    reverse=True)
    return scores[0][1] if scores[0][0] > scores[1][0] else None


_BLOCK = {"p", "blockquote", "table", "ul", "ol", "pre", "h1", "h2", "h3", "h4", "h5", "h6"}
_LINE = {"br", "div", "tr", "li", "hr", "section", "article", "header", "footer"}
_SKIP = {"script", "style", "title"}
_TAG = re.compile(r"(/?)([A-Za-z][A-Za-z0-9]{0,20})")
# solo questi `blockquote` sono citazioni: gli altri sono testo rientrato da chi scrive
_CITE = re.compile(r"""type\s?=\s?["']?cite|class\s?=\s?["']?[^"'>]{0,100}gmail_quote""", re.I)


def html_text(markup: str) -> tuple[str, str]:
    """(testo visibile con `> ` davanti alle citazioni, commenti). Un solo passaggio in avanti:
    un costrutto non chiuso vale come testo."""
    lines: list[str] = []
    current: list[str] = []
    comments: list[str] = []
    pos, size = 0, len(markup)
    quotes: list[bool] = []
    depth = 0

    def flush(blank: bool) -> None:
        text = " ".join("".join(current).split())
        current.clear()
        if text:
            lines.append("> " * min(depth, 5) + text)
        if blank and lines and lines[-1]:
            lines.append("")

    unclosed = {"-->": False, ">": False}

    def find(end: str, start: int) -> int:
        if unclosed[end]:
            return -1
        found = markup.find(end, start)
        unclosed[end] = found < 0
        return found

    while pos < size:
        start = markup.find("<", pos)
        if start < 0:
            current.append(html.unescape(markup[pos:]))
            break
        current.append(html.unescape(markup[pos:start]))
        if markup.startswith("<!--", start):
            end = find("-->", start + 4)
            if end >= 0:
                comments.append(markup[start + 4:end])
                pos = end + 3
                continue
        elif markup.startswith(("<!", "<?"), start):
            end = find(">", start)
            if end >= 0:
                pos = end + 1
                continue
        tag = _TAG.match(markup, start + 1)
        end = find(">", start) if tag else -1
        if end < 0:
            current.append("<")
            pos = start + 1
            continue
        closing, name = bool(tag.group(1)), tag.group(2).lower()
        pos = end + 1
        if name in _SKIP and not closing:
            close = re.compile(rf"</{name}", re.I).search(markup, pos)
            pos = close.start() if close else size
        elif name in _BLOCK:
            flush(True)
            if name == "blockquote" and not closing:
                quotes.append(bool(_CITE.search(markup, start, min(end, start + 2000))))
                depth += quotes[-1]
            elif name == "blockquote" and quotes:
                depth -= quotes.pop()
        elif name in _LINE:
            flush(False)
        elif name in ("td", "th"):
            current.append(" ")
    flush(False)
    return "\n".join(lines), "\n".join(comments)


def _decode_body(data: bytes, charset: str | None) -> tuple[str, bool]:
    """(testo, codifica indovinata)."""
    if charset:
        try:
            name = codecs.lookup(charset).name
            if name == "iso8859-1":   # come i programmi di posta: 0x80-0x9f sono € e virgolette
                with contextlib.suppress(UnicodeDecodeError):
                    return data.decode("cp1252"), False
            if name not in _BAD_CODECS:
                return data.decode(charset), False
        except (LookupError, ValueError, TypeError):  # ignota, sbagliata o con un byte nullo
            pass
    text, encoding, _ = decode(data)
    return text, bool(charset) or not data.isascii() or encoding == "utf-16"


def _header(raw: str, limit: int = MAX_HEADER_CHARS) -> str:
    """Intestazione su una riga, con i byte a 8 bit letti come UTF-8 o cp1252."""
    text = _FOLD.sub(" ", raw[:limit])
    if not text.isascii():
        text = decode(text.encode("utf-8", "surrogateescape"))[0]
    return text.strip()


def _words(text: str) -> str:
    """`=?utf-8?Q?...?=` decodificato; una parola codificata male resta com'e."""
    if "=?" in text:
        try:
            out = []
            for chunk, charset in email.header.decode_header(text):
                if isinstance(chunk, str):
                    out.append(chunk)
                elif charset is None:
                    out.append(chunk.decode("raw-unicode-escape", "replace"))
                else:
                    out.append(_decode_body(chunk, charset)[0])
            text = "".join(out)
        except (email.errors.HeaderParseError, ValueError):
            pass
    return " ".join(_CONTROL.sub("", text).split())


def addresses(values: list[str], warnings: list[str]) -> list[dict]:
    """`[{name, address}]` da intestazioni gia su una riga."""
    out: list[dict] = []
    for value in values:
        if not value.strip():
            continue
        try:
            pairs = email.utils.getaddresses([value])
        except (RecursionError, ValueError, IndexError):
            pairs = []
        pairs = [(name, addr) for name, addr in pairs if name or addr]
        if len(pairs) == 1 and "@" not in pairs[0][1] and not pairs[0][1].startswith("/"):
            pairs = [(value, "")]  # testo libero: `getaddresses` ne toglierebbe gli spazi
        if not pairs:  # intestazione malformata: solo gli indirizzi riconoscibili
            _warn(warnings, "addresses_unparsed")
            pairs = [("", m) for m in _ADDRESS.findall(value)] or [(value, "")]
        for name, addr in pairs:
            if len(out) >= MAX_RECIPIENTS:
                _warn(warnings, "recipients_truncated")
                return out
            name, addr = _words(name), _words(addr).lower()
            if not _PLAIN_ADDRESS.fullmatch(addr):  # testo libero: vale come nome, non come indirizzo
                name, addr = f"{name} {addr}".strip(), ""
            out.append({"name": name, "address": addr})
    return out


# --- pulizia di ogni testo scelto dal mittente ----------------------------------------------

# Campi con una forma controllata, che servono a riconoscere e unire i messaggi: si scansionano ma
# non si riscrivono. Ogni altro testo della riga, anche di un campo aggiunto domani, si pulisce.
_IDENTIFIERS = {"id", "source_format", "sha256", "message_id", "in_reply_to", "references",
                "conversation_index", "date", "address", "language", "parse_warnings",
                "forwarded_in", "fingerprint", "merged_sha256"}
_LIMITS = {"subject": MAX_SUBJECT_CHARS,
           "subject_normalized": MAX_SUBJECT_CHARS, "source_file": 1_000}


def safe_text(text: str, limit: int = 255) -> str:
    """Testo di un mittente su una riga, da stampare o salvare: prima si coprono le credenziali,
    poi si taglia."""
    flat = _CONTROL.sub("", nfc(text[:limit + 4_000]).replace("\n", " ").replace("\t", " "))
    return clip(redact(flat), limit)


def _texts(node, key: str = ""):
    """(contenitore, posizione, chiave, testo) di ogni testo della riga."""
    pairs = node.items() if isinstance(node, dict) else enumerate(node)
    for at, value in list(pairs):
        name = at if isinstance(at, str) else key
        if isinstance(value, str):
            yield node, at, name, value
        elif isinstance(value, (dict, list)):
            yield from _texts(value, name)


def safe_row(row: dict, hidden: list[str]) -> str | None:
    """Unico passaggio per tutti i testi di una riga: li pulisce sul posto e ritorna l'estratto
    del primo testo che sembra un'istruzione (anche tra i testi nascosti, che non si salvano)."""
    warnings = row["parse_warnings"]
    found = list(_texts(row))
    free = [entry for entry in found if entry[2] not in _IDENTIFIERS]
    short = "\n".join(value for _, _, name, value in free if name != "body_new")
    dirty = redact(short) != short   # una sola passata se non c'e nulla da coprire
    masked = dirty
    for node, at, name, value in free:
        limit = MAX_BODY_CHARS if name == "body_new" else _LIMITS.get(name, 255)
        if name == "body_new":
            text = value[:limit + 4_000]
            clean = redact(text)
            masked = masked or clean != text
            node[at] = clean[:limit]
            if len(value) > limit:
                _warn(warnings, "body_truncated")
        elif dirty:
            node[at] = safe_text(value, limit)
        else:
            node[at] = clip(_CONTROL.sub("", nfc(value).replace("\n", " ").replace("\t", " ")), limit)
    if masked:
        _warn(warnings, "credentials_masked")
    texts = [value[:MAX_HTML_CHARS] for _, _, _, value in found]
    return _suspect("\0".join([*texts, *hidden]))


def _suspect(text: str) -> str | None:
    """Estratto breve, con dati personali e credenziali coperti, del primo testo sospetto. I
    caratteri a larghezza zero contano solo se spezzano una parola o nascondono una frase: emoji
    e newsletter li usano di continuo."""
    split = _SPLIT_WORD.search(text)
    text = text.translate(dict.fromkeys(map(ord, _HIDDEN))) if not text.isascii() else text
    found = _PHRASE.search(text)
    if not found:
        return "parola spezzata da caratteri invisibili" if split else None
    at = found.start()
    window = redact(" ".join(text[max(0, at - 20):at + 200].replace("\0", " ").split()))
    hits = [f.excerpt for f in scan_text(window) if f.kind == "injection"]
    return clip(hits[0]) if hits else "frase spezzata"


def _warn(warnings: list[str], code: str) -> None:
    if code not in warnings:
        warnings.append(code)


# --- date -----------------------------------------------------------------------------------

def _valid(when: datetime) -> bool:
    return 1971 <= when.year <= 2100


def parse_date(text: str, fmt: str = "rfc2822", tz: timezone | None = None
               ) -> tuple[datetime | None, bool]:
    """(data con fuso o `None`, fuso mancante). Senza fuso dichiarato vale UTC."""
    try:
        if fmt == "rfc2822":
            when = email.utils.parsedate_to_datetime(text[:200])
        elif fmt == "iso":
            when = datetime.fromisoformat(re.sub(r"[zZ]\Z", "+00:00", text.strip()[:60]))
        else:
            when = datetime.strptime(text.strip()[:200], fmt)
        if not _valid(when):
            return None, False
        naive = when.utcoffset() is None
        if naive:
            when = when.replace(tzinfo=tz or timezone.utc)
        when.astimezone(timezone.utc)
        return when, naive and tz is None
    except (ValueError, TypeError, IndexError, OverflowError):
        return None, False


# --- mappature XML --------------------------------------------------------------------------

_FIELDS = {"from", "from_name", "to", "cc", "date", "subject", "message_id", "in_reply_to",
           "references", "conversation_index", "body", "body_html", "attachments"}
_PATH = re.compile(r"[\w.-]{1,100}(?:/[\w.-]{1,100}){0,9}(?:/@[\w.-]{1,100})?|@[\w.-]{1,100}")
_OFFSET = re.compile(r"([+-])(0\d|1[0-4]):([0-5]\d)")


def bundled_mappings() -> list[str]:
    return sorted(p.stem for p in MAPPINGS.glob("*.yaml"))


def load_mapping(root: Path, arg: str) -> dict:
    """Mappatura controllata: un nome di quelle fornite, o un file YAML dentro la radice."""
    if arg in bundled_mappings():
        text = (MAPPINGS / f"{arg}.yaml").read_text(encoding="utf-8")
    else:
        text = inputs.read_text(root, arg, label="mappatura XML", missing_code="INPUT_NOT_FOUND")[1]
    data = options.parse_yaml_map(text, clip(arg))

    def bad(message: str) -> AvtError:
        return AvtError("INPUT_INVALID", f"mappatura {clip(arg)}: {message}", status="fail")

    unknown = [k for k in data if k not in _FIELDS | {"message", "date_format", "timezone"}]
    if unknown:
        raise bad(f"chiave sconosciuta: {clip(unknown[0])}")
    if any(not isinstance(v, str) for v in data.values()):
        raise bad("ogni valore deve essere un testo")
    for key in ("message", "from", "date", "subject"):
        if key not in data:
            raise bad(f"manca '{key}'")
    if "body" not in data and "body_html" not in data:
        raise bad("manca 'body' o 'body_html'")
    for key in (_FIELDS | {"message"}) & set(data):
        if not _PATH.fullmatch(data[key]) or (key == "message" and "@" in data[key]):
            raise bad(f"percorso non valido in '{key}': servono nomi di tag separati da /, con "
                      "@attributo solo alla fine")
    fmt = data.setdefault("date_format", "iso")
    if fmt not in ("iso", "rfc2822") and "%" not in fmt:
        raise bad("date_format: iso, rfc2822 o un formato come %d/%m/%Y %H:%M")
    offset = _OFFSET.fullmatch(data.get("timezone", "+00:00"))
    if not offset:
        raise bad("timezone: serve uno scostamento come +02:00")
    delta = timedelta(hours=int(offset[2]), minutes=int(offset[3]))
    data["_tz"] = (timezone(-delta if offset[1] == "-" else delta) if "timezone" in data else None)
    return data


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _select(element, path: str) -> list[str]:
    """Testi (o attributi) che il percorso trova sotto `element`."""
    *steps, last = path.split("/")
    if not last.startswith("@"):
        steps.append(last)
    found = [element]
    for step in steps:
        found = [child for el in found for child in el if _local(child.tag) == step]
    if last.startswith("@"):
        name = last[1:]
        return [v for el in found for k, v in el.attrib.items() if _local(k) == name]
    return ["".join(el.itertext()).strip() for el in found]


def _outermost(root, found: list) -> list:
    """Gli elementi di `found` che non stanno dentro un altro, nell'ordine del documento."""
    wanted, out, stack = set(found), [], [root]
    while stack:
        element = stack.pop()
        if element in wanted:
            out.append(element)
        else:
            stack.extend(reversed(element))
    return out


# --- messaggi -------------------------------------------------------------------------------

def _references(text: str) -> list[str]:
    return _MSGID.findall(text[-MAX_HEADER_CHARS:])[-MAX_REFERENCES:]


def _one_id(text: str) -> str | None:
    found = _MSGID.search(text[:MAX_HEADER_CHARS])
    if found:
        return found.group()
    bare = text.split()
    return f"<{bare[0][:900]}>" if bare and "@" in bare[0] else None


def _attachment(name, data) -> dict:
    name = _words(_header(str(name or ""))).replace("\\", "/").rsplit("/", 1)[-1]
    out = {"name": name or "(senza nome)", "size": None, "sha256": None}
    if isinstance(data, (bytes, bytearray)):
        out.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    return out


def _is_index(index: str) -> bool:
    """Indice di Outlook: 22 byte e 5 per ogni risposta."""
    try:
        size = len(base64.b64decode(index, validate=True))
    except ValueError:
        return False
    return size >= 22 and (size - 22) % 5 == 0


def _only_in(text: str, known: list[str]) -> list[str]:
    """Righe di `text` con parole che in `known` mancano o non stanno una accanto all'altra."""
    grams = {tuple(known[i:i + n]) for n in (1, 2, 3) for i in range(len(known) - n + 1)}
    out = []
    for line in text.split("\n"):
        found = _WORD_OR_NUMBER.findall(_URL.sub(" ", line).lower())
        size = min(3, len(found))
        if size and any(tuple(found[i:i + size]) not in grams for i in range(len(found) - size + 1)):
            out.append(line)
    return out


class _Parts:
    """Corpo, allegati e messaggi interni raccolti da un messaggio."""

    def __init__(self):
        self.hidden: list[str] = []
        self.attachments: list[dict] = []
        self.nested: list = []
        self.warnings: list[str] = []

    def html(self, markup: str) -> str:
        if len(markup) > MAX_HTML_CHARS:
            _warn(self.warnings, "body_truncated")
        text, comments = html_text(markup[:MAX_HTML_CHARS])
        self.hidden.append(comments)
        return text

    def attach(self, name, data) -> None:
        if len(self.attachments) >= MAX_ATTACHMENTS:
            _warn(self.warnings, "attachments_truncated")
            return
        item = _attachment(name, data)
        self.attachments.append(item)
        if item["name"].lower() == "winmail.dat":
            _warn(self.warnings, "winmail_dat")

    def choose(self, plain: str, rich: str) -> str:
        """Tra le due versioni di un messaggio vale il testo semplice, se dice le stesse cose."""
        if not plain or not rich:
            return plain or rich
        words = [_WORD_OR_NUMBER.findall(_URL.sub(" ", t).lower()) for t in (plain, rich)]
        sets = [set(w) for w in words]
        new = sets[1] - sets[0]
        # di base il testo semplice; l'HTML se dice molto di piu
        other = len(new) >= 3 and len(new) > 0.3 * len(sets[1])
        base, extra = (rich, plain) if other else (plain, rich)
        lines = _only_in(extra, words[other])
        numbers = [{w for w in x if w[0].isdigit()} for x in sets]
        if lines or numbers[0] != numbers[1] or _only_in(base, words[not other]):
            _warn(self.warnings, "alternative_differs")
        if not lines:
            return base
        label = "testo semplice" if other else "HTML"
        return f"{base}\n\n[solo nella versione {label}]\n" + "\n".join(lines)

    def inner(self, part, message):
        """Messaggio inoltrato; se la parte e codificata il parser ne ha letto solo il testo cifrato."""
        coding = str(part.get("content-transfer-encoding", "")).strip().lower()
        text = message.get_payload()
        if coding not in ("base64", "quoted-printable") or not isinstance(text, str) \
                or _KNOWN_HEADERS & {k.lower() for k in message.keys()}:
            return message
        raw = text.encode("ascii", "surrogateescape")
        try:
            return _parse_mime(base64.b64decode(raw) if coding == "base64" else quopri.decodestring(raw))
        except (Unreadable, ValueError):
            _warn(self.warnings, "part_unreadable")
            return message

    def mime(self, part, depth: int = 0) -> str:
        """Testo di una parte MIME; allegati e messaggi interni si raccolgono a lato."""
        if depth > MAX_DEPTH:
            _warn(self.warnings, "structure_too_deep")
            return ""
        kind = part.get_content_type()
        payload = part.get_payload()
        if kind == "message/rfc822" and isinstance(payload, list):
            self.nested += [self.inner(part, m) for m in payload[:1]]
            return ""
        if isinstance(payload, list):
            if kind == "multipart/encrypted":
                _warn(self.warnings, "encrypted")
            if kind != "multipart/alternative":
                texts = [self.mime(child, depth + 1) for child in payload]
                return "\n\n".join(t for t in texts if t.strip())
            texts = [(child.get_content_type() == "text/plain", self.mime(child, depth + 1))
                     for child in payload]
            texts = [t for t in texts if t[1].strip()]
            return self.choose(next((t for plain, t in texts if plain), ""),
                               next((t for plain, t in reversed(texts) if not plain), ""))
        try:
            name = part.get_filename()
        except (LookupError, ValueError, TypeError):
            name = "(nome illeggibile)"
        try:
            data = part.get_payload(decode=True) or b""
        except (ValueError, LookupError, AssertionError):
            data = b""
            _warn(self.warnings, "part_unreadable")
        if kind in ("application/pkcs7-mime", "application/x-pkcs7-mime"):
            _warn(self.warnings, "encrypted")
        attached = name or part.get_content_disposition() == "attachment"
        if attached or kind not in ("text/plain", "text/html"):
            self.attach(name or f"({kind.replace('/', ' ')})", data)
            return ""
        try:
            charset = part.get_content_charset()
        except (LookupError, ValueError, TypeError):
            charset = "?"
        text, guessed = _decode_body(data, charset)
        if guessed:
            _warn(self.warnings, "encoding_guessed")
        return self.html(text) if kind == "text/html" else text


def _parse_mime(raw: bytes):
    """Messaggio MIME; `Unreadable` se non lo e o se costerebbe troppo analizzarlo."""
    raw = raw.removeprefix(codecs.BOM_UTF8).lstrip(b"\r\n")
    if raw.count(b"\n") * (1 + len(_MULTIPART.findall(raw))) > MAX_MIME_COST:
        raise Unreadable("FILE_TOO_LARGE", "struttura MIME troppo complessa",
                         "Struttura MIME troppo complessa: messaggio non letto")
    msg = email.message_from_bytes(raw)
    if not _KNOWN_HEADERS & {k.lower() for k in msg.keys()}:
        raise Unreadable("FILE_DAMAGED", "nessuna intestazione di posta",
                         "Il file non contiene un messaggio di posta riconoscibile")
    return msg


def _mime_fields(msg) -> dict:
    """Campi grezzi di un messaggio MIME, nella forma che `_Batch.add` si aspetta."""
    heads: dict[str, str] = {}
    for key, value in msg.raw_items():
        heads.setdefault(key.lower(), str(value))
    parts = _Parts()
    body = parts.mime(msg)
    status = heads.get("x-mozilla-status", "").strip()[:8]
    if (re.fullmatch(r"[0-9a-fA-F]{4}", status) and int(status, 16) & 8) \
            or re.search(r"\b(?:trash|cestino)\b", heads.get("x-gmail-labels", "")[:1000], re.I):
        _warn(parts.warnings, "deleted_in_client")
    if any(len(heads.get(k, "")) > MAX_HEADER_CHARS for k in ("from", "to", "cc")):
        _warn(parts.warnings, "recipients_truncated")
    when, naive = parse_date(_header(heads.get("date", ""))) if "date" in heads else (None, False)
    return {
        "message_id": heads.get("message-id", ""), "in_reply_to": heads.get("in-reply-to", ""),
        "references": heads.get("references", ""), "index": heads.get("thread-index", ""),
        "date": when, "naive": naive, "subject": _words(_header(heads.get("subject", ""))),
        "from": [_header(heads.get("from", ""))], "to": [_header(heads.get("to", ""))],
        "cc": [_header(heads.get("cc", ""))], "body": body, "parts": parts}


def _msg_fields(msg) -> dict:
    """Campi di un `.msg` aperto con extract-msg."""
    parts = _Parts()
    body = getattr(msg, "body", None) or ""
    markup = getattr(msg, "htmlBody", None)
    if not body.strip() and markup:
        body = parts.html(decode(markup)[0] if isinstance(markup, bytes) else str(markup))
    for item in getattr(msg, "attachments", None) or []:
        data = getattr(item, "data", None)
        if hasattr(data, "subject") and hasattr(data, "body"):
            parts.nested.append(data)
        else:
            parts.attach(getattr(item, "longFilename", None) or getattr(item, "shortFilename", None),
                         data)
    header = getattr(msg, "header", None)

    def head(name: str) -> str:
        return str(header.get(name) or "") if header is not None else ""

    index = head("Thread-Index")
    if not index:
        try:
            raw = msg.getStream("__substg1.0_00710102")
        except Exception:  # noqa: BLE001 - proprieta facoltativa, manca in molte versioni
            raw = None
        index = base64.b64encode(raw).decode() if isinstance(raw, bytes) else ""
    when = getattr(msg, "date", None)
    if isinstance(when, datetime):
        when, naive = parse_date(when.isoformat(), "iso")
    else:
        when, naive = parse_date(str(when)) if when else (None, False)
    return {
        "message_id": str(getattr(msg, "messageId", None) or head("Message-ID")),
        "in_reply_to": str(getattr(msg, "inReplyTo", None) or head("In-Reply-To")),
        "references": head("References"), "index": index, "date": when, "naive": naive,
        "subject": " ".join(str(getattr(msg, "subject", None) or "").split()),
        "from": [_header(str(getattr(msg, "sender", None) or ""))],
        "to": _header(str(getattr(msg, "to", None) or "")).split(";"),
        "cc": _header(str(getattr(msg, "cc", None) or "")).split(";"), "body": body, "parts": parts}


def _xml_fields(element, mapping: dict) -> dict:
    def values(key: str) -> list[str]:
        return _select(element, mapping[key]) if key in mapping else []

    def first(key: str) -> str:
        return next(iter(values(key)), "")

    parts = _Parts()
    body = "\n\n".join(values("body"))
    if not body.strip():
        body = "\n\n".join(parts.html(m) for m in values("body_html"))
    for name in values("attachments"):
        parts.attach(name, None)
    when, naive = parse_date(first("date"), mapping["date_format"], mapping["_tz"])
    sender, name = _header(first("from")), _header(first("from_name"))
    return {
        "message_id": first("message_id"), "in_reply_to": first("in_reply_to"),
        "references": " ".join(values("references")), "index": first("conversation_index"),
        "date": when, "naive": naive, "subject": " ".join(first("subject").split()),
        "from": [email.utils.formataddr((name, sender)) if name and name.isascii()
                 and "@" in sender else sender], "from_name": name,
        "to": [v for t in values("to") for v in _header(t).split(";")],
        "cc": [v for t in values("cc") for v in _header(t).split(";")], "body": body,
        "parts": parts}


# --- mbox -----------------------------------------------------------------------------------

def _mbox(handle, odd: list[int]):
    """`(numero, riga From, byte | None)` per messaggio; `None` se oltre il tetto. Un separatore
    e una riga `From ... ora ... anno` seguita da un'intestazione, dopo una riga vuota o con
    un'intestazione tipica: una frase del corpo che inizia con "From" non divide il messaggio.
    In `odd` i messaggi che contengono una riga simile non usata come separatore."""
    number, postmark, size = 0, None, 0
    chunks: list[bytes] | None = []
    held, at_start = None, True
    blank = before = True      # la riga precedente, e quella prima di `held`, sono vuote
    similar = False

    def keep(line: bytes) -> None:
        nonlocal chunks, size
        size += len(line)
        if size > MAX_MESSAGE_BYTES:
            chunks = None
        elif chunks is not None:
            chunks.append(line)

    while True:
        line = handle.readline(1 << 20)
        if held is not None:
            header = _HEADER_LINE.match(line)
            if header and (postmark is None or before or held.startswith(b"From - ")
                           or _FIRST_HEADER.match(line)):
                if postmark is not None:
                    yield number, postmark, None if chunks is None else b"".join(chunks)
                number, postmark, chunks, size = number + 1, held, [], 0
            elif postmark is None:
                break
            else:
                keep(held)
                if header:
                    odd.append(number)
            held = None
        elif similar and _ANY_HEADER.match(line):
            odd.append(number)
        similar = False
        if not line:
            break
        if at_start and line.startswith(b"From ") and _POSTMARK.match(line):
            held, before = line, blank
        elif postmark is None and line.strip():
            break  # il file non comincia con un separatore
        else:
            similar = at_start and line.startswith(b"From ")
            keep(line[1:] if at_start and _ESCAPED_FROM.match(line) else line)
        at_start = line.endswith(b"\n")
        blank = not line.strip()
    if postmark is None:
        raise Unreadable("FILE_DAMAGED", "nessun separatore mbox",
                         "Il file non comincia con un separatore mbox valido")
    yield number, postmark, None if chunks is None else b"".join(chunks)


# --- lotto ----------------------------------------------------------------------------------

def _weight(row: dict) -> tuple[bytes, int, frozenset]:
    """(impronta del testo senza spazi, sua lunghezza, allegati): dice se due copie sono uguali."""
    text = "".join(row.get("body_original", row["body_new"]).split())
    return (hashlib.sha256(text.encode("utf-8", "replace")).digest()[:16], len(text),
            frozenset((a["name"], a.get("sha256")) for a in row["attachments"]))


class _Batch:
    def __init__(self, target: Path, mapping: dict | None, since: date | None,
                 until: date | None, resume: bool = False):
        self.path, self.mapping, self.since, self.until = target, mapping, since, until
        self.details = CappedDetails()
        self.unread: list[dict] = []
        self.ignored: list[str] = []
        self.resume = resume           # i messaggi gia in archivio furono letti con questo periodo
        self.separators: list[dict] = []
        self.previous: dict[str, list[dict]] = {}   # non letti dentro messaggi gia in archivio
        self.deleted = self.outside = 0
        self.saved = time.monotonic()
        self.on_save = lambda: None
        self.formats: dict[str, int] = {}
        self.added = self.total = self.duplicates = self.filtered = 0
        self.first = self.last = None
        self.number = 0
        self.shas: dict[str, str] = {}      # impronta -> ID del messaggio
        self.prints: dict[str, str] = {}
        self.by_id: dict[str, list] = {}
        self.carriers: set[str] = set()  # messaggi che ne contengono altri inoltrati
        self.out = None
        self.tmp = temporary(target)
        if target.exists():
            for row in read_rows(target):
                self._remember(row)
                self.outside += self._outside(row)
                self.number = max(self.number, int(row["id"][4:]))

    def _remember(self, row: dict) -> None:
        self.total += 1
        self.shas.update((sha, row["id"]) for sha in [row["sha256"], *row["merged_sha256"]])
        self.prints[row["fingerprint"]] = row["id"]
        if row["forwards"]:
            self.carriers.add(row["id"])
        if row["forwarded_in"]:  # archivi scritti prima del campo `forwards`
            self.carriers.add(row["forwarded_in"])
        if row["message_id"]:
            self.by_id.setdefault(row["message_id"], []).append(
                (row["from"]["address"], row["subject_normalized"], row["id"], _weight(row)))
        when = clock.parse_iso(row["date"])
        self.first = min(self.first or when, when)
        self.last = max(self.last or when, when)

    def _outside(self, row: dict) -> bool:
        day = clock.parse_iso(row["date"]).date()
        return "date_estimated" not in row["parse_warnings"] and bool(
            (self.since and day < self.since) or (self.until and day > self.until))

    def save(self) -> None:
        """Tra un messaggio e l'altro: ogni tanto si salva, cosi un'interruzione non perde tutto."""
        if time.monotonic() - self.saved >= COMMIT_SECONDS and self.out:
            self.commit()
            self.on_save()
            self.saved = time.monotonic()

    def skip(self, label: str, code: str, reason: str, message: str) -> None:
        name = safe_text(label, 500)
        self.unread.append({"file": name, "code": code, "reason": clip(reason)})
        self.details.add(Detail(code, "warning", safe_text(message, 400), clip(name)))

    def _room(self) -> None:
        if self.total >= MAX_MESSAGES:
            raise Unreadable("TRUNCATED", "troppi messaggi nell'archivio",
                             f"Oltre {MAX_MESSAGES} messaggi: da qui in poi non letto")

    # un file della cartella (o uno estratto da readpst, con il suo `fmt`)
    def file(self, path: Path, info: os.stat_result, label: str, fmt: str | None = None) -> None:
        kind = path.suffix.lower().lstrip(".")
        mtime = info.st_mtime
        try:
            self._room()
            if kind == "mbox" or (kind not in ("eml", "emlx", "msg", "xml", "pst", "ost")
                                  and self._looks_mbox(path)):
                self._read_mbox(path, label, fmt or "mbox", mtime)
            elif kind in ("eml", "emlx"):
                raw = self._bytes(path, MAX_MESSAGE_BYTES)
                if kind == "emlx":
                    raw = self._emlx(raw)
                self._message(raw, label, fmt or kind, _from_timestamp(mtime))
            elif kind == "msg":
                self._read_msg(path, label, mtime)
            elif kind == "xml":
                self._read_xml(path, label, mtime)
            elif kind in ("pst", "ost"):
                self._read_pst(path, label, kind)
            else:
                raise Unreadable("FORMAT_UNSUPPORTED", "formato non supportato",
                                 f"Formato non supportato: .{clip(kind, 20) or '(nessuna estensione)'}")
        except Unreadable as exc:
            self.skip(label, exc.code, exc.reason, exc.message)
        except AvtError:
            raise
        except (OSError, *_DAMAGE) as exc:
            self._damaged(label, exc)

    def _damaged(self, label: str, exc: BaseException | None) -> None:
        kind = type(exc).__name__
        # solo tipo e posizioni: il messaggio dell'eccezione puo contenere testo della posta
        while exc is not None:
            print(f"{type(exc).__name__} in {clip(safe_text(label, 500))}", file=sys.stderr)
            for frame in traceback.extract_tb(exc.__traceback__)[-20:]:
                print(f"  {Path(frame.filename).name}:{frame.lineno} {frame.name}", file=sys.stderr)
            exc = exc.__cause__ or exc.__context__
        self.skip(label, "FILE_DAMAGED", "file danneggiato o non leggibile",
                  f"File danneggiato o non leggibile ({kind})")

    @staticmethod
    def _looks_mbox(path: Path) -> bool:
        """Le cartelle di Thunderbird e di Apple Mail sono mbox senza estensione."""
        with open(path, "rb") as handle:
            return bool(_POSTMARK.match(handle.readline(1000)))

    @staticmethod
    def _bytes(path: Path, limit: int) -> bytes:
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            raise Unreadable("FILE_TOO_LARGE", "file troppo grande",
                             f"File oltre {limit // 2**20} MB: non letto")
        return data

    @staticmethod
    def _emlx(raw: bytes) -> bytes:
        head, _, rest = raw.partition(b"\n")
        count = head.strip()
        if not (count.isdigit() and len(count) < 12 and int(count) <= len(rest)):
            raise Unreadable("FILE_DAMAGED", "lunghezza emlx non valida",
                             "La prima riga del file .emlx non e la lunghezza del messaggio")
        return rest[:int(count)]

    def _message(self, raw: bytes, label: str, fmt: str, fallback: datetime) -> None:
        self.save()
        sha = hashlib.sha256(raw).hexdigest()
        if self.resume and sha in self.shas:  # gia letto, con i messaggi che contiene
            self.duplicates += 1
            for item in self.previous.pop(safe_text(label, 500), ()):  # cio che allora non si lesse
                self.unread.append(item)
                self.details.add(Detail(item["code"], "warning", item["reason"], clip(item["file"])))
            return
        self.add(_mime_fields(_parse_mime(raw)), label, fmt, sha, fallback)

    def _read_mbox(self, path: Path, label: str, fmt: str, mtime: float) -> None:
        with open(path, "rb", buffering=1 << 20) as handle:
            odd: list[int] = []
            for number, postmark, raw in _mbox(handle, odd):
                where = f"{label}#{number}"
                self._room()
                if raw is None:
                    self.skip(where, "FILE_TOO_LARGE", "messaggio troppo grande",
                              f"Messaggio oltre {MAX_MESSAGE_BYTES // 2**20} MB: non letto")
                    continue
                stamp = postmark.decode("latin-1").split(None, 2)[2:]
                when = parse_date(stamp[0])[0] if stamp else None
                try:
                    self._message(raw, where, fmt, when or _from_timestamp(mtime))
                except Unreadable as exc:
                    self.skip(where, exc.code, exc.reason, exc.message)
                except _DAMAGE as exc:
                    self._damaged(where, exc)
        if odd:
            self.separators.append({"file": safe_text(label, 500), "count": len(odd)})
            self.details.add(Detail(
                "MBOX_SEPARATOR_SUSPECT", "warning", f"{len(odd)} righe `From ` seguite da "
                "intestazioni ma non usate come separatore: due messaggi possono essere uniti in uno "
                f"(numeri {', '.join(map(str, odd[:10]))})", safe_text(label)))

    def _read_msg(self, path: Path, label: str, mtime: float) -> None:
        try:
            import extract_msg
        except ImportError:
            raise Unreadable("LIB_MISSING", "libreria mancante: extract-msg",
                             "Per i file .msg serve il pacchetto extract-msg (requirements.txt "
                             "della skill document-ingestion)") from None
        raw = self._bytes(path, MAX_MESSAGE_BYTES)
        try:
            msg = extract_msg.openMsg(str(path))
            try:
                self.add(_msg_fields(msg), label, "msg", hashlib.sha256(raw).hexdigest(),
                         _from_timestamp(mtime), _msg_fields)
            finally:
                msg.close()
        except (OSError, AvtError):
            raise
        except Exception as exc:  # noqa: BLE001 - la libreria solleva errori propri
            self._damaged(label, exc)

    def _read_xml(self, path: Path, label: str, mtime: float) -> None:
        if self.mapping is None:
            raise Unreadable("FORMAT_UNSUPPORTED", "XML senza mappatura",
                             "Per un file .xml serve --xml-mapping")
        data = self._bytes(path, MAX_XML_BYTES)
        try:
            _check_no_dtd(data)
        except _UnsafeXml:
            raise Unreadable("UNSAFE_XML", "XML con DTD o entita non ammesse",
                             "XML con DTD o dichiarazioni di entita: non letto") from None
        first, _, rest = self.mapping["message"].partition("/")
        root = ET.fromstring(data)
        found = [el for el in root.iter() if _local(el.tag) == first]
        for step in rest.split("/") if rest else []:
            found = [child for el in found for child in el if _local(child.tag) == step]
        if not found:
            raise Unreadable("FORMAT_UNSUPPORTED", "la mappatura non trova messaggi",
                             "La mappatura XML non trova nessun messaggio in questo file")
        total = len(found)
        found = _outermost(root, found)
        if len(found) < total:  # letti a parte ripeterebbero ogni volta tutto cio che contengono
            self.skip(label, "FILE_SKIPPED", f"{total - len(found)} messaggi XML dentro altri messaggi",
                      f"{total - len(found)} messaggi XML dentro altri messaggi: non letti")
        for number, element in enumerate(found, 1):
            self._room()
            self.save()
            fields = _xml_fields(element, self.mapping)
            if not (fields["from"][0] or fields["body"].strip() or fields["subject"]):
                self.skip(f"{label}#{number}", "FORMAT_UNSUPPORTED", "la mappatura non trova i campi",
                          "Messaggio senza mittente, oggetto e corpo: controllare la mappatura")
                continue
            key = json.dumps([fields[k] for k in ("message_id", "in_reply_to", "references", "index",
                                                  "subject", "from", "from_name", "to", "cc", "body")]
                             + [str(fields["date"]), [a["name"] for a in fields["parts"].attachments]])
            self.add(fields, f"{label}#{number}", "xml", hashlib.sha256(key.encode()).hexdigest(),
                     _from_timestamp(mtime))

    def _read_pst(self, path: Path, label: str, kind: str) -> None:
        if tools.which("readpst") is None:
            raise Unreadable("PST_TOOL_MISSING", "readpst non installato",
                             "Per i file .pst e .ost serve readpst (pacchetto pst-utils o libpst)")
        with tempfile.TemporaryDirectory(prefix="avt-pst-") as tmp:
            work = Path(tmp)
            run = tools.run(["readpst", "-q", "-e", "-t", "e", "-o", str(work), str(path)], work,
                            PST_TIMEOUT_S)
            if run.timed_out:
                raise Unreadable("TOOL_TIMEOUT", "readpst fuori tempo", "readpst fuori tempo")
            if run.returncode != 0:
                raise Unreadable("TOOL_ERROR", "readpst non riuscito",
                                 "readpst non riuscito: " + clip(redact(run.stderr)))
            self.files(*_walk(work, label + "!/"), kind)

    def files(self, found: list, skipped: list[Detail], fmt: str | None = None) -> None:
        for item in skipped:
            self.skip(item.where or ".", item.code, item.message, item.message)
        for path, info, label in found:
            name = path.name.lower()
            if name in SERVICE_FILES or name.endswith(".msf") \
                    or (not info.st_size and path.suffix.lower() in ("", ".mbox")):
                self.ignored.append(safe_text(label, 500))  # indice, impostazioni o cartella vuota
            else:
                self.file(path, info, label, fmt)

    def add(self, fields: dict, label: str, fmt: str, sha: str, fallback: datetime,
            reader=_mime_fields, parent: str | None = None, depth: int = 0) -> None:
        """Aggiunge un messaggio, poi quelli inoltrati dentro di lui."""
        parts, warnings = fields["parts"], fields["parts"].warnings
        when = fields["date"]
        if when is None:
            when = fallback
            _warn(warnings, "date_estimated")
        elif fields["naive"]:
            _warn(warnings, "date_no_timezone")
        row = self._row(fields, label, fmt, sha, when, parent)
        # anche le intestazioni intere: dividerle in indirizzi puo spezzare una frase
        heads = [_words(v) for key in ("from", "to", "cc") for v in fields[key][:MAX_RECIPIENTS]]
        suspect = safe_row(row, [*heads, *parts.hidden])
        twin, original = self._duplicate(row, bool(parts.nested))
        if twin:
            self.duplicates += 1
            self.shas.setdefault(sha, twin)
        outside = not twin and self._outside(row)
        if outside:
            self.filtered += 1
        elif not twin:
            self._write(row, suspect)
            if original:
                self.details.add(Detail(
                    "DUPLICATE_DIFFERS", "warning", f"Stesso messaggio di {original} con testo, "
                    "allegati o inoltri diversi: tenuti entrambi", f"{row['id']} ({clip(row['source_file'])})"))
        own = twin or (None if outside else row["id"])
        if parts.nested and depth >= MAX_NESTED:
            self.skip(label, "FILE_SKIPPED", "messaggi inoltrati troppo annidati",
                      f"Messaggi inoltrati oltre {MAX_NESTED} livelli: non letti")
            return
        for number, inner in enumerate(parts.nested, 1):
            where = f"{label}!/inoltrato-{number}"
            self._room()
            try:
                data = reader(inner)
                key = hashlib.sha256(f"{sha}:{number}".encode()).hexdigest()
                self.add(data, where, fmt, key, when, reader, own, depth + 1)
            except (OSError, *_DAMAGE) as exc:
                self._damaged(where, exc)

    def _row(self, fields: dict, label: str, fmt: str, sha: str, when: datetime,
             parent: str | None) -> dict:
        warnings = fields["parts"].warnings
        subject = fields["subject"]
        full = clean_text(fields["body"])
        sender = addresses(fields["from"], warnings)[:1] or [{"name": "", "address": ""}]
        if fields.get("from_name"):
            sender[0]["name"] = fields["from_name"]
        normal = subject_parts(nfc(subject))[1]
        reference = _header(fields["references"][-MAX_HEADER_CHARS:])
        letters = "".join(full[:MAX_BODY_CHARS].split())
        index = "".join(fields["index"][:2000].split())
        mark = "\0".join([clock.iso(when), sender[0]["address"], normal, letters,
                          *(str(a["sha256"]) for a in fields["parts"].attachments)])
        return {
            "id": None, "source_file": label, "source_format": fmt,
            "sha256": sha, "message_id": _one_id(_header(fields["message_id"])),
            "in_reply_to": _one_id(_header(fields["in_reply_to"])),
            "references": _references(reference),
            "conversation_index": index if _is_index(index) else None,
            "date": clock.iso(when), "from": sender[0], "to": addresses(fields["to"], warnings),
            "cc": addresses(fields["cc"], warnings), "subject": subject,
            "subject_normalized": normal, "body_new": full, "body_quoted_removed": False,
            "signature_removed": False, "attachments": fields["parts"].attachments,
            "language": language(full), "parse_warnings": warnings, "forwarded_in": parent,
            "fingerprint": hashlib.sha256(mark.encode("utf-8", "replace")).hexdigest()[:32],
            "forwards": bool(fields["parts"].nested), "merged_sha256": []}

    def _duplicate(self, row: dict, forwards: bool) -> tuple[str | None, str | None]:
        """(ID del messaggio gia letto di cui `row` e una copia, ID di quello da cui differisce).
        E una copia solo se non aggiunge nulla: stesso testo, o nessuno, e nessun allegato in piu.
        Chi scrive un file nella cartella non puo cosi cambiare un messaggio gia letto; un altro
        testo con lo stesso `Message-ID` resta una riga a parte, segnalata. Vale anche per una copia
        non identica se una delle due ha messaggi inoltrati: unirle direbbe che li ha mandati lui,
        qualunque sia stata letta per prima."""
        if row["sha256"] in self.shas:
            return self.shas[row["sha256"]], None
        if not row["message_id"]:
            twin = self.prints.get(row["fingerprint"])
            if twin and (forwards or twin in self.carriers):
                _warn(row["parse_warnings"], "duplicate_differs")
                return None, twin
            return twin, None
        known = self.by_id.get(row["message_id"])
        if known is None:
            return None, None
        text, size, files = _weight(row)
        same = [(mid, old) for address, subject, mid, old in known
                if (address, subject) == (row["from"]["address"], row["subject_normalized"])]
        for mid, old in same:
            if not forwards and mid not in self.carriers and (text == old[0] or not size) and files <= old[2]:
                return mid, None
        _warn(row["parse_warnings"], "duplicate_differs" if same else "message_id_reused")
        return None, same[0][0] if same else None

    def _write(self, row: dict, suspect: str | None) -> None:
        self.number += 1
        row["id"] = f"MSG-{self.number:04d}"
        self._notes(row, suspect, row["id"])
        if self.out is None:
            self.out = open_private(self.tmp)
            if self.path.exists():
                with open(self.path, "rb") as old:
                    shutil.copyfileobj(old, self.out)
        self.out.write(json.dumps(row, ensure_ascii=False).encode("utf-8", "replace") + b"\n")
        self._remember(row)
        self.added += 1
        self.deleted += "deleted_in_client" in row["parse_warnings"]
        self.formats[row["source_format"]] = self.formats.get(row["source_format"], 0) + 1

    def _notes(self, row: dict, suspect: str | None, mid: str) -> None:
        """Avvisi del messaggio, nella riga e nell'esito."""
        where = f"{mid} ({clip(row['source_file'])})"
        warnings = row["parse_warnings"]
        if suspect:
            _warn(warnings, "injection_suspect")
        for flag, code, message in (
                ("encoding_guessed", "ENCODING_GUESSED",
                 "Codifica assente o sbagliata: controllare i caratteri accentati"),
                ("date_estimated", "DATE_ESTIMATED",
                 "Data mancante o non valida: usata quella del file"),
                ("date_no_timezone", "DATE_ESTIMATED", "Data senza fuso orario: letta come UTC"),
                ("body_truncated", "TRUNCATED", "Testo tagliato al tetto: messaggio incompleto"),
                ("structure_too_deep", "TRUNCATED",
                 f"Parti MIME oltre {MAX_DEPTH} livelli non lette: messaggio incompleto"),
                ("message_id_reused", "MESSAGE_ID_REUSED",
                 "Message-ID gia usato da un messaggio diverso: tenuti entrambi")):
            if flag in warnings:
                self.details.add(Detail(code, "warning", message, where))
        if suspect:
            self.details.add(Detail("INJECTION_SUSPECT", "warning",
                                    f"Testo che sembra un'istruzione, da trattare come dato: "
                                    f"{suspect}", where))

    def commit(self) -> None:
        """Rende definitivo cio che e scritto; le righe gia in archivio non cambiano mai."""
        if self.out is not None:
            self.out.close()
            self.out = None
            replace(self.tmp, self.path)

    def close(self) -> None:
        if self.out is not None:
            self.out.close()
        with contextlib.suppress(OSError):
            self.tmp.unlink()


_DAMAGE = (ValueError, LookupError, TypeError, AttributeError, RecursionError, AssertionError,
           ET.ParseError, expat.ExpatError, email.errors.MessageError)


_PRIVATE = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0))


def private_dir(folder: Path) -> None:
    """Cartella dell'archivio, o sua sottocartella, che solo l'utente puo aprire. Quelle sopra si
    creano, se mancano, con i permessi normali e non si cambiano mai."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    folder.mkdir(mode=0o700, exist_ok=True)
    if os.name == "posix":
        os.chmod(folder, 0o700)


def open_private(path: Path):
    """File nuovo, in scrittura binaria, leggibile solo dall'utente fin dalla creazione."""
    return os.fdopen(os.open(path, _PRIVATE, 0o600), "wb")


@contextlib.contextmanager
def archive_lock(messages: Path):
    """Un solo script alla volta sull'archivio. Il lock si rinnova mentre lo script lavora, cosi
    quello di uno script interrotto scade in un minuto e mezzo e la lettura puo riprendere."""
    with file_lock(messages, stale_after_s=90):
        done = threading.Event()
        lock = messages.with_name(messages.name + ".lock")

        def renew() -> None:
            while not done.wait(20):
                with contextlib.suppress(OSError):
                    os.utime(lock)

        worker = threading.Thread(target=renew, daemon=True)
        worker.start()
        try:
            yield
        finally:
            done.set()
            worker.join()


def write_private(path: Path, text: str) -> None:
    """Unico modo di scrivere un testo intero nell'archivio: file riservato, poi `replace`."""
    private_dir(path.parent)
    tmp = temporary(path)
    try:
        with open_private(tmp) as out:
            out.write(text.encode("utf-8", "replace"))
        replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def temporary(target: Path) -> Path:
    """Nome imprevedibile accanto a `target`: si apre con `x`, quindi mai attraverso un
    collegamento preparato da altri."""
    return target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")


def replace(source: Path, target: Path) -> None:
    """`os.replace`, con qualche nuovo tentativo se su Windows il file e aperto da altri."""
    for attempt in range(10):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.05)


def _from_timestamp(value: float) -> datetime:
    try:
        when = datetime.fromtimestamp(int(value), timezone.utc)
        if _valid(when):
            return when
    except (OverflowError, OSError, ValueError):
        pass
    return clock.now()


def _day(value: str | None, name: str) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise AvtError("ARGS_INVALID", f"{name}: serve una data AAAA-MM-GG") from None


def _walk(base: Path, prefix: str = "") -> tuple[list, list[Detail]]:
    """(file con etichetta, voci non lette) di una cartella."""
    skipped: list[Detail] = []
    found, cut = bounded_walk(base, base, accept=lambda n: True, max_entries=MAX_ENTRIES,
                              skipped=skipped, skip_dir=lambda n: n in (".team-memory", ".git"))
    for item in skipped:
        item.where = prefix + (item.where or "")
    if cut:
        skipped.append(Detail("WALK_TRUNCATED", "warning", f"Visita interrotta dopo {MAX_ENTRIES} "
                              "voci: dividere l'archivio", prefix or "."))
    return [(p, info, prefix + p.relative_to(base).as_posix()) for p, info in found], skipped


def _source(root: Path, folder: str, allow_outside: bool) -> Path:
    if allow_outside:
        path = Path(os.path.abspath(root / folder))
        if path.drive.startswith("\\\\"):  # un percorso di rete farebbe contattare l'host
            raise AvtError("INPUT_OUTSIDE_ROOT", "cartella di rete non ammessa: copiarla in locale",
                           status="fail")
        root, folder = path.parent, path.name or "."
    return inputs.resolve(root, folder, kind="any", label="archivio di posta",
                          missing_code="INPUT_NOT_FOUND")[1]


def _archive_name(name: str | None, source: Path) -> str:
    if name is None:
        stem = source.stem if source.is_file() else source.name
        name = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")[:60].strip("-") or "posta"
        name = f"posta-{name}" if paths.is_reserved_name(name) else name
    if not _ARCHIVE.fullmatch(name) or paths.is_reserved_name(name):
        raise AvtError("ARGS_INVALID", "--archive: solo minuscole, cifre e trattini (massimo 60)")
    return name


def check_output(folder: Path, base: Path) -> None:
    """Nessun collegamento tra `base` e la cartella in cui si scrive."""
    current = folder
    while current != base and current != current.parent:
        if is_link(current):
            raise AvtError("OUTPUT_INVALID", f"{clip(current.name)} e un collegamento: nulla e scritto")
        current = current.parent


def ingest(root: Path, folder: str, *, since: str | None = None, until: str | None = None,
           xml_mapping: str | None = None, archive: str | None = None, general: bool = False,
           allow_outside: bool = False) -> tuple[str, dict, list[Detail]]:
    """Legge `folder` e aggiunge i messaggi nuovi all'archivio: (stato, extra, dettagli)."""
    root = Path(root)
    start, end = _day(since, "--since"), _day(until, "--until")
    mapping = load_mapping(root, xml_mapping) if xml_mapping else None
    source = _source(root, folder, allow_outside)
    base = paths.general_memory() if general else root
    archive_name = _archive_name(archive, source)
    target = (base / "mail" if general else paths.area_path(root, "mail")) / archive_name
    check_output(target, base)
    origin = source.as_posix()
    index = target / INDEX
    known = _read_index(index) if index.is_file() else {}
    if known and os.path.normcase(str(known.get("source"))) != os.path.normcase(origin):
        raise AvtError("OUTPUT_EXISTS", f"l'archivio {target.name} viene da un'altra cartella: "
                       "usare --archive con un altro nome", status="fail")
    messages = target / MESSAGES
    files, skipped = ([(source, os.lstat(source), source.name)], []) if source.is_file() \
        else _walk(source)
    if not files and not skipped:
        return "not_run", _extra(messages, root), [
            Detail("NO_FILES", "warning", "La cartella non contiene file", clip(folder))]
    private_dir(target)
    not_ignored = ignored_folder(base, target)  # il testo della posta non va in git
    with archive_lock(messages):
        for old in target.glob(f"{MESSAGES}.*.tmp"):  # resto di una lettura interrotta
            old.unlink(missing_ok=True)
        fresh = not messages.exists()
        resume = (known.get("since"), known.get("until")) == (since, until) \
            and (known.get("complete") is not False or known.get("resumable") is True)
        batch = _Batch(messages, mapping, start, end, resume)
        if resume:
            for item in known.get("unread") or []:
                if isinstance(item, dict) and all(isinstance(item.get(k), str)
                                                  for k in ("file", "code", "reason")):
                    batch.previous.setdefault(item["file"].split("!/inoltrato-")[0], []).append(item)
        batch.details.extend(not_ignored)

        def save(complete: bool = False) -> None:
            if batch.total:
                write_private(index, json.dumps({
                    "schema_version": 1, "source": origin, "updated": clock.iso(clock.now()),
                    "complete": complete, "resumable": resume or fresh, "since": since, "until": until, "messages": batch.total,
                    "duplicates": batch.duplicates, "filtered_out": batch.filtered,
                    "outside_period": batch.outside, "suspect_separators": batch.separators,
                    "unread": batch.unread + ([] if complete else [
                        x for items in batch.previous.values() for x in items]),
                    "ignored_files": batch.ignored}, ensure_ascii=False, indent=2) + "\n")

        batch.on_save = save
        try:
            batch.files(files, skipped)
            batch.commit()
        finally:
            batch.close()
        save(complete=True)
    if batch.outside:
        batch.details.add(Detail("OUT_OF_PERIOD", "warning", f"{batch.outside} messaggi letti in "
                                 "precedenza sono fuori dal periodo chiesto e restano nell'archivio",
                                 archive_name))
    if batch.deleted:
        batch.details.add(Detail("DELETED_MESSAGES", "warning", f"{batch.deleted} messaggi erano "
                                 "cancellati nel programma di posta, ma ancora nel file", archive_name))
    if not batch.total and not batch.unread:
        batch.details.add(Detail("NO_FILES", "warning", "Nessun messaggio nel periodo chiesto",
                                 clip(folder)))
    status = "pass" if batch.total and not batch.unread else "not_run"
    return status, _extra(messages, root, batch), batch.details.result()


def _extra(messages: Path, root: Path, batch: _Batch | None = None) -> dict:
    if batch is None:
        return {"input": _shown(messages, root), "messages": 0, "added": 0, "duplicates": 0,
                "filtered_out": 0, "formats": {}, "first": None, "last": None, "unread_total": 0,
                "unread": [], "outside_period": 0, "ignored_files": []}
    return {"input": _shown(messages, root), "messages": batch.total, "added": batch.added,
            "duplicates": batch.duplicates, "filtered_out": batch.filtered,
            "formats": batch.formats, "first": batch.first and clock.iso(batch.first),
            "last": batch.last and clock.iso(batch.last), "unread_total": len(batch.unread),
            "unread": batch.unread[:SHOWN_UNREAD], "outside_period": batch.outside,
            "ignored_files": batch.ignored[:SHOWN_UNREAD]}


def _shown(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()


def _read_index(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise AvtError("STATE_CORRUPT", f"{INDEX} illeggibile")
    return data


# --- lettura dell'archivio ------------------------------------------------------------------

_TEXT_KEYS = ("source_file", "sha256", "subject", "subject_normalized", "body_new")
_LIST_KEYS = ("references", "to", "cc", "attachments", "parse_warnings")


def _check_row(row) -> str | None:
    """Motivo per cui la riga non ha la forma di 16.1, o `None`. I campi aggiunti da `ingest`
    ricevono un valore se mancano."""
    if not isinstance(row, dict) or not isinstance(row.get("id"), str) \
            or not MSG_ID.fullmatch(row["id"]):
        return "id mancante o non valido"
    for key, empty in (("sha256", ""), ("fingerprint", ""), ("source_file", ""),
                       ("message_id", None), ("in_reply_to", None), ("conversation_index", None),
                       ("forwarded_in", None), ("merged_sha256", [])):
        row.setdefault(key, [] if empty == [] else empty)
        if not isinstance(row[key], (str, type(empty))):
            return f"{key} non valido"
    if not isinstance(row.setdefault("forwards", False), bool):
        return "forwards non valido"
    if any(not isinstance(row.get(k), str) for k in _TEXT_KEYS):
        return "oggetto o corpo mancante"
    if any(not isinstance(row.get(k), list) for k in _LIST_KEYS):
        return "destinatari, riferimenti, allegati o avvisi mancanti"
    if any(not isinstance(v, str) for v in row["references"] + row["parse_warnings"]
           + row["merged_sha256"] + [row.get("body_original", "")]):
        return "riferimenti o avvisi non validi"
    people = [row.get("from"), *row["to"], *row["cc"]]
    if any(not isinstance(p, dict) or not isinstance(p.get("address"), str)
           or not isinstance(p.get("name"), str) for p in people):
        return "mittente o destinatario non valido"
    if any(not isinstance(a, dict) or not isinstance(a.get("name"), str)
           for a in row["attachments"]):
        return "allegato non valido"
    try:
        clock.parse_iso(row.get("date")).astimezone(timezone.utc)
    except (AvtError, OverflowError):
        return "data non valida"
    return None


def read_rows(path: Path):
    """Righe di `messaggi.jsonl`, una alla volta; una riga non valida e `INPUT_INVALID`."""
    seen: set[str] = set()
    with open(path, "rb") as handle:
        for number, line in enumerate(iter(lambda: handle.readline(MAX_LINE_BYTES), b""), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                problem = _check_row(row)
            except (ValueError, RecursionError):
                problem = "JSON non valido"
            if problem is None and row["id"] in seen:
                problem = "id ripetuto"
            if problem:
                raise AvtError("INPUT_INVALID", f"{path.name}, riga {number}: {problem}",
                               status="fail")
            seen.add(row["id"])
            yield row


def locate(root: Path, arg: str, label: str = "archivio dei messaggi") -> Path:
    """Un file dell'archivio: sotto la radice del progetto o nella memoria generale."""
    try:
        return inputs.resolve(root, arg, kind="file", label=label,
                              missing_code="INPUT_NOT_FOUND")[1]
    except AvtError as exc:
        if exc.code != "INPUT_OUTSIDE_ROOT" or not os.path.isabs(arg):
            raise
        return inputs.resolve(paths.general_memory(), arg, kind="file", label=label,
                              missing_code="INPUT_NOT_FOUND")[1]
