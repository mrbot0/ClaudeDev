"""Tracciabilita di accettazione (M8 del piano 2A): requisiti, test che li citano ed esiti.

`trace` collega i requisiti attivi ai test e agli esiti JUnit e prepara la matrice; `report`
rilegge la matrice completata dall'agente, rifa lo stesso collegamento e confronta i due. In
entrambi un dato che manca non diventa mai un esito positivo. Un requisito e coperto da un esito
verde, piu recente dei sorgenti dei test, il cui nome contiene il titolo con l'ID scritto nei
sorgenti; un ID in un commento o in un'annotazione vale solo se il test si riconosce senza dubbi.
Un esito rosso che cita il requisito lo rende sempre `fallito`."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from avt import inputs, junit, requirements, testsrc
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.redact import redact
from avt.requirements import Document, Requirement
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.trace import EXCLUDED_DIRS
from avt.walk import bounded_walk

DEFAULT_REQUIREMENTS = ".team-memory/progetto/requisiti/requisiti.md"
MAX_WALK_ENTRIES = 10_000
MAX_TOTAL_BYTES = 50 * 1024 * 1024  # sorgenti dei test letti in tutto
MAX_REQUIREMENTS = 5_000
MAX_RESULT_FILES = 200
MAX_COMPARISONS = 5_000_000  # confronti tra titoli ed esiti con lo stesso ID
MAX_GAPS = 1_000
_ROW_TESTS = 5  # test elencati in una riga della matrice
_CELL_CHARS = 120
_LOCATOR_PARTS = 20
_SECOND = 10 ** 9
_SAME_NAME = 50  # oltre, tra i test con lo stesso nome nessuno e riconoscibile

COVERED, FAILING, SKIPPED, NO_RESULT, NOT_CITED, DOUBTFUL = OUTCOMES = (
    "coperto", "fallito", "saltato", "senza esito", "non citato", "dubbio")
_REASON = {
    SKIPPED: "lo citano solo test saltati o che devono fallire (xfail, test.fail): non provano "
             "niente",
    NO_RESULT: "il test che lo cita non ha un esito riconoscibile nei risultati (rilancia la suite; "
               "se l'ID è in un commento o in un'annotazione, mettilo nel nome del test)",
    NOT_CITED: "nessun test lo cita: metti l'ID nel nome del test che lo verifica",
    DOUBTFUL: "il test che lo cita non ne verifica con certezza il criterio di accettazione",
}
_NOTHING = "—"
_COLUMNS = ("Requisito", "Priorità", "Codice", "Test", "Esito")
_CELL_SEP = re.compile(r"(?<!\\)\|")
_RULE = re.compile(r":?-+:?")
_LOCATOR_SEP = re.compile(r"[./\\:$+]+")
_EXTENSION = re.compile(r"\.[^./\\]*\Z")
_FUNCTION_NAME = re.compile(r"\s*([\w.:$]+)[\[(].*[\])]\s*\Z", re.DOTALL)
_BLANKS = re.compile(r"[\s_]+")
_LAST_NAME = re.compile(r"::|\.")
_GROUP_SEPS = (" > ", " › ")
_GROUPS = re.compile(r" [>›] |::|[/.$]")
_ONLY_ID = re.compile(r"[\W_]*(?:REQ|NFR)[-_][0-9]{4}[\W_]*")
_GO_MODULE = re.compile(r"^module\s+\"?([^\s\"]+)", re.MULTILINE)
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


@dataclass
class Row:
    req: Requirement
    outcome: str = NOT_CITED
    tests: list[str] = field(default_factory=list)  # i primi _ROW_TESTS
    tests_total: int = 0


@dataclass
class _Source:
    file: str
    suffix: str
    folder: tuple[str, ...]  # cartelle e nome senza estensione, divisi come un classname
    stem: tuple[str, ...]
    test: testsrc.SourceTest
    package: tuple[str, ...]  # in Go il percorso di importazione, se c'e `go.mod`


@dataclass
class _Title:
    where: str  # file:riga
    pieces: list[str]  # le parti fisse
    only_id: bool
    homes: set[tuple[str, tuple[str, ...]]] = field(default_factory=set)  # (estensione, package)


# ---------------------------------------------------------------- requisiti

def _priority(req: Requirement) -> str:
    """`must`, `should`, `could`, `won't`, oppure `nfr` per un NFR. Una priorita assente o non
    riconosciuta vale `must`: nel dubbio il requisito va coperto."""
    if req.kind == "NFR":
        return "nfr"
    words = req.field("Priorità").strip(" *_`").replace("’", "'").casefold().split()
    first = words[0].strip(".,;:") if words else ""
    return {"wont": "won't"}.get(first, first) if first in (
        "should", "could", "won't", "wont") else "must"


def _load(root: Path, arg: str) -> tuple[Document, dict[str, Requirement], list[Detail]]:
    """(documento, requisiti attivi per ID, problemi). Un titolo malformato e un errore: il suo
    requisito non sarebbe tracciato."""
    doc = requirements.load(root, arg)
    active: dict[str, Requirement] = {}
    problems = list(doc.problems)
    for req in doc.requirements:
        if not req.active:
            continue
        if req.id in active:
            problems.append(Detail("ID_DUPLICATE", "error", f"{req.id} è definito più di una volta",
                                   f"{clip(doc.where)}:{req.line}"))
            if _priority(active[req.id]) == "must":
                continue
        active[req.id] = req
    if len(active) > MAX_REQUIREMENTS:
        raise AvtError("INPUT_TOO_LARGE", f"Oltre {MAX_REQUIREMENTS} requisiti attivi",
                       status="fail")
    return doc, active, problems


def _no_requirements(where: str) -> Detail:
    return Detail("NO_REQUIREMENTS", "warning", "Nessun requisito attivo nel documento: niente da "
                                                "verificare", clip(where))


def _gap(req: Requirement, outcome: str, where: str, reason: str = "") -> Detail | None:
    """Il rilievo di un requisito non coperto; `None` se e coperto o fuori ambito (`Won't`)."""
    name = f"{req.id} ({clip(req.title, 80) or 'senza titolo'})"
    if outcome == FAILING:
        return Detail("REQ_TEST_FAILING", "error", f"{name}: un test che lo cita fallisce", where)
    priority = _priority(req)
    if outcome == COVERED or priority == "won't":
        return None
    return Detail("REQ_NOT_COVERED", "error" if priority == "must" else "warning",
                  f"{name}: {reason or _REASON[outcome]}", where)


def _status(details: CappedDetails, complete: bool) -> str:
    if details.error_total:
        return "fail"
    return "pass" if complete else "not_run"


# ---------------------------------------------------------------- test ed esiti

@dataclass
class _Sources:
    """I sorgenti di `--tests`, letti una volta."""
    tests: list[_Source] = field(default_factory=list)
    titles: dict[str, dict[str, _Title]] = field(default_factory=dict)  # ID -> titolo
    failing: set[str] = field(default_factory=set)  # ID di un test che deve fallire
    paths: set[tuple[str, ...]] = field(default_factory=set)  # le code dei percorsi dei file
    newest: int = 0  # ultima modifica, in ns


def _read_sources(root: Path, base: Path, details: CappedDetails) -> _Sources:
    found, truncated = bounded_walk(
        root, base, accept=lambda n: PurePosixPath(n).suffix.lower() in testsrc.SUFFIXES,
        max_entries=MAX_WALK_ENTRIES, skipped=details,
        skip_dir=lambda n: n in EXCLUDED_DIRS or n == "__pycache__")
    if truncated:
        raise AvtError("INPUT_TOO_LARGE", f"--tests: oltre {MAX_WALK_ENTRIES} voci: indica una "
                                          "cartella più precisa", status="fail")
    if sum(info.st_size for _, info in found) > MAX_TOTAL_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"--tests: oltre {MAX_TOTAL_BYTES} byte di sorgenti",
                       status="fail")
    out = _Sources()
    bases: set[str] = set()
    modules: dict[str, list[testsrc.SourceFile]] = {}
    go_modules: dict[Path, tuple[str, ...] | None] = {}
    for path, info in found:
        rel = rel_posix(root, path)
        # un orario senza frazioni viene da un orologio meno preciso (fino a 2 s)
        out.newest = max(out.newest, info.st_mtime_ns
                         + (0 if info.st_mtime_ns % _SECOND else 2 * _SECOND))
        try:
            _, text = inputs.read_text(root, rel, label="file di test",
                                       missing_code="INPUT_NOT_FOUND")
        except AvtError as exc:
            details.add(Detail("FILE_SKIPPED", "warning", f"File non letto: {exc.message}",
                               clip(rel)))
            continue
        scanned = testsrc.scan(text, path.name)
        if scanned is None:
            details.add(Detail("FILE_SKIPPED", "warning", "File Python con errori di sintassi: "
                                                          "i suoi test non sono tracciati",
                               clip(rel)))
            continue
        pure = PurePosixPath(rel)
        folder, stem = _parts(pure.parent.as_posix()), _parts(pure.stem)
        parts = folder + stem
        out.paths.update(parts[-i:] for i in range(1, min(len(parts), _LOCATOR_PARTS) + 1))
        suffix = pure.suffix.lower()
        package = _parts(scanned.package)
        home = package
        if suffix == ".go":  # senza `go.mod` vale la cartella, in radice il nome del package
            package = _go_package(root, path.parent, go_modules)
            home = package or folder[-1:] or tuple(
                p.removesuffix("_test") for p in _parts(scanned.package))
            package = package or folder or home
        out.tests += [_Source(rel, suffix, folder, stem, t, package) for t in scanned.tests]
        for line, title in scanned.titles:
            for rid in testsrc.name_refs(title):
                known = out.titles.setdefault(rid, {}).setdefault(_flat(title), _Title(
                    f"{clip(rel)}:{line}", [_flat(p) for p in title.split("…")],
                    bool(_ONLY_ID.fullmatch(title))))
                known.homes.add((suffix, home))
        bases |= scanned.failing_bases
        if suffix == ".py":
            module = pure.parent.name if pure.stem == "__init__" else pure.stem
            modules.setdefault(module, []).append(scanned)
    for source in out.tests:
        if source.test.expected_failure or bases.intersection(source.test.scopes[-1:]):
            out.failing.update(source.test.ids)
    known: dict[tuple[int, str], bool] = {}
    for file in (f for files in modules.values() for f in files):
        for word, ids in file.decorated.items():
            if _is_xfail(file, word, modules, known):
                out.failing |= ids
    return out


def _is_xfail(file: testsrc.SourceFile, name: str, modules: dict[str, list[testsrc.SourceFile]],
              known: dict[tuple[int, str], bool]) -> bool:
    """Vero se in `file` `name` vale `xfail`: lo definisce cosi, o lo importa da un file che lo fa."""
    key = (id(file), name)
    if key not in known:
        known[key] = False  # anche per un giro di importazioni
        used = file.defined.get(name)
        found = name in file.aliases or any(
            word != name and _is_xfail(file, word, modules, known) for word in used or ())
        if not found and (used is None or name in used):
            origins = ([file.imported[name]] if name in file.imported
                       else [(module, name) for module in file.modules])
            found = any(_is_xfail(other, original, modules, known)
                        for module, original in origins for other in modules.get(module, ()))
        known[key] = found
    return known[key]


def _go_package(root: Path, folder: Path, known: dict[Path, tuple[str, ...] | None]
                ) -> tuple[str, ...] | None:
    """Il percorso di importazione di una cartella Go secondo il `go.mod` piu vicino."""
    if folder not in known:
        found = None
        if (folder / "go.mod").is_file():
            _, text = inputs.read_text(root, rel_posix(root, folder / "go.mod"), label="go.mod",
                                       missing_code="INPUT_NOT_FOUND")
            match = _GO_MODULE.search(text)
            found = _parts(match[1]) if match else None
        elif folder != root:
            above = _go_package(root, folder.parent, known)
            found = above and above + _parts(folder.name)
        known[folder] = found
    return known[folder]


# ---------------------------------------------------------------- esiti

def _parts(path: str) -> tuple[str, ...]:
    return tuple(p for p in _LOCATOR_SEP.split(path) if p)


def _flat(text: str) -> str:
    """Spazi e `_` uguali: Go scrive `REQ-0001_vuoto` il sottotest `REQ-0001 vuoto`."""
    return _BLANKS.sub("_", text).strip("_")


def _plain(name: str) -> str:
    """Il nome di un esito senza i parametri di una funzione: `test_a[REQ-0001]` -> `test_a`,
    `Valida(id: "REQ-0001")` -> `Valida`. Un ID li dentro e un dato, non una citazione."""
    match = _FUNCTION_NAME.match(name)
    return match[1] if match else name.strip().removesuffix("()")


def _bare(name: str) -> set[str]:
    """I nomi con cui un esito puo indicare una dichiarazione: intero o senza gruppi, modulo e
    sottotest."""
    out = {name, *(name.rsplit(sep, 1)[-1] for sep in _GROUP_SEPS)}
    if not any(ch.isspace() for ch in name):
        first = name.split("/", 1)[0]
        out |= {first, _LAST_NAME.split(first)[-1]}
    return out


def _names(source: _Source) -> set[str]:
    """I nomi di un test nei risultati: in JavaScript anche con i titoli dei gruppi davanti."""
    test = source.test
    if source.suffix not in testsrc.JS or None in test.scopes:
        return {test.name}
    return {test.name, *(sep.join((*test.scopes, test.name)) for sep in (" ", *_GROUP_SEPS))}


def _places(source: _Source) -> list[tuple[str, ...]]:
    """Come un esito puo indicare dov'e il test: cartelle, file e classi, o package e classi."""
    test, path = source.test, source.folder + source.stem
    if source.suffix in testsrc.JS:
        return [path]
    if source.suffix == ".py":
        return [path + test.scopes]
    if source.suffix == ".go":
        return [source.package]
    inner = test.scopes or source.stem
    return [source.folder + inner, *([source.package + inner] if source.package else [])]


