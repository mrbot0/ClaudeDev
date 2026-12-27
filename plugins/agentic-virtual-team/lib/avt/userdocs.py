"""Documentazione utente: collegamenti, markdownlint e copertura dei requisiti (P12 del piano 2D).

Si leggono i file Markdown di una cartella. Un collegamento interno deve portare a un file che esiste, con
le stesse maiuscole e dentro la radice; un'ancora a un titolo (regole di GitHub) o a un `id` scritto. I
collegamenti esterni non si aprono: si contano e si dichiarano. markdownlint lavora su copie in una cartella
temporanea, perché la sua configurazione nel progetto può essere codice.

Il formato di markdownlint-cli2 segue la documentazione e non è ancora stato provato con il programma vero:
ciò che non ha la forma attesa è un errore, mai un esito positivo."""
import json
import os
import posixpath
import re
import tempfile
from pathlib import Path
from urllib.parse import unquote

from avt import incidents, inputs, mdpage, requirements, sast, tools
from avt.errors import AvtError
from avt.links import is_link, is_link_info
from avt.mdpage import Page
from avt.redact import redact
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.uxflows import _needs_ui
from avt.walk import bounded_walk

MAX_ENTRIES = 10_000
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MARKDOWNLINT = "markdownlint-cli2"
TIMEOUT_S = 120.0
# regole fisse: niente lunghezza delle righe, titoli uguali ammessi in capitoli diversi; un commento nella
# pagina non può spegnerle
LINT_CONFIG = {"config": {"default": True, "MD013": False, "MD024": {"siblings_only": True},
                          "MD033": {"allowed_elements": ["a", "img", "br", "kbd", "details", "summary"]}},
               "noInlineConfig": True, "noBanner": True, "noProgress": True}

_PAGES = (".md", ".markdown")
_OTHER_DOCS = (".html", ".htm", ".rst", ".adoc", ".mdx")  # documenti che non si sanno controllare
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
_LINT_LINE = re.compile(r"p(\d{1,6})\.md:(\d{1,9})(?::\d{1,9})?\s+(?:(?:error|warning)\s+)?(MD\d{3}[\w/-]*)\s*(.*)")
_EXTERNAL = ("http:", "https:", "mailto:", "tel:", "sms:", "ftp:", "ftps:")
_UNVERIFIED = re.compile(r"passi non ancora verificati\b", re.I)  # il segno che la skill fa mettere
_CITATION = re.compile(r"(?<![\w-])REQ[-_]([0-9]{4})(?!\w)")


# ---------------------------------------------------------------- file
class _Tree:
    """I file sotto la radice, cercati nome per nome: maiuscole esatte e nessun collegamento seguito."""

    def __init__(self, root: Path):
        self.root = root
        self.names: dict[str, set[str]] = {}
        self.known: dict[str, str] = {}  # percorso -> motivo per cui non va, "" se esiste
        self.anchors: dict[str, set[str] | None] = {}
        self.lowered: dict[str, set[str]] = {}

    def _names(self, folder: str) -> set[str]:
        if folder not in self.names:
            try:
                self.names[folder] = set(os.listdir(self.root / folder))
            except (OSError, ValueError):
                self.names[folder] = set()
        return self.names[folder]

    def problem(self, rel: str) -> str:
        if rel == ".":
            return ""
        if rel not in self.known:
            folder, name = posixpath.split(rel)
            why = self.problem(folder or ".") if folder.count("/") < 100 else "percorso troppo lungo"
            if not why and name not in self._names(folder or "."):
                why = "non esiste (contano anche le maiuscole)"
            elif not why and is_link(self.root / rel):
                why = "passa da un collegamento del disco"
            self.known[rel] = why
        return self.known[rel]

    def page_anchors(self, rel: str) -> set[str] | None:
        """Le ancore di una pagina, `None` se non si può leggere."""
        if rel not in self.anchors:
            try:
                _, text = inputs.read_text(self.root, rel, label="Pagina", missing_code="INPUT_NOT_FOUND",
                                           errors="strict")
                self.anchors[rel] = mdpage.anchors(mdpage.read(text))
            except AvtError:
                self.anchors[rel] = None
            self.lowered[rel] = {name.lower() for name in self.anchors[rel] or ()}
        return self.anchors[rel]


