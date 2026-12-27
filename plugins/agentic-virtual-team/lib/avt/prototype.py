"""Prototipi usa-e-getta: prova di avvio (`proto-smoke.py`) e commenti dell'utente (`feedback.py`).

La prova non esegue niente del prototipo (P6). Una cartella statica si serve su 127.0.0.1 e porta
libera, solo con i file trovati dalla visita: un collegamento o un percorso con `..` non esiste.
Un prototipo gia avviato si interroga solo su questa macchina. L'etichetta e un frammento fisso, il
primo elemento di `<body>`: se un testo qualunque si veda non si puo giudicare dall'HTML. Un foglio di
stile o uno script possono ancora nasconderla: la pagina va guardata."""

import html
import http.server
import json
import mimetypes
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit

from . import clock, config, httpget, inputs, paths, requirements, scheduler
from .checks_target import read_endpoint
from .errors import AvtError
from .locking import atomic_write_text, file_lock
from .redact import redact
from .result import Detail
from .text import CappedDetails, clip
from .walk import bounded_walk

# lo stesso testo e nella skill `prototyping`, da copiare lettera per lettera
LABEL = ('<div role="note" data-avt-prototype style="position:sticky;top:0;z-index:9999;padding:8px;'
         'background:#fde047;color:#111827;font-weight:700">PROTOTIPO: dati finti, non è il prodotto'
         '</div>')
FOLDER = "prototipi"
PARAMETER = "prototyping.max_files"
MAX_ENTRIES = 10_000
MAX_PAGES = 100
MAX_RESOURCES = 500
MAX_FILE_BYTES = 20 * 1024 * 1024
_SKIPPED_DIRS = {".git", "node_modules"}
# avvisi che dicono "non ho guardato tutto"
_PARTIAL = {"FILE_SKIPPED", "WALK_TRUNCATED", "PAGE_NOT_CHECKED", "NO_FILES"}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_TAG = re.compile(r"[A-Za-z][^\s/>]*")
_GAP = re.compile(r"[\s/]*")
_NAME = re.compile(r"=?[^\s=/>]*")
_VALUE = re.compile(r"\s*=\s*")
_BARE = re.compile(r"[^\s>]*")
_BLANK = re.compile(r"\s*")
_COMMENT_END = re.compile(r"--!?>")
_RAW = {tag: re.compile(rf"</{tag}\b", re.I | re.A) for tag in ("script", "style", "title",
                                                                "textarea")}
_RESOURCES = {"script": "src", "img": "src", "link": "href"}


class _Page:
    """Etichetta e file collegati di una pagina, letti in avanti una volta sola: `html.parser` ha
    costo quadratico su HTML rotto. Un elemento o un commento mai chiuso toglie il resto."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.label = False
        self.base = ""  # `href` del primo `<base>`
        self.resources: dict[str, None] = {}
        self._read()

    def _comment(self, at: int) -> int:
        """La posizione dopo il commento che comincia in `at`."""
        if self.text.startswith((">", "->"), at + 4):
            return self.text.index(">", at) + 1
        end = _COMMENT_END.search(self.text, at + 4)
        return end.end() if end else len(self.text)

    def _read(self) -> None:
        text, at, body = self.text, 0, False
        while (at := text.find("<", at)) >= 0:
            if text.startswith("<!--", at):
                at = self._comment(at)
                continue
            match = _TAG.match(text, at + 1)
            if match is None:  # chiusura, `<!doctype>` o un `<` nel testo
                at += 1
                continue
            values, at = self._attributes(match.end())
            if at < 0:
                return
            tag = match[0].lower()
            link = values.get(_RESOURCES.get(tag, ""), "").strip()
            if link and (tag != "link" or "stylesheet" in values.get("rel", "").lower()):
                self.resources[link] = None
            elif tag == "base" and not self.base:
                self.base = values.get("href", "").strip()
            elif tag == "body" and not body:
                body, self.label = True, text.startswith(LABEL, self._first(at))
            if tag in _RAW:  # il contenuto e testo fino alla chiusura
                closing = _RAW[tag].search(text, at)
                if closing is None:
                    return
                at = closing.end()

    def _first(self, at: int) -> int:
        """Il primo punto dopo `at` che non e spazio ne commento."""
        while True:
            at = _BLANK.match(self.text, at).end()
            if not self.text.startswith("<!--", at):
                return at
            at = self._comment(at)

    def _attributes(self, at: int) -> tuple[dict[str, str], int]:
        """(attributi, posizione dopo `>`); posizione -1 se l'elemento non si chiude."""
        text, values = self.text, {}
        while True:
            at = _GAP.match(text, at).end()
            if at == len(text):
                return values, -1
            if text[at] == ">":
                return values, at + 1
            name = _NAME.match(text, at)
            at, value = name.end(), ""
            equal = _VALUE.match(text, at)
            if equal:
                at = equal.end()
                quote_mark = text[at:at + 1]
                if quote_mark in ("'", '"'):
                    end = text.find(quote_mark, at + 1)
                    if end < 0:
                        return values, -1
                    value, at = text[at + 1:end], end + 1
                else:
                    bare = _BARE.match(text, at)
                    value, at = bare[0], bare.end()
            values.setdefault(name[0].lower(), html.unescape(value))