def _same_place(source: _Source, case: junit.Case) -> bool:
    """Vero se file e classe dell'esito, quando ci sono, sono quelli del test: il percorso piu corto
    deve essere la fine dell'altro."""
    where, places = case.classname, _places(source)
    if source.suffix in testsrc.JS:
        where = case.file or case.classname
        if PurePosixPath(where).suffix.lower() in testsrc.SUFFIXES:
            where = _EXTENSION.sub("", where)
        elif "/" not in where:  # jest-junit: il titolo, non il file
            return True
    elif not where and case.file:
        where, places = _EXTENSION.sub("", case.file), [source.folder + source.stem]
    found = _parts(where)
    return not found or any(p and found[-len(p):] == p[-len(found):] for p in places)


class _Evidence:
    """Gli ID che un esito prova. Un verde vale per un ID in due soli modi: il suo nome contiene il
    titolo, scritto nei sorgenti, che ha quell'ID; oppure c'e una sola dichiarazione con quel nome
    in quel file e classe, e lo cita (commento o annotazione). Un rosso vale sempre."""

    def __init__(self, root: Path, base: Path, sources: _Sources) -> None:
        self.root, self.base, self.sources = root, base, sources
        self.declared: dict[str, list[_Source]] = {}
        self.places: dict[str, dict[tuple[str, ...], list[_Source]]] = {}  # per i nomi ripetuti
        self.cited: dict[str, set[str]] = {}  # nome -> ID di tutti i test con quel nome
        self.computed: list[tuple[list[str], list[str]]] = []  # (parti fisse, ID)
        self.files: dict[tuple[str, ...], bool] = {}  # percorso -> file fuori da `--tests`
        self.comparisons = 0
        for source in sources.tests:
            test = source.test
            if test.pieces is not None:
                if test.ids:
                    self.computed.append(([_flat(p) for p in test.pieces], test.ids))
                continue
            for name in _names(source):
                self.declared.setdefault(name, []).append(source)
                if test.ids:
                    self.cited.setdefault(name, set()).update(test.ids)

    def _count(self, comparisons: int) -> None:
        self.comparisons += comparisons
        if self.comparisons > MAX_COMPARISONS:
            raise AvtError("INPUT_TOO_LARGE", "Troppi test ed esiti con lo stesso ID: indica una "
                                              "cartella più precisa con --tests", status="fail")

    def _belongs(self, case: junit.Case, title: _Title) -> bool:
        """Vero se file, package o cartella dell'esito, quando ci sono, possono essere quelli di un
        file di `--tests` con quel titolo: altrimenti e il test di un altro componente."""
        for path in (case.file, case.classname):
            if PurePosixPath(path).suffix.lower() in testsrc.SUFFIXES:
                names = [n for n in re.split(r"[/\\]", path)
                         if n not in ("", ".", "..") and ":" not in n]
                # il percorso intero, poi senza le prime cartelle: un container ne ha altre
                return not self._elsewhere(names[i:] for i in range(min(len(names), _LOCATOR_PARTS)))
        found = _parts(case.classname)
        for suffix, package in title.homes:
            if suffix == ".py":  # in coda possono stare classi
                if not self._elsewhere((*found[:i - 1], found[i - 1] + ".py") for i in range(
                        min(len(found), _LOCATOR_PARTS), 0, -1)):
                    return True
            elif suffix in testsrc.JS or not package or not found:
                return True
            elif suffix == ".go":
                if found[-len(package):] == package[-len(found):]:
                    return True
            elif len(found) == 1 or found[:len(package)] == package:
                return True
        return False

    def _elsewhere(self, paths: Iterable[Sequence[str]]) -> bool:
        """Vero se il primo di `paths` che indica un file esistente e fuori da `--tests`."""
        for names in map(tuple, paths):
            if _parts(_EXTENSION.sub("", "/".join(names))) in self.sources.paths:
                return False
            if names not in self.files:
                file = self.root.joinpath(*names)
                self.files[names] = file.is_file() and not file.is_relative_to(self.base)
            if self.files[names]:
                return True
        return False

    def red(self, case: junit.Case) -> set[str]:
        out = set(testsrc.name_refs(f"{case.classname} {case.name}"))
        for name in _bare(case.name.strip()) | _bare(_plain(case.name)):
            out |= self.cited.get(name, set())
        written = _flat(case.name)
        self._count(len(self.computed))
        for pieces, ids in self.computed:
            if all(piece in written for piece in pieces):
                out.update(ids)
        return out

    def green(self, case: junit.Case) -> tuple[set[str], bool]:
        """(ID provati, vero se l'esito ne nomina un altro senza provarlo)."""
        plain = _plain(case.name)
        written = _flat(f"{case.classname} {plain}")
        named = testsrc.name_refs(written)
        groups = [_flat(g) for g in _GROUPS.split(f"{case.classname} > {plain}")] if named else []
        out = set()
        for rid in named:
            titles = self.sources.titles.get(rid, {})
            known = titles.get(_flat(plain))
            if known is None or not self._belongs(case, known):
                self._count(len(titles))
                if not any((any(g.startswith(max(t.pieces, key=len)) for g in groups) if t.only_id
                            else all(p in written for p in t.pieces)) and self._belongs(case, t)
                           for t in titles.values()):
                    continue
            out.add(rid)
        source = self._only(plain, case)
        if source is not None:
            out.update(source.test.ids)
        return out, not out.issuperset(named)

    def _only(self, plain: str, case: junit.Case) -> _Source | None:
        """L'unica dichiarazione che puo avere dato l'esito, `None` se sono di piu o nessuna."""
        near = {id(s): s for name in _bare(plain) for s in self._near(name, case)}
        if len(near) > _SAME_NAME:
            return None
        found = [s for s in near.values() if _same_place(s, case) and (
            s.suffix not in testsrc.JS or None in s.test.scopes or plain in _names(s))]
        return found[0] if len(found) == 1 else None

    def _near(self, name: str, case: junit.Case) -> list[_Source]:
        """I test con quel nome; se sono molti, solo quelli la cui posizione finisce come quella
        dell'esito o viceversa, cosi non si confronta ogni test con ogni esito."""
        same = self.declared.get(name, [])
        if len(same) <= _SAME_NAME:
            return same
        if name not in self.places:
            index = self.places[name] = {}
            for source in same:
                # con "" davanti la posizione e intera, altrimenti ne e solo la fine
                for place in {*_places(source), source.folder + source.stem}:
                    for key in (("", *place), *(place[-i:] for i in range(1, len(place) + 1))):
                        index.setdefault(key, []).append(source)
        index, out = self.places[name], []
        for where in {case.classname, *(_EXTENSION.sub("", w) for w in (case.classname, case.file))}:
            parts = _parts(where)[-_LOCATOR_PARTS:]
            for key in (parts, *(("", *parts[-i:]) for i in range(1, len(parts) + 1))):
                out += index.get(key, ())[:_SAME_NAME + 1]
        return out