def _read_pages(root: Path, arg: str, details: CappedDetails) -> tuple[Path, dict[str, Page], dict[str, str], bool]:
    """(radice, pagine, testi, vero se qualcosa non è stato letto)."""
    root, base = inputs.resolve(root, arg, kind="any", label="Documentazione", missing_code="PATH_NOT_FOUND")
    skipped: list[Detail] = []
    if base.is_dir():
        found, cut = bounded_walk(root, base, accept=lambda n: n.lower().endswith(_PAGES + _OTHER_DOCS),
                                  max_entries=MAX_ENTRIES, skipped=skipped)
    else:
        info = os.lstat(base)
        found, cut = ([] if is_link_info(info) else [(base, info)]), False
    pages: dict[str, Page] = {}
    texts: dict[str, str] = {}
    left = MAX_TOTAL_BYTES
    for path, info in found:
        rel = path.relative_to(root).as_posix()
        reason = ""
        if not path.name.lower().endswith(_PAGES):
            reason = "formato non Markdown"
        elif info.st_size > min(left, MAX_INPUT_BYTES):
            reason = "troppo grande"
        else:
            left -= info.st_size
            data = sast._read_bounded(path, info, MAX_INPUT_BYTES)
            try:
                if data is None:
                    raise ValueError
                texts[rel] = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
                pages[rel] = mdpage.read(texts[rel])
            except ValueError:
                reason = "illeggibile o non UTF-8"
        if reason:
            skipped.append(Detail("FILE_SKIPPED", "warning", f"Pagina non controllata: {reason}", clip(rel)))
    details.extend(skipped)
    if cut:
        details.add(Detail("WALK_TRUNCATED", "warning",
                           f"Visita interrotta dopo {MAX_ENTRIES} voci: il resto non è controllato"))
    if not pages and not skipped:
        details.add(Detail("NO_FILES", "warning", "Nessuna pagina Markdown"))
    return root, pages, texts, bool(skipped or cut or not pages)


# ---------------------------------------------------------------- collegamenti e forma
def _quote(details: CappedDetails, text: str) -> str:
    """Un pezzo di pagina da mostrare. Oltre il tetto dei rilievi non si ripulisce: non uscirebbe."""
    return "" if details.total > details.limit else clip(redact(text), 100)


def _external(target: str) -> bool:
    return target.startswith("//") or target.lower().startswith(_EXTERNAL)


def _check(tree: _Tree, page: str, target: str) -> tuple[str, str]:
    """(codice, motivo) di un collegamento interno che non va; ("", "") se va bene."""
    if target.lower().startswith("data:image/"):  # l'immagine è nella pagina
        return "", ""
    path, _, fragment = target.partition("#")
    path, fragment = unquote(path.partition("?")[0]), unquote(fragment)
    if not path and not fragment:
        return "BROKEN_LINK", "collegamento vuoto"
    if _SCHEME.match(path):
        return "BROKEN_LINK", "schema non ammesso in una pagina"
    if "\\" in path or "\x00" in path:
        return "BROKEN_LINK", "carattere non ammesso: si usano le barre /"
    rel = page
    if path:
        folder = "" if path.startswith("/") else posixpath.dirname(page)
        rel = posixpath.normpath(posixpath.join(folder, path.lstrip("/")))
        if rel == ".." or rel.startswith("../"):
            return "BROKEN_LINK", "fuori dalla radice del progetto: non controllato"
        why = tree.problem(rel)
        if why:
            return "BROKEN_LINK", why
    if not fragment or fragment.lower() == "top":
        return "", ""
    if not rel.lower().endswith(_PAGES):
        return "ANCHOR_NOT_CHECKED", "ancora in un file non Markdown: controllala a mano"
    known = tree.page_anchors(rel)
    if known is None:
        return "ANCHOR_NOT_CHECKED", "la pagina di arrivo non si legge"
    fragment = mdpage.canonical(fragment)
    if fragment in known:
        return "", ""
    if fragment.lower() in tree.lowered[rel]:
        return "ANCHOR_CASE", "l'ancora ha altre maiuscole: su molti siti non si apre"
    return "BROKEN_LINK", "l'ancora non esiste nella pagina di arrivo"