# ---------------------------------------------------------------- proto-smoke.py

def _max_files(root: Path) -> int:
    value = config.load_parameters(root, scheduler.profile(root)).get(PARAMETER)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise AvtError("PARAMETER_INVALID", f"{PARAMETER} deve essere un numero positivo, non "
                       f"{clip(value)}")
    return int(value)


@contextmanager
def _serve(files: dict[str, Path]) -> Iterator[str]:
    """L'origine di un server che conosce solo `files` (percorso nell'URL -> file)."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            name = unquote(urlsplit(self.path).path).lstrip("/")
            path = files.get(name) or files.get((name.rstrip("/") + "/index.html").lstrip("/"))
            try:
                with open(path, "rb") if path else _missing() as handle:
                    data = handle.read(MAX_FILE_BYTES)
            except OSError:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0]
                             or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args) -> None:
            pass

    try:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    except OSError as exc:
        raise AvtError("START_FAILED", f"Il server locale non parte: {exc.strerror}",
                       status="fail") from exc
    # chi prova un file collegato chiude senza leggerne il contenuto: non e un errore da stampare
    server.handle_error = lambda request, address: None
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        server.server_close()


def _missing():
    raise FileNotFoundError


def _get(url: str, *, body: bool = True) -> httpget.Response:
    """La risposta 200 di `url`; altrimenti `RequestFailed` con il motivo."""
    response = httpget.get(url, body=body)
    if 300 <= response.status < 400:
        raise httpget.RequestFailed("reindirizza altrove: indica l'indirizzo finale")
    if response.status != 200:
        raise httpget.RequestFailed(f"risponde {response.status}")
    return response


def _page(url: str, where: str, details: CappedDetails) -> _Page | None:
    try:
        response = _get(url)
    except httpget.RequestFailed as exc:
        details.add(Detail("NOT_RESPONDING", "error", f"La pagina non risponde: {exc}", where))
        return None
    page = _Page(response.body.decode("utf-8", "replace"))
    if not page.label:
        details.add(Detail("LABEL_MISSING", "error", "Il primo elemento di <body> deve essere questo, "
                           f"lettera per lettera: {LABEL}", where))
    if response.truncated:
        details.add(Detail("PAGE_NOT_CHECKED", "warning", f"Letto solo il primo MiB della pagina: gli "
                           "altri file collegati non sono provati", where))
    return page


def _links(page: _Page, url: str, origin: str) -> Iterator[str]:
    """Gli indirizzi dei file collegati alla pagina `url` che stanno sotto `origin`."""
    for link in page.resources:
        try:
            target = urljoin(urljoin(url, page.base), link)
        except ValueError:
            target = url
        if target.startswith(origin):
            yield target.partition("#")[0]


def _check_links(links: dict[str, str], origin: str, details: CappedDetails) -> None:
    """Ogni file collegato (indirizzo -> pagina che lo usa) deve rispondere."""
    for target, where in list(links.items())[:MAX_RESOURCES]:
        try:
            _get(target, body=False)
        except httpget.RequestFailed as exc:
            details.add(Detail("NOT_RESPONDING", "error", "File usato dalla pagina: "
                               f"{clip(redact(unquote(target[len(origin):])))} {exc}", where))
    if len(links) > MAX_RESOURCES:
        details.add(Detail("PAGE_NOT_CHECKED", "warning", f"Provati {MAX_RESOURCES} file collegati su "
                           f"{len(links)}"))


def smoke(root: Path, arg: str, url: str | None) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, dati) del prototipo nella cartella `arg`."""
    _, base = inputs.locate(root, arg, label="Il prototipo")
    base_root, folder = inputs.resolve(root, arg, kind="dir", label="Il prototipo",
                                       missing_code="PATH_NOT_FOUND")
    parts = base.relative_to(base_root).parts
    if len(parts) < 2 or parts[0] != FOLDER:
        raise AvtError("ARGS_INVALID", f"--path deve essere una cartella {FOLDER}/<nome>")
    details = CappedDetails()
    skipped: list[Detail] = []
    found, truncated = bounded_walk(base_root, folder, accept=lambda name: True,
                                    max_entries=MAX_ENTRIES, skipped=skipped,
                                    skip_dir=_SKIPPED_DIRS.__contains__)
    details.extend(skipped)
    if truncated:
        details.add(Detail("WALK_TRUNCATED", "warning",
                           f"Visita interrotta dopo {MAX_ENTRIES} voci", clip(arg)))
    limit = _max_files(root)
    if len(found) > limit:
        details.add(Detail("PROTOTYPE_TOO_LARGE", "warning", f"{len(found)} file, il limite è {limit} "
                           f"({PARAMETER}): riduci il prototipo ai flussi incerti", clip(arg)))
    extra = {"mode": "url" if url is not None else "static", "files": len(found), "pages": []}
    if url is not None:
        endpoint, problem = read_endpoint(url)
        if endpoint is None or endpoint[1] not in _LOCAL_HOSTS:
            raise AvtError("TARGET_NOT_ALLOWED", "--url deve indicare questa macchina (localhost, "
                           f"127.0.0.1 o [::1]){': ' + problem if problem else ''}", status="fail")
        if not found:
            details.add(Detail("NO_FILES", "warning", "La cartella è vuota: niente dice che la pagina "
                               "venga da questo prototipo", clip(arg)))
        url = url.strip()
        where, parts = clip(redact(url)), urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}/"
        page = _page(url, where, details)
        _check_links(dict.fromkeys(_links(page, url, origin) if page else (), where), origin, details)
        extra["pages"].append(where)
    else:
        _static(base_root, folder, found, details, extra)
    shown = details.result()
    partial = any(d.code in _PARTIAL for d in shown)
    return "fail" if details.error_total else "not_run" if partial else "pass", shown, extra