def _outcome(seen: set[str], cited: bool) -> str:
    if "failed" in seen:
        return FAILING
    if seen & {"passed", "flaky"}:
        return COVERED
    if seen:
        return SKIPPED
    return NO_RESULT if cited else NOT_CITED


def _read_results(root: Path, results: list[str], newest: int, details: CappedDetails
                  ) -> tuple[list[tuple[junit.Case, bool]], bool]:
    """([(esito, vero se il suo file e fresco)], vero se tutti i file lo sono). Un file piu vecchio
    dei sorgenti dei test non dice niente del codice attuale: potrebbe parlare di test cancellati,
    spostati o disattivati."""
    cases: list[tuple[junit.Case, bool]] = []
    old: list[str] = []
    outside, first = 0, ""
    for arg in results:
        _, path = inputs.resolve(root, arg, kind="file", label="--results",
                                 missing_code="INPUT_NOT_FOUND")
        fresh = path.stat().st_mtime_ns >= newest
        if not fresh:
            old.append(arg)
        loaded = junit.load(root, arg)
        cases += [(case, fresh) for case in loaded.cases]
        outside += loaded.errors_total
        first = first or "".join(loaded.errors[:1])
        if len(cases) > junit.MAX_CASES:
            raise AvtError("INPUT_TOO_LARGE", f"--results: oltre {junit.MAX_CASES} test",
                           status="fail")
    if outside:
        details.add(Detail("RUN_ERROR", "error",
                           f"I risultati contengono {outside} errori fuori dai test, la suite non "
                           f"è completa: {clip(redact(first), 100)}"))
    if old:
        details.add(Detail("RESULT_STALE", "warning",
                           "Risultati più vecchi dell'ultima modifica ai test, non valgono: rilancia "
                           f"i test. File: {clip(', '.join(old), 100)}"))
    return cases, not old


