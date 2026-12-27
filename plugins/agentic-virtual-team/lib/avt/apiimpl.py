"""Ogni operazione del contratto ha una rotta nel codice e una richiesta nei test
(`api-impl-check.py`, piano 2A Task 3).

L'analisi e statica: `routes` e `routes_text` trovano le rotte, `apitests` le richieste. Certi sono
solo i casi riconosciuti per intero. Un'operazione e assente solo se tutto il codice che puo
dichiarare rotte e stato letto senza dubbi e almeno una rotta si riconosce; altrimenti e incerta, e
il rilievo dice dove guardare e perche. Un esito incerto non e mai un successo: senza altri errori
lo stato e `not_run`."""
import re
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from . import apitests, inputs, testsrc
from .errors import AvtError
from .openapi import _iter_operations, _normalized
from .repoindex import EXCLUDED_DIRS, MAX_ANALYSED_BYTES
from .result import Detail
from .routes import METHODS, Found
from .routes_text import CONTEXT_PATH, SUFFIXES, Collector
from .text import CappedDetails, clip
from .walk import bounded_walk

MAX_ENTRIES = 10_000
MAX_LISTED = 1000  # operazioni elencate nell'esito
MAX_REASONS = 3
MAX_DOUBTS = 100
MAX_COMPARISONS = 5_000_000
# linguaggi in cui si scrivono servizi web e che non si leggono
_UNREAD = {".rb", ".php", ".rs", ".scala", ".ex", ".exs", ".swift", ".dart", ".kts", ".fs", ".vb",
           ".clj", ".erl", ".pl", ".lua", ".groovy", ".gleam", ".cr"}
_TEST_NAME = re.compile(
    r"(?:test_.*|.*_test|conftest)\.py|.*[._-](?:spec|test|e2e-spec)\.[cm]?[jt]sx?|.*_test\.go"
    r"|.*(?:Tests?|IT|Spec)\.(?:java|kt|cs)")
_TEST_DIRS = {"__tests__", "tests", "test"}
_SPRING_CONFIG = re.compile(r"(?:application|bootstrap)[\w.-]*\.(?:ya?ml|properties)")