def _markdownlint(root: Path, texts: dict[str, str], details: CappedDetails) -> str:
    """Stato di markdownlint: `done`, `not_run` o `error`; i rilievi vanno in `details`."""
    def fault(message: str, code: str = "TOOL_ERROR") -> str:
        details.add(Detail(code, "error", clip(redact(f"{MARKDOWNLINT}: {message}"))))
        return "error"

    command = tools.plain_command(MARKDOWNLINT, sast._project(root), root)
    names = list(texts)
    with tempfile.TemporaryDirectory(prefix="avt-docs-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp).resolve()
        for index, rel in enumerate(names):
            (work / f"p{index}.md").write_text(texts[rel], encoding="utf-8", newline="\n")
        (work / ".markdownlint-cli2.jsonc").write_text(json.dumps(LINT_CONFIG), encoding="utf-8")
        run = tools.run(command + ["*.md"], work, TIMEOUT_S, {"NODE_OPTIONS": None, "NODE_PATH": None})
    if run.missing:
        details.add(Detail("TOOL_NOT_INSTALLED", "warning",
                           f"{MARKDOWNLINT} non installato: forma delle pagine non controllata"))
        return "not_run"
    if run.timed_out:
        return fault(f"oltre {TIMEOUT_S:g} secondi", "TOOL_TIMEOUT")
    if run.returncode not in (0, 1):
        return fault(f"uscito con {run.returncode}: {run.stderr.strip() or run.stdout.strip()}")
    if run.truncated:
        return fault("uscita troppo lunga: controlla meno pagine per volta")
    found = [m for line in (run.stdout + "\n" + run.stderr).split("\n") if (m := _LINT_LINE.match(line.strip()))
             and int(m[1]) < len(names)]
    if run.returncode and not found:
        return fault("uscito con 1 senza rilievi leggibili")
    for m in found:
        message = _quote(details, m[4].partition("[Context:")[0]).strip()
        details.add(Detail("LINT_ERROR", "error", clip(f"{m[3]}: {message}"), f"{clip(names[int(m[1])])}:{m[2]}"))
    return "done"


def lint(root: Path, arg: str) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, rilievi) delle pagine: collegamenti interni e markdownlint."""
    details = CappedDetails()
    root, pages, texts, incomplete = _read_pages(root, arg, details)
    tree = _Tree(root)
    links = external = 0
    for rel, page in pages.items():
        shown = clip(rel)
        for number, message in page.unclosed:
            details.add(Detail("PARSE_ERROR", "error", f"{message}: il resto della pagina non si legge",
                               f"{shown}:{number}"))
        for number, text, why in page.broken:
            details.add(Detail("BROKEN_LINK", "error", f"[{_quote(details, text)}]: {why}", f"{shown}:{number}"))
        for number, target in page.links:
            links += 1
            if _external(target):
                external += 1
                continue
            code, why = _check(tree, rel, target)
            if code:
                incomplete |= code == "ANCHOR_NOT_CHECKED"
                details.add(Detail(code, "error" if code == "BROKEN_LINK" else "warning",
                                   f"{_quote(details, target)}: {why}", f"{shown}:{number}"))
    if external:
        details.add(Detail("EXTERNAL_LINKS_NOT_CHECKED", "warning",
                           f"{external} collegamenti esterni non aperti: provali a mano"))
    linter = _markdownlint(root, texts, details) if pages else "not_run"
    broken = details.error_total - (linter == "error")
    status = ("fail" if broken else "error" if linter == "error"
              else "not_run" if incomplete or linter != "done" else "pass")
    return status, {"pages": len(pages), "links": links, "external_links": external,
                    "markdownlint": linter}, details.result()


# ---------------------------------------------------------------- copertura
def _described(page: Page) -> list[bool]:
    """Per ogni riga, se la sezione che la contiene (sottosezioni comprese) ha del testo vero."""
    written = [0]
    for line in page.said:
        text = incidents.bare(_CITATION.sub("", line))
        written.append(written[-1] + (incidents.words_said(text) > 0 and not _UNVERIFIED.match(text)))
    total = len(page.said)
    bounds = [(0, 0)] + [(number, level) for number, level, _ in page.headings]
    ends = [total] * len(bounds)
    stack: list[int] = []
    for index, (number, level) in enumerate(bounds):
        while stack and bounds[stack[-1]][1] >= level:
            ends[stack.pop()] = number - 1
        stack.append(index)
    out, current = [], 0
    for number in range(1, total + 1):
        while current + 1 < len(bounds) and bounds[current + 1][0] <= number:
            current += 1
        out.append(written[ends[current]] > written[bounds[current][0]])
    return out


def coverage(root: Path, req_arg: str, docs_arg: str) -> tuple[str, dict, list[Detail]]:
    """(stato, dati, rilievi): ogni requisito attivo con interfaccia UI è citato in una sezione scritta."""
    doc = requirements.load(root, req_arg)
    details = CappedDetails()
    details.extend(doc.problems)
    root, pages, _, incomplete = _read_pages(root, docs_arg, details)
    active = {r.id: r for r in doc.requirements if r.active and r.kind == "REQ"}
    covered: dict[str, list[str]] = {}
    empty: dict[str, str] = {}
    unknown: dict[str, str] = {}
    for rel, page in pages.items():
        described = _described(page)
        for number, line in enumerate(page.raw, start=1):
            for name in dict.fromkeys(f"REQ-{m[1]}" for m in _CITATION.finditer(line)):
                where = f"{clip(rel)}:{number}"
                if name not in active:
                    unknown.setdefault(name, where)
                elif described[number - 1]:
                    covered.setdefault(name, []).append(where)
                else:
                    empty.setdefault(name, where)
    wanted = undeclared = 0
    for req in active.values():
        if req.field("Priorità").casefold().startswith("won"):  # rinviato: non c'è nulla da spiegare
            continue
        needs = _needs_ui(req)
        where = f"{clip(req_arg)}:{req.line}"
        if needs is None and req.id not in covered:
            undeclared += 1
            details.add(Detail("INTERFACE_NOT_DECLARED", "warning",
                               f"{req.id}: senza `Interfaccia:` (UI, API o nessuna) non si sa se va documentato",
                               where))
        wanted += bool(needs)
        if needs and req.id not in covered:
            details.add(Detail("FEATURE_UNDOCUMENTED", "error",
                               f"{req.id}: citato in una sezione vuota ({empty[req.id]})" if req.id in empty
                               else f"{req.id} è visibile all'utente ma nessuna pagina lo cita", where))
    for name, where in unknown.items():
        details.add(Detail("UNDEFINED_ID", "warning", f"{name}: non definito o rimosso, la pagina può descrivere "
                                                      "una funzione che non c'è più", where))
    if not wanted and not undeclared:
        details.add(Detail("NO_REQUIREMENTS", "warning", "Nessun requisito attivo con interfaccia utente"))
    status = ("fail" if details.error_total else "not_run" if incomplete or undeclared or not wanted else "pass")
    return status, {"pages": len(pages), "visible_features": wanted,
                    "covered": {name: places[:5] for name, places in sorted(covered.items())}}, details.result()