def _trace_tests(root: Path, active: dict[str, Requirement], tests_arg: str, results: list[str],
                 details: CappedDetails) -> tuple[list[Row], dict, bool]:
    """(righe della matrice, conti, vero se i risultati ci sono e sono freschi); in `details` tutto
    cio che non riguarda un singolo requisito. La usano `trace` e `report`: stesso esito."""
    if len(results) > MAX_RESULT_FILES:
        raise AvtError("ARGS_INVALID", f"--results: al massimo {MAX_RESULT_FILES} file")
    root, base = inputs.resolve(root, tests_arg, kind="dir", label="--tests",
                                missing_code="PATH_NOT_FOUND")
    sources = _read_sources(root, base, details)
    cases, fresh = _read_results(root, results, sources.newest, details)
    rows, orphans = _collect(active, sources, cases, _Evidence(root, base, sources), details)
    if not sources.tests and not sources.titles:
        details.add(Detail("NO_TEST_FILES", "warning", "Nessun test riconosciuto nella cartella",
                           clip(tests_arg)))
    return rows, {"tests": len(sources.tests), "results": len(cases),
                  "orphans": orphans}, bool(results) and fresh


def _collect(active: dict[str, Requirement], sources: _Sources,
             cases: list[tuple[junit.Case, bool]], evidence: _Evidence, details: CappedDetails
             ) -> tuple[list[Row], int]:
    """Le righe della matrice, in ordine di documento, e il numero dei test orfani."""
    seen: dict[str, set[str]] = {rid: set() for rid in active}
    tests: dict[str, dict[str, None]] = {rid: {} for rid in active}
    orphans: dict[str, set[str]] = {}  # file:riga -> ID
    for source in sources.tests:
        where = f"{clip(source.file)}:{source.test.line}"
        for rid in source.test.ids:
            if rid in active:
                tests[rid][f"{clip(source.file, 80)}::{clip(source.test.name, 80)}"] = None
            else:
                orphans.setdefault(where, set()).add(rid)
    for rid, titles in sources.titles.items():
        for name, title in titles.items():
            if rid not in active:
                orphans.setdefault(title.where, set()).add(rid)
            elif not tests[rid]:
                tests[rid][f"{clip(title.where, 80)}::{clip(redact(name), 80)}"] = None
    for where, ids in orphans.items():
        details.add(Detail("ORPHAN_TEST", "warning", "Test che cita requisiti assenti o rimossi: "
                           f"{clip(', '.join(sorted(ids)))}", where))
    unproved = flaky = 0
    for case, fresh in cases:
        if case.outcome == "failed":
            for rid in evidence.red(case) & active.keys():
                seen[rid].add("failed")
                if not tests[rid]:
                    tests[rid][clip(redact(_plain(case.name)), 100)] = None
        elif fresh:
            ids, other = evidence.green(case)
            unproved += other
            flaky += case.outcome == "flaky" and bool(ids)
            for rid in ids & active.keys():
                seen[rid].add("skipped" if rid in sources.failing else case.outcome)
    if unproved:
        details.add(Detail("RESULT_STALE", "warning",
                           f"{unproved} esiti nominano un requisito, ma nessun titolo di test in "
                           "--tests ha quel testo (o sono di un'altra cartella): non contano"))
    if flaky:
        details.add(Detail("TEST_FLAKY", "warning",
                           f"{flaky} test che citano requisiti sono verdi solo dopo una ripetizione"))
    rows = [Row(req, _outcome(seen[rid], bool(tests[rid])), list(tests[rid])[:_ROW_TESTS],
                len(tests[rid])) for rid, req in active.items()]
    return rows, len(orphans)