def check(root: Path, doc: dict, src: str, tests: str) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, dati) del contratto `doc` contro le cartelle `src` e `tests`."""
    root, src_dir = inputs.resolve(root, src, kind="dir", label="La cartella dei sorgenti",
                                   missing_code="PATH_NOT_FOUND")
    base, tests_dir = inputs.resolve(root, tests, kind="dir", label="La cartella dei test",
                                     missing_code="PATH_NOT_FOUND")
    operations = [(method, str(path), _prefixes(doc, item, op))
                  for method, path, item, op in _iter_operations(doc)]
    details = CappedDetails()
    extra = {"operations": [], "operations_total": len(operations), "files_read": 0,
             "test_files_read": 0}
    if not operations:
        details.add(Detail("NO_OPERATIONS", "warning", "Nessuna operazione nel contratto"))
        return "not_run", details.result(), extra
    # una cartella dei test che contiene i sorgenti non dice quali file sono test: conta il nome
    apart = None if src_dir.is_relative_to(tests_dir) else tests_dir
    routes, extra["files_read"] = _routes(root, src_dir, apart, details)
    if not extra["files_read"]:
        details.add(Detail("NO_FILES", "warning", "Nessun sorgente nei linguaggi gestiti",
                           clip(src)))
    requests, extra["test_files_read"] = _requests(base, tests_dir, apart is None, details)
    index = _Index(routes)
    tested = _Tested(operations, requests)
    verdicts, late = [], []
    for number, (method, path, prefixes) in enumerate(operations):
        where = clip(f"{method} {path}")
        if extra["files_read"]:
            implementation, reasons = index.find(method, path, prefixes)
        else:
            implementation, reasons = "uncertain", []
        test, doubts = tested.find(number, method)
        if implementation == "missing":
            details.add(Detail("OPERATION_NOT_IMPLEMENTED", "error",
                               "Nessuna rotta nel codice per l'operazione", where))
        elif implementation == "uncertain" and reasons:
            details.add(Detail("OPERATION_NOT_VERIFIED", "warning",
                               f"Implementazione da controllare: {'; '.join(reasons)}", where))
        if test == "missing":
            late.append(Detail("OPERATION_NOT_TESTED", "error",
                               "Nessun test chiama l'operazione", where))
        elif test == "uncertain":
            late.append(Detail("OPERATION_NOT_VERIFIED", "warning",
                               f"Test da controllare: {'; '.join(doubts)}", where))
        verdicts.append({"method": method, "path": clip(path), "implementation": implementation,
                         "test": test})
    details.extend(late)
    extra["operations"] = verdicts[:MAX_LISTED]
    for name, key, good in (("implemented", "implementation", "implemented"),
                            ("tested", "test", "tested")):
        extra[name] = sum(v[key] == good for v in verdicts)
        extra[f"{name}_uncertain"] = sum(v[key] == "uncertain" for v in verdicts)
    if details.error_total:
        status = "fail"
    elif extra["implemented"] == extra["tested"] == len(operations):
        status = "pass"
    else:
        status = "not_run"
    return status, details.result(), extra


# ---------------------------------------------------------------- lettura dei file

def _is_test(rel: PurePosixPath) -> bool:
    return bool(_TEST_NAME.fullmatch(rel.name)) or not _TEST_DIRS.isdisjoint(rel.parts[:-1])


def _read(root: Path, path: Path, size: int, details: CappedDetails) -> str | None:
    label = path.relative_to(root).as_posix()
    if size > MAX_ANALYSED_BYTES:
        details.add(Detail("FILE_SKIPPED", "warning",
                           f"Supera {MAX_ANALYSED_BYTES} byte: non analizzato", clip(label)))
        return None
    try:
        return inputs.read_text(root, label, label="Il file", missing_code="PATH_NOT_FOUND")[1]
    except AvtError as exc:
        details.add(Detail("FILE_SKIPPED", "warning", exc.message, clip(label)))
        return None


def _files(root: Path, folder: Path, accept, details: CappedDetails) -> tuple[list, list[str]]:
    """(file con la loro dimensione, voci non visitate)."""
    skipped: list[Detail] = []
    found, truncated = bounded_walk(root, folder, accept=accept, max_entries=MAX_ENTRIES,
                                    skipped=skipped, skip_dir=EXCLUDED_DIRS.__contains__)
    details.extend(skipped)
    unseen = [d.where for d in skipped]
    if truncated:
        details.add(Detail("WALK_TRUNCATED", "warning", f"Visita interrotta dopo {MAX_ENTRIES} "
                           "voci", clip(folder.relative_to(root).as_posix())))
        unseen.append(folder.relative_to(root).as_posix())
    return [(path, info.st_size) for path, info in found], unseen


def _routes(root: Path, src: Path, tests: Path | None, details: CappedDetails
            ) -> tuple[list[Found], int]:
    collector, count = Collector(), 0
    files, unseen = _files(root, src, lambda name: PurePosixPath(name).suffix.lower()
                           in SUFFIXES | _UNREAD or bool(_SPRING_CONFIG.fullmatch(name)), details)
    configs = []
    for path, size in files:
        short = PurePosixPath(path.relative_to(src).as_posix())
        label = path.relative_to(root).as_posix()
        if _is_test(short) or (tests is not None and path.is_relative_to(tests)):
            continue
        if short.suffix.lower() in _UNREAD:
            if not short.name.endswith(".gradle.kts"):
                collector.routes.unknown(label, "linguaggio non gestito")
            continue
        config = bool(_SPRING_CONFIG.fullmatch(path.name))
        text = _read(root, path, size, details)
        if text is None:
            unseen.append(label)
        elif config:
            configs.append(CONTEXT_PATH.search(text) is not None)
        else:
            collector.read(label, text, str(short))
        count += not config
    if any(configs):
        collector.spring.append("configurazione")
    for where in unseen:
        collector.routes.unknown(where, "non è stato letto")
    found = collector.finish()
    if count and not any(route.known for route in found):
        found.append(Found((), "", False, src.relative_to(root).as_posix(),
                           "nessuna rotta riconosciuta nel codice"))
    return found, count


def _requests(root: Path, folder: Path, mixed: bool, details: CappedDetails
              ) -> tuple[list[apitests.Request | str], int]:
    """Le richieste dei test; una stringa e un file o una cartella che non si e potuto leggere."""
    files, out = _files(root, folder, lambda name: PurePosixPath(name).suffix.lower()
                        in testsrc.SUFFIXES, details)
    count = 0
    for path, size in files:
        if mixed and not _is_test(PurePosixPath(path.relative_to(folder).as_posix())):
            continue
        label = path.relative_to(root).as_posix()
        count += 1
        text = _read(root, path, size, details)
        found = None if text is None else apitests.read(label, text)
        out += [label] if found is None else found
    return out, count


# ---------------------------------------------------------------- confronto con il contratto

def _prefixes(doc: dict, item: dict, op: dict) -> list[str | None]:
    """Il percorso di base di ogni `servers`, `None` se contiene variabili."""
    servers = next((s for s in (op.get("servers"), item.get("servers"), doc.get("servers"))
                    if isinstance(s, list) and s), [])
    out: dict[str | None, None] = {}
    for server in servers[:20]:
        url = server.get("url") if isinstance(server, dict) else None
        try:
            path = urlsplit(url).path if isinstance(url, str) else ""
        except ValueError:
            path = "{"
        out[None if "{" in path else path.rstrip("/")] = None
    return list(out) or [""]


def _loose(path: str) -> str:
    return path.rstrip("/").lower()


class _Index:
    """Le rotte per metodo e percorso: ogni operazione si cerca senza scorrerle tutte."""

    def __init__(self, routes: list[Found]) -> None:
        self.exact: set[tuple[str, str]] = set()
        self.near: dict[tuple[str, str], str] = {}  # a meno di maiuscole, barra finale e metodo
        self.doubts: list[Found] = []
        for route in routes:
            if not route.known:
                if len(self.doubts) < MAX_DOUBTS:
                    self.doubts.append(route)
                continue
            for method in route.methods or METHODS:
                if route.methods:
                    self.exact.add((method, route.path))
                self.near.setdefault((method, _loose(route.path)), f"{route.where}: " + (
                    "il percorso differisce per la barra finale o per le maiuscole"
                    if route.methods else "la rotta non dice quali metodi accetta"))

    def find(self, method: str, path: str, prefixes: list[str | None]) -> tuple[str, list[str]]:
        """(`implemented`, `uncertain` o `missing`, motivi)."""
        path = _normalized(path)
        fulls = [prefix + path for prefix in prefixes if prefix is not None]
        if any((method, full) in self.exact for full in fulls):
            return "implemented", []
        reasons = [self.near[key] for full in fulls
                   if (key := (method, _loose(full))) in self.near]
        if not reasons and method == "HEAD" and any(("GET", full) in self.exact for full in fulls):
            reasons = ["la rotta GET può rispondere anche a HEAD"]
        if not reasons and (method, _loose(path)) in self.near:
            where = self.near[method, _loose(path)].rpartition(": ")[0]
            reasons = [f"{where}: la rotta non ha il percorso di base di servers"]
        if not reasons and None in prefixes:
            reasons = ["il percorso di base di servers contiene variabili"]
        if not reasons:  # prima i dubbi che finiscono come l'operazione
            text = _loose(path)
            doubts = sorted(self.doubts, key=lambda d: not (d.path and text.endswith(
                _loose(d.path))))
            reasons = [f"{d.where}: {d.reason}" for d in doubts]
        reasons = list(dict.fromkeys(reasons))
        return ("uncertain", reasons[:MAX_REASONS]) if reasons else ("missing", [])


class _Tested:
    """Le operazioni chiamate dai test. Una richiesta vale per l'operazione piu specifica che il
    suo percorso puo indicare."""

    def __init__(self, operations: list[tuple], requests: list) -> None:
        self.sure: set[int] = set()
        self.maybe: dict[int, dict[str, None]] = {}
        self.unread = [r for r in requests if isinstance(r, str)]
        self.open: dict[str, dict[str, None]] = {}  # richieste senza un percorso leggibile
        self.left = MAX_COMPARISONS
        by_size: dict[tuple[str, int], dict[tuple[str, ...], list[int]]] = {}
        for number, (method, path, prefixes) in enumerate(operations):
            path = _normalized(path)
            for prefix in dict.fromkeys(("", *(p for p in prefixes if p))):
                parts = tuple((prefix + path).strip("/").split("/"))
                by_size.setdefault((method, len(parts)), {}).setdefault(parts, []).append(number)
        seen = set()
        for request in requests:
            if isinstance(request, str):
                continue
            key = (request.method, request.segments, not request.doubt)
            if key in seen:
                continue
            seen.add(key)
            for method in (request.method,) if request.method else METHODS:
                if request.segments is None:
                    known = self.open.setdefault(method, {})
                    known[f"{request.where}: {request.doubt}"] = None
                else:
                    self._match(request, by_size.get((method, len(request.segments)), {}))

    def _match(self, request: apitests.Request, templates: dict) -> None:
        self.left -= len(templates)
        if self.left < 0:
            return
        best, chosen, exact = None, [], False
        for template, numbers in templates.items():
            score, clear = [], True
            for wanted, given in zip(template, request.segments):
                computed = apitests.ANY in given or (given[:1] in "{:" and given != "")
                if "{}" in wanted:
                    if wanted != "{}" and not computed and not re.fullmatch(
                            ".+".join(map(re.escape, wanted.split("{}"))), given):
                        break
                    if not given:
                        break
                    score.append(1)
                elif computed:  # `/${risorsa}`: potrebbe essere questo segmento
                    clear = False
                    score.append(0)
                elif wanted == given:
                    score.append(2)
                else:
                    break
            else:
                if best is None or score > best:
                    best, chosen, exact = score, [], clear
                if score == best:
                    chosen += numbers
        for number in chosen:
            if exact and not request.doubt:
                self.sure.add(number)
            else:
                known = self.maybe.setdefault(number, {})
                if len(known) < MAX_REASONS:
                    known[f"{request.where}: " + (
                        request.doubt or "una parte fissa del percorso è calcolata")] = None

    def find(self, number: int, method: str) -> tuple[str, list[str]]:
        if number in self.sure:
            return "tested", []
        reasons = [*self.maybe.get(number, ()), *self.open.get(method, ())]
        reasons += [f"{clip(where)}: non è stato letto" for where in self.unread]
        if self.left < 0:
            reasons.append("troppe richieste nei test per confrontarle tutte")
        return ("uncertain", reasons[:MAX_REASONS]) if reasons else ("missing", [])