def _static(root: Path, folder: Path, found: list, details: CappedDetails, extra: dict) -> None:
    """Serve la cartella e ne prova le pagine e i file collegati."""
    files = {path.relative_to(folder).as_posix(): path for path, _ in found}
    label = paths.rel_posix(root, folder)
    if "index.html" not in files:
        details.add(Detail("START_FAILED", "error", "Manca index.html: senza una pagina iniziale "
                           "statica avvia tu il prototipo e indica --url", clip(label)))
        return
    pages = sorted(name for name in files if name.lower().endswith((".html", ".htm")))
    links: dict[str, str] = {}
    with _serve(files) as origin:
        for name in pages[:MAX_PAGES]:
            where = clip(f"{label}/{name}")
            page = _page(origin + quote(name), where, details)
            extra["pages"].append(clip(name))
            for target in _links(page, origin + quote(name), origin) if page else ():
                path = unquote(target[len(origin):])
                if _SKIPPED_DIRS.isdisjoint(path.split("/")):
                    links.setdefault(target, where)
                else:
                    details.add(Detail("PAGE_NOT_CHECKED", "warning", f"{clip(path)} non è provato: le "
                                       "cartelle node_modules e .git non si servono, copia il file nel "
                                       "prototipo", where))
        _check_links(links, origin, details)
    if len(pages) > MAX_PAGES:
        details.add(Detail("PAGE_NOT_CHECKED", "warning",
                           f"Provate {MAX_PAGES} pagine su {len(pages)}", clip(label)))