def _nothing_covered(rows: int, covered: int, details: CappedDetails) -> None:
    """La stessa regola per `trace` e `report`; con un errore il motivo e gia detto."""
    if rows and not covered and not details.error_total:
        details.add(Detail("NO_TESTS_RUN", "warning", "Nessun requisito coperto da un test verde"))


def trace(root: Path, requirements_arg: str, tests_arg: str, results: list[str]
          ) -> tuple[str, dict, list[Detail]]:
    """`trace-tests.py`: (stato, dati, rilievi). `fail` se un requisito `Must` non ha un test verde
    o un test che cita un requisito fallisce; senza risultati freschi, senza requisiti o se nessun
    requisito e coperto l'esito e `not_run`, mai `pass`."""
    root = Path(root)
    doc, active, problems = _load(root, requirements_arg)
    details = CappedDetails()
    details.extend(problems)
    rows, totals, valid = _trace_tests(root, active, tests_arg, results, details)
    where = clip(doc.where)
    for row in rows:
        if valid or row.outcome in (NOT_CITED, FAILING):  # gli altri senza esiti non si giudicano
            gap = _gap(row.req, row.outcome, f"{where}:{row.req.line}")
            if gap:
                details.add(gap)
    counts = Counter(row.outcome for row in rows)
    if not rows:
        details.add(_no_requirements(doc.where))
    if valid:
        _nothing_covered(len(rows), counts[COVERED], details)
    elif not results:
        details.add(Detail("RESULTS_MISSING", "warning", "Senza --results si vede solo quali test "
                                                         "citano un requisito, non se sono verdi"))
    extra = {"requirements": len(rows), "covered": counts[COVERED], "failing": counts[FAILING],
             "skipped": counts[SKIPPED], "no_result": counts[NO_RESULT],
             "not_cited": counts[NOT_CITED], **totals, "rows": rows,
             "matrix_md": matrix_text(rows)}
    return _status(details, valid and bool(counts[COVERED])), extra, details.result()


# ---------------------------------------------------------------- matrice

def _cell(text: str) -> str:
    """Testo su una riga, senza segni che aprono HTML o una nuova colonna."""
    text = "".join(ch if ch.isprintable() else " " for ch in clip(text, _CELL_CHARS))
    return (text.replace("\\", "/").replace("<", "&lt;").replace("|", "\\|").strip()
            or _NOTHING)


def _tests_cell(row: Row) -> str:
    text = "; ".join(map(_cell, row.tests)) or _NOTHING
    more = row.tests_total - len(row.tests)
    return f"{text}; altri {more}" if more else text


def matrix_text(rows: list[Row]) -> str:
    """La matrice da salvare in `progetto/accettazione/matrice.md`; `Codice` la completa l'agente."""
    lines = ["# Matrice di accettazione", "", f"| {' | '.join(_COLUMNS)} |",
             "|" + "---|" * len(_COLUMNS)]
    for row in rows:
        priority = "NFR" if row.req.kind == "NFR" else _cell(row.req.field("Priorità"))
        lines.append(f"| {row.req.id} {_cell(row.req.title)} | {priority} | {_NOTHING} "
                     f"| {_tests_cell(row)} | {row.outcome} |")
    return "\n".join(lines) + "\n"


def _cells(line: str) -> list[str]:
    line = line.strip().removeprefix("|")
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [cell.strip() for cell in _CELL_SEP.split(line)]