# ---------------------------------------------------------------- feedback.py

FEEDBACK = ".team-memory/progetto/ux/feedback.jsonl"
REQUIREMENTS = ".team-memory/progetto/requisiti/requisiti.md"
MAX_FEEDBACK_CHARS = 2000
_REQ_ID = re.compile(r"(?:REQ|NFR)-[0-9]{4}")
MAX_LISTED = 1000


def _entries(root: Path) -> tuple[list[dict], str]:
    """(commenti, testo del file). Una riga rotta ferma tutto: il file non si riscrive."""
    try:
        _, text = inputs.read_text(root, FEEDBACK, label="registro dei commenti",
                                   missing_code="INPUT_NOT_FOUND", errors="strict")
    except AvtError as exc:
        if exc.code == "INPUT_NOT_FOUND":
            return [], ""
        raise
    out = []
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            entry = None
        if not isinstance(entry, dict) or not all(
                isinstance(entry.get(key), str) for key in ("req", "text", "created")):
            raise AvtError("STATE_CORRUPT", f"{FEEDBACK}:{number}: riga non valida, correggila a mano")
        out.append({key: entry[key] for key in ("req", "text", "created")})
    return out, text


def add_feedback(root: Path, req: str, text: str, req_arg: str = REQUIREMENTS) -> dict:
    """Registra un commento dell'utente su un requisito attivo."""
    if not text.strip() or len(text) > MAX_FEEDBACK_CHARS:
        raise AvtError("ARGS_INVALID", f"--text deve avere da 1 a {MAX_FEEDBACK_CHARS} caratteri")
    doc = requirements.load(root, req_arg)
    if req not in {r.id for r in doc.requirements if r.active}:
        raise AvtError("REQ_NOT_FOUND", f"{clip(req)}: requisito non definito, rimosso o scritto male",
                       status="fail")
    entry = {"req": req, "text": redact(text.strip()), "created": clock.iso(clock.now())}
    target = root / FEEDBACK
    _entries(root)  # percorso controllato prima di creare il lock
    with file_lock(target):
        _, before = _entries(root)
        if before and not before.endswith("\n"):
            before += "\n"
        after = before + json.dumps(entry, ensure_ascii=False) + "\n"
        if len(after.encode("utf-8", "replace")) > requirements.MAX_INPUT_BYTES:
            raise AvtError("INPUT_TOO_LARGE", f"{FEEDBACK} è pieno: archivialo prima di aggiungere",
                           status="fail")
        atomic_write_text(target, after)
    return entry


def list_feedback(root: Path, req: str | None, req_arg: str = REQUIREMENTS) -> dict:
    """I commenti, dal piu vecchio; oltre il tetto restano i piu recenti."""
    if req is not None and not _REQ_ID.fullmatch(req):
        raise AvtError("ARGS_INVALID", f"--req {clip(req)}: atteso REQ-nnnn o NFR-nnnn")
    if req is not None:
        try:
            defined = requirements.defined_ids(requirements.load(root, req_arg))
        except AvtError as exc:
            if exc.code != "REQUIREMENTS_NOT_FOUND":
                raise
        else:  # quelli di un requisito rimosso si leggono ancora
            if req not in defined:
                raise AvtError("REQ_NOT_FOUND", f"{req}: requisito non definito", status="fail")
    found = [e for e in _entries(root)[0] if req in (None, e["req"])]
    return {"feedback": found[-MAX_LISTED:], "total": len(found),
            "requirements": sorted({e["req"] for e in found})}