def _visible_lines(text: str) -> list[str]:
    """Le righe del documento, vuote dove chi legge non vede testo normale: commenti HTML (anche
    non chiusi) e blocchi di codice."""
    out: list[str] = []
    fence = ""
    comment = False
    for line in text.split("\n"):
        mark = None if comment else _FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not line[mark.end():].strip():
                fence = ""
            line = ""
        elif mark:
            fence, line = mark[1], ""
        else:
            kept, pos = [], 0
            while pos < len(line):
                found = line.find("-->" if comment else "<!--", pos)
                end = len(line) if found < 0 else found
                if not comment:
                    kept.append(line[pos:end])
                if found < 0:
                    break
                pos = end + (3 if comment else 4)
                comment = not comment
            line = "".join(kept)
        out.append(line)
    return out


def _matrix_rows(text: str) -> list[tuple[int, list[str]]]:
    """(riga, celle) delle tabelle che hanno le colonne della matrice."""
    out: list[tuple[int, list[str]]] = []
    inside = seen = False
    header = [c.casefold() for c in _COLUMNS]
    for number, line in enumerate(_visible_lines(text), start=1):
        if not line[:4].lstrip(" ").startswith("|"):  # da quattro spazi in poi e codice
            inside = False
            continue
        cells = _cells(line)
        if [c.casefold() for c in cells] == header:
            inside = seen = True
        elif inside and not all(_RULE.fullmatch(c) for c in cells):
            out.append((number, cells))
    if not seen:
        raise AvtError("MATRIX_INVALID", "Manca la tabella con le colonne "
                       + ", ".join(_COLUMNS), status="fail")
    return out


def _altered(row: Row, outcome: str, tests: str) -> str | None:
    """Che cosa non torna tra una riga della matrice e i test. L'agente puo solo abbassare
    `coperto` a `dubbio`."""
    if outcome != row.outcome and (outcome, row.outcome) != (DOUBTFUL, COVERED):
        return f"la matrice dice {outcome}, i test dicono {row.outcome}"
    if outcome == COVERED and tests != _tests_cell(row):
        return "la colonna Test non è quella ricavata dai test"
    return None


def report(root: Path, matrix_arg: str, requirements_arg: str = DEFAULT_REQUIREMENTS,
           tests_arg: str | None = None, results: list[str] | None = None
           ) -> tuple[str, dict, list[Detail]]:
    """`acceptance-report.py`: (stato, dati, rilievi). Priorita ed elenco dei requisiti vengono dal
    documento, non dalla matrice: una riga tolta o declassata non nasconde un requisito. Gli esiti
    si ricalcolano da `tests_arg` e `results` e devono essere quelli della matrice; senza, la matrice
    non e verificata e lo stato non e mai `pass`."""
    root = Path(root)
    if (tests_arg is None) != (not results):
        raise AvtError("ARGS_INVALID", "--tests e --results vanno indicati insieme")
    path, text = inputs.read_text(root, matrix_arg, label="matrice",
                                  missing_code="INPUT_NOT_FOUND")
    doc, active, problems = _load(root, requirements_arg)
    details = CappedDetails()
    details.extend(problems)
    found: dict[str, Row] = {}
    valid = False
    if tests_arg is not None and results:
        rows, _, valid = _trace_tests(root, active, tests_arg, results, details)
        # con risultati vecchi si vedono solo i rossi: il resto non si puo confrontare
        found = {row.req.id: row for row in rows if valid or row.outcome == FAILING}
    where = clip(matrix_arg)
    outcomes: dict[str, str] = {}
    lines: dict[str, int] = {}

    def bad(number: int, message: str) -> None:
        details.add(Detail("MATRIX_INVALID", "error", message, f"{where}:{number}"))

    for number, cells in _matrix_rows(text):
        if len(cells) != len(_COLUMNS):
            bad(number, f"Riga con {len(cells)} celle invece di {len(_COLUMNS)}")
            continue
        first, _, code, tests, outcome = cells
        rid = first.split()[0].strip("*_`") if first else ""
        if not requirements.ID_RE.match(rid):
            bad(number, f"La riga non comincia con un ID di requisito: {clip(first, 80)}")
            continue
        if rid not in active:
            details.add(Detail("UNDEFINED_ID", "warning", f"{rid} non è un requisito attivo del "
                                                          "documento", f"{where}:{number}"))
            continue
        if rid in outcomes:
            bad(number, f"{rid} compare più di una volta")
            outcomes[rid] = ""  # quale riga vale non si sa: nessuna copre
            continue
        outcomes[rid], lines[rid] = "", number
        outcome = outcome.casefold()
        if outcome not in OUTCOMES:
            bad(number, f"{rid}: esito {clip(outcome, 40)!r} non ammesso ({', '.join(OUTCOMES)})")
        elif outcome == COVERED and tests.strip("-—– ") == "":
            bad(number, f"{rid}: coperto senza indicare il test")
        elif rid in found and (problem := _altered(found[rid], outcome, tests)):
            bad(number, f"{rid}: {problem}. Rigenera la matrice con trace-tests.py")
        else:
            outcomes[rid] = outcome
            if outcome == COVERED and code.strip("-—– ") == "":
                details.add(Detail("CODE_NOT_INDICATED", "warning",
                                   f"{rid}: manca il codice che lo realizza", f"{where}:{number}"))
    gaps = []
    for rid, req in active.items():
        outcome = outcomes.get(rid)
        if outcome == "":
            continue  # la riga ha gia un errore suo
        gap = _gap(req, outcome or NOT_CITED, f"{where}:{lines[rid]}" if outcome else where,
                   "" if outcome else "assente dalla matrice")
        if gap:
            details.add(gap)
            gaps.append({"id": rid, "title": clip(req.title), "priority": _priority(req),
                         "outcome": outcome or "assente",
                         "criteria": [clip(c) for c in
                                      req.item_list("Criteri di accettazione")[:10]]})
    counts = Counter(outcomes.values())
    if not active:
        details.add(_no_requirements(doc.where))
    _nothing_covered(len(active), counts[COVERED], details)
    if not results:
        details.add(Detail("RESULTS_MISSING", "warning", "Senza --tests e --results gli esiti della "
                                                         "matrice non sono verificati"))
    extra = {"requirements": len(active), "covered": counts[COVERED], "gaps": gaps[:MAX_GAPS],
             "gaps_total": len(gaps)}
    return _status(details, bool(counts[COVERED] and valid)), extra, details.result()
