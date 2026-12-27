"""Confronto differenziale tra il vecchio e il nuovo modulo (Q9, Q10 e Q12 del piano 2E).

Il rischio è un falso "equivalente". Perciò: si eseguono solo i comandi di project.yaml; un caso conta
come uguale solo se il vecchio ripete la sua uscita e il nuovo la ripete due volte; ciò che non è stato
confrontato si dichiara (`NOT_COMPARED`); i risultati sono legati a comandi, codice, ingressi e regole, e
il rapporto ricalcola l'esito di ogni caso dalle impronte delle sue uscite invece di fidarsi dello stato
scritto nel file. Resta fuori una falsificazione coerente del file dei risultati: per vederla si riesegue
`diff-harness.py`."""
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from avt import approvals, clock, config, inputcapture, inputs, normalize, paths, piiscan, tools
from avt.checks import timeout_from_env
from avt.errors import AvtError
from avt.ignored import ignored_folder
from avt.locking import atomic_write_text
from avt.openapi import check_argv
from avt.options import parse_yaml_map
from avt.redact import redact
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

RESULTS_VERSION = 5
MAX_CASES = 5000
MAX_SOURCE_ENTRIES = 10_000
MAX_OUTPUT = 2 * 1024 * 1024
CASE_TIMEOUT_S = 10
MAX_CASE_TIMEOUT_S = 600
TOTAL_TIMEOUT_S = 1800.0
MAX_SHOWN = 200  # differenze di cui si conserva il testo
_CLOCK_S = 1.1  # due avvii più vicini di così possono scrivere lo stesso secondo
_CLOCK_GAP_S = 60  # due orari più lontani di così, oltre alla durata delle esecuzioni, non sono la stessa ora
_STOP_AFTER = 5  # casi iniziali in cui il vecchio non parte o non finisce: inutile proseguire
_MODULE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_MODULE_KEYS = {"old", "new", "compare_stderr", "timeout_s", "sources"}
_NOT_SOURCES = {".git", ".team-memory", "node_modules", "__pycache__", ".pytest_cache"}
_STATUSES = ("equal", "different", "old_failed", "old_not_stable", "new_failed", "not_comparable", "not_run")
BUG_NEW, BUG_KEPT, ACCEPTED = "bug nel nuovo", "bug del vecchio conservato", "accettata"

# Figlio di `tools.run`, che non passa uno stdin: collega il file del caso al comando e scrive le uscite
# in byte. `tools.run` tiene il tempo massimo e chiude tutto l'albero dei processi; quando il comando finisce,
# ciò che ha lasciato in esecuzione si chiude qui: gruppo di processi, o su Windows un "job" che muore col figlio.
_LAUNCHER = """
import json, os, subprocess, sys, threading
source, folder, cap = sys.argv[1], sys.argv[2], int(sys.argv[3])
result = {"code": None, "out": False, "err": False}
if os.name == "nt":
    import ctypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = ctypes.c_void_p
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    limits = ctypes.create_string_buffer(144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112)
    limits[16:20] = (0x2800).to_bytes(4, "little")  # KILL_ON_JOB_CLOSE | BREAKAWAY_OK
    if kernel.SetInformationJobObject(job, 9, limits, len(limits)):
        kernel.AssignProcessToJobObject(job, ctypes.c_void_p(kernel.GetCurrentProcess()))
def drain(pipe, name):
    size = 0
    with open(os.path.join(folder, name), "wb") as out:
        while True:
            chunk = pipe.read1(65536)
            if not chunk:
                break
            kept = chunk[:max(cap - size, 0)]
            out.write(kept)
            size += len(kept)
            if len(kept) < len(chunk):
                result[name] = True
try:
    with open(source, "rb") as stdin:
        child = subprocess.Popen(sys.argv[4:], stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
except (OSError, ValueError):
    pass
else:
    threads = {name: threading.Thread(target=drain, args=(pipe, name), daemon=True)
               for name, pipe in (("out", child.stdout), ("err", child.stderr))}
    for thread in threads.values():
        thread.start()
    result["code"] = child.wait()
    for name, thread in threads.items():
        thread.join(5)
        if thread.is_alive():
            result[name] = True
with open(os.path.join(folder, "result.json"), "w") as out:
    json.dump(result, out)
if os.name != "nt" and os.getpgrp() == os.getpid():
    os.killpg(0, 9)
os._exit(0)
"""


# ---------------------------------------------------------------- configurazione

@dataclass
class Module:
    name: str
    old: list[str]
    new: list[str]
    compare_stderr: bool = False
    timeout_s: float = CASE_TIMEOUT_S
    sources: dict[str, tuple[str, ...]] | None = None  # per lato


class NotRun(Exception):
    """Prerequisito mancante: esito `not_run` con questo rilievo."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.detail = Detail(code, "warning", message)


def _invalid(message: str) -> AvtError:
    return AvtError("CONFIG_INVALID", message)


def _mapping(parent: dict, key: str, label: str) -> dict:
    value = parent.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _invalid(f"{label} deve essere una mappa.")
    return value


def _command(module: str, side: str, raw) -> list[str] | None:
    """La regola di forma è quella di `tools.declared_command`, che legge solo `tools.*`."""
    try:
        return tools.declared_command(side, {"tools": {side: raw}})
    except AvtError:
        raise _invalid(f"porting.modules.{module}.{side}: serve la lista di programma e argomenti, testi non "
                       "vuoti e senza NUL, per esempio [python, vecchio/main.py]") from None


def load_module(root: Path, name: str) -> Module:
    """`porting.modules.<name>` di project.yaml, controllato."""
    if not _MODULE.fullmatch(name):
        raise AvtError("ARGS_INVALID", f"Nome di modulo non valido: {clip(name)} (lettere, cifre, `.`, `_`, `-`)")
    porting = _mapping(config.load_project(root), "porting", "porting")
    raw = _mapping(_mapping(porting, "modules", "porting.modules"), name, f"porting.modules.{name}")
    unknown = sorted(clip(k) for k in raw if k not in _MODULE_KEYS)
    if unknown:
        raise _invalid(f"porting.modules.{name}: chiavi sconosciute: {', '.join(unknown[:5])}")
    old, new = _command(name, "old", raw.get("old")), _command(name, "new", raw.get("new"))
    if old is None or new is None:
        missing = " e ".join(side for side, value in (("old", old), ("new", new)) if value is None)
        raise NotRun("NO_CHECKS_CONFIGURED", f"porting.modules.{name}: manca il comando {missing} in project.yaml")
    stderr, seconds = raw.get("compare_stderr", False), raw.get("timeout_s", CASE_TIMEOUT_S)
    if not isinstance(stderr, bool):
        raise _invalid(f"porting.modules.{name}.compare_stderr: serve true o false")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < seconds <= MAX_CASE_TIMEOUT_S:
        raise _invalid(f"porting.modules.{name}.timeout_s: serve un numero di secondi fino a {MAX_CASE_TIMEOUT_S}")
    sources = raw.get("sources")
    if sources is not None:
        if not isinstance(sources, dict) or set(sources) != {"old", "new"} or not all(
                isinstance(side, list) and 0 < len(side) <= 50 and all(isinstance(s, str) and s for s in side)
                for side in sources.values()):
            raise _invalid(f"porting.modules.{name}.sources: serve una lista non vuota di file e cartelle per lato, per "
                           "esempio {old: [vecchio], new: [nuovo]}")
        sources = {side: tuple(sources[side]) for side in ("old", "new")}
    return Module(name, old, new, stderr, float(seconds), sources)


def _inside(root: Path, text: str) -> Path | None:
    """Il file o la cartella che `text` nomina sotto la radice, `None` se non è un percorso del progetto."""
    if not text or text.startswith(("//", "\\\\")):  # un percorso di rete non si guarda nemmeno
        return None
    path = Path(os.path.abspath(os.path.join(root, text)))
    try:
        return path if path != root and path.is_relative_to(root) and path.exists() else None
    except (OSError, ValueError):
        return None


def _resolved(root: Path, command: list[str]) -> list[str]:
    """Il comando con i percorsi del progetto in forma unica: `./a.py` e `a.py` sono lo stesso file."""
    return [os.path.normcase(os.path.realpath(path)) if (path := _inside(root, arg)) else
            os.path.normcase(arg) if i == 0 else arg for i, arg in enumerate(command)]


def _named_paths(root: Path, command: list[str]) -> list[Path]:
    """File e cartelle del progetto nominati da un comando, anche in `-cp a;b`, `--project=x` e `-m pacchetto`."""
    names = [command[0]] if "/" in command[0] or "\\" in command[0] else []
    for before, arg in zip(command, command[1:]):
        names += [arg, *re.split(rf"[={re.escape(os.pathsep)}]", arg)]
        if before == "-m":
            module = arg.replace(".", "/")
            names += [module, f"{module}.py"]
    return [path for path in (_inside(root, name) for name in names) if path]


def _programs(root: Path, module: Module) -> tuple[list[str], list[str]]:
    """I due comandi con l'eseguibile trovato."""
    found = []
    for side, command in (("old", module.old), ("new", module.new)):
        exe = tools.resolve(command[0], root)
        if exe is None:
            if len(command) == 1 and len(command[0].split()) > 1:
                shown = clip(", ".join(redact(command[0]).split()))  # prima si pulisce: divisa, un'opzione perde il valore
                raise _invalid(f"porting.modules.{module.name}.{side}: il comando è un testo solo, serve una lista: "
                               f"`[{shown}]`")
            raise NotRun("TOOL_NOT_INSTALLED", f"porting.modules.{module.name}.{side}: {clip(command[0])} non trovato")
        full = [exe, *command[1:]]
        try:
            check_argv(full)
        except AvtError:  # il messaggio originale ripete l'argomento, che può essere un segreto
            raise _invalid(f"porting.modules.{module.name}.{side}: un argomento contiene caratteri non ammessi per "
                           "un programma .cmd o .bat") from None
        found.append(full)
    if _resolved(root, found[0]) == _resolved(root, found[1]):
        raise _invalid(f"porting.modules.{module.name}: old e new sono lo stesso comando, il confronto non "
                       "direbbe nulla")
    return found[0], found[1]


# ---------------------------------------------------------------- impronte

def _sha(value) -> str:
    data = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=True, sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path) -> str:
    try:
        with open(path, "rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest() if hasattr(hashlib, "file_digest") \
                else _stream_sha(handle)
    except OSError:
        raise AvtError("INPUT_UNREADABLE", f"File illeggibile: {clip(path.name)}", status="fail") from None


def _stream_sha(handle) -> str:  # Python 3.10
    digest = hashlib.sha256()
    while chunk := handle.read(1024 * 1024):
        digest.update(chunk)
    return digest.hexdigest()


def list_cases(root: Path, arg: str) -> tuple[dict[str, tuple[Path, str]], list[Detail]]:
    """(caso -> (file, impronta), voci saltate). I nomi che cominciano con un punto non sono casi."""
    base_root, base = inputs.resolve(root, arg, kind="dir", label="Cartella dei casi", missing_code="INPUT_NOT_FOUND")
    skipped: list[Detail] = []
    found, cut = bounded_walk(base_root, base, accept=lambda n: True, max_entries=MAX_CASES,
                              skipped=skipped, skip_dir=lambda n: n.startswith("."))
    hidden = sum(path.name.startswith(".") for path, _ in found)
    if hidden:
        skipped.append(Detail("FILE_SKIPPED", "info", f"{hidden} file il cui nome comincia con un punto: non sono casi"))
    if cut:
        skipped.append(Detail("WALK_TRUNCATED", "warning", f"Oltre {MAX_CASES} voci: gli altri casi non si leggono"))
    cases = {}
    for path, info in found:
        if path.name.startswith("."):
            continue
        name = path.relative_to(base).as_posix()
        if info.st_size > MAX_INPUT_BYTES:
            skipped.append(Detail("FILE_SKIPPED", "warning", f"Caso oltre {MAX_INPUT_BYTES} byte", clip(name)))
        else:
            cases[name] = (path, _file_sha(path))
    return cases, skipped


def _source_files(root: Path, module: Module) -> tuple[list, list[Detail]]:
    """Per lato, impronte dei file nominati dal comando e di `sources`: se cambiano, i risultati sono vecchi."""
    out, skipped = [], []
    for side, command in (("old", module.old), ("new", module.new)):
        files = {path.relative_to(root).as_posix(): _file_sha(path)
                 for path in set(_named_paths(root, command)) if path.is_file()}
        if module.sources:
            found, notes = _declared_files(root, module.sources[side])
            if not found:
                raise _invalid(f"porting.modules.{module.name}.sources.{side}: non contiene nessun file")
            files.update(found)
            skipped += notes
        out.append([side, sorted(files.items())])
    return out, skipped


def _declared_files(root: Path, sources: tuple[str, ...]) -> tuple[dict[str, str], list[Detail]]:
    files: dict[str, str] = {}
    skipped: list[Detail] = []
    for source in sources:
        base_root, base = inputs.resolve(root, source, kind="any", label="porting.modules sources",
                                         missing_code="INPUT_NOT_FOUND")
        if base.is_file():
            files[base.relative_to(base_root).as_posix()] = _file_sha(base)
            continue
        found, cut = bounded_walk(base_root, base, accept=lambda n: True, max_entries=MAX_SOURCE_ENTRIES,
                                  skipped=skipped, skip_dir=_NOT_SOURCES.__contains__)
        if cut:
            raise AvtError("INPUT_TOO_LARGE", f"sources: {clip(source)} ha oltre {MAX_SOURCE_ENTRIES} voci: indica "
                           "cartelle più piccole", status="fail")
        files.update((path.relative_to(base_root).as_posix(), _file_sha(path)) for path, _ in found)
    return files, skipped


def _cases_sha(cases) -> str:
    return _sha(sorted([name, digest] for name, digest in cases))


def _binding(root: Path, module: Module, cases: dict, rules: normalize.Rules) -> tuple[dict, list[Detail]]:
    """A che cosa sono legati i risultati."""
    files, skipped = _source_files(root, module)
    return {"commands": _sha([module.old, module.new, module.compare_stderr]), "sources": _sha(files),
            "inputs": _cases_sha((name, digest) for name, (_, digest) in cases.items()),
            "rules": _sha(rules.text())}, skipped


_CHANGED = {"commands": "sono cambiati i comandi", "sources": "è cambiato il codice",
            "inputs": "sono cambiati gli ingressi", "rules": "sono cambiate le regole di normalizzazione"}


# ---------------------------------------------------------------- esecuzione

@dataclass
class Execution:
    code: int | None = None
    out: bytes = b""
    err: bytes = b""
    problem: str | None = None


def _execute(root: Path, command: list[str], case: Path, module: Module) -> Execution:
    timeout_s = module.timeout_s
    with tempfile.TemporaryDirectory(prefix="avt-port-", ignore_cleanup_errors=True) as folder:
        run = tools.run([sys.executable, "-I", "-c", _LAUNCHER, str(case), folder, str(MAX_OUTPUT), *command],
                        root, timeout_s)
        if run.timed_out:
            return Execution(problem=f"non finisce in {timeout_s:g} secondi")
        try:
            result = json.loads(Path(folder, "result.json").read_text(encoding="utf-8"))
            if result["code"] is None:
                return Execution(problem="non parte")
            if result["out"] or (module.compare_stderr and result["err"]):
                return Execution(result["code"], problem=f"uscita oltre {MAX_OUTPUT} byte, o lasciata aperta")
            return Execution(result["code"], Path(folder, "out").read_bytes(),
                             Path(folder, "err").read_bytes() if module.compare_stderr else b"")
        except (OSError, ValueError, KeyError):
            return Execution(problem="interrotto prima della fine")


@dataclass
class _Side:
    run: Execution
    out: normalize.Prepared
    err: normalize.Prepared | None

    def digest(self) -> str:
        return _sha([[side.is_json, side.canonical().encode("utf-8", "surrogatepass").hex()] if side else None
                     for side in (self.out, self.err)])

    def values(self) -> Counter:
        """I valori che le regole hanno tolto dal confronto, ognuno col suo posto. Solo dentro una lista senza
        ordine più valori hanno lo stesso posto."""
        return Counter((stream, *item) for stream, side in enumerate((self.out, self.err)) if side
                       for item in side.values)

    def record(self) -> dict:
        return {"exit": self.run.code, "out": self.digest(), "empty": not self.run.out.strip()}


_FIXED_ONE_SIDE = ("una regola di normalizzazione nasconde un valore che da un lato è fisso e dall'altro no, o che è "
                   "fisso ma diverso, o in un altro posto: togli la regola da quel valore, o generalo allo stesso modo")
_WAY_OUT = ("Se l'uscita è testo, dove una regola non vale per un posto solo: rendi fissi ora e casuale nei due programmi, o "
            "fai stampare JSON")
_NEW_BROKEN = "Il nuovo fallisce in tutti i casi: prova il comando a mano"
_SILENT = "entrambi danno un'uscita diversa da zero senza scrivere nulla su stdout: il motivo non è confrontato"


def _same(case: dict, name: str) -> bool:
    one, two = case["runs"]["old1"], case["runs"][name]
    return one["exit"] == two["exit"] and (one["out"] == two["out"] or name in case["tolerated"])


def _differing(case: dict) -> str:
    """L'esecuzione del nuovo che il caso `different` mostra: la prima diversa dal vecchio."""
    return next(name for name in ("new1", "new2", "new3") if not _same(case, name))


def _refusal(case: dict) -> str | None:
    """Perché un sì a questa differenza coprirebbe anche ciò che l'utente non vede; `None` se non è così."""
    runs, first = case["runs"], case["runs"]["new1"]
    again = [name for name in ("new2", "new3") if name in runs]
    if not again or any("problem" in runs[name] for name in again):
        return "il nuovo non si è ripetuto: non si sa se dà sempre questa uscita. Trova perché non finisce"
    if any(runs[name] != first and f"new1/{name}" not in case["tolerated"] for name in again):
        return ("il nuovo non è stabile: sullo stesso ingresso dà uscite diverse. Rendi fissi ora e casuale, o "
                "correggilo, e ripeti il confronto")
    if case["fixed"][0] != case["fixed"][1]:
        return ("una regola di normalizzazione nasconde un valore fisso che tra vecchio e nuovo è diverso o ha un altro "
                f"posto. Togli la regola da quel valore e ripeti il confronto. {_WAY_OUT}")
    return f"{case['gap']}. {_WAY_OUT}" if case.get("gap") else None


def classify(case: dict, compare_stderr: bool) -> tuple[str, str | None]:
    """(stato, motivo) di un caso, dalle impronte delle sue esecuzioni: lo usano l'harness quando scrive e il
    rapporto quando legge. Solleva `KeyError` se manca un'esecuzione che serve."""
    runs = case["runs"]
    if not runs:
        return "not_run", case["reason"]
    if case.get("unsure"):
        return "not_comparable", case["unsure"]
    if "problem" in runs["old1"]:
        return "old_failed", runs["old1"]["problem"]
    for name in ("old2", "old3") if "old3" in runs else ("old2",):
        if "problem" in runs[name]:
            return "old_not_stable", f"ripetendo, {runs[name]['problem']}"
        if not _same(case, name):
            return "old_not_stable", case["reason"]
    for name in ("new1", "new2", "new3") if "old3" in runs else ("new1", "new2"):
        if "problem" in runs[name]:
            return "new_failed", runs[name]["problem"] if name == "new1" else f"ripetendo, {runs[name]['problem']}"
        if not _same(case, name):
            return "different", None
    if case["fixed"][0] != case["fixed"][1]:
        return "not_comparable", _FIXED_ONE_SIDE
    if runs["old1"]["exit"] != 0 and runs["old1"]["empty"] and not compare_stderr:
        return "not_comparable", _SILENT
    return "equal", None


class _Harness:
    def __init__(self, root: Path, module: Module, commands: tuple, rules: normalize.Rules) -> None:
        self.root, self.module, self.rules = root, module, rules
        self.commands = dict(zip(("old", "new"), commands))
        self.counts: Counter = Counter()
        self.as_json = self.tolerated = self.only_normalized = self.hidden = self.shown = self.variable_keys = self.seen_json = 0
        self.loose = self.loose_uuids = self.no_distance = self.line_ends = 0

    def _diff(self, a: _Side, b: _Side) -> normalize.Comparison:
        if a.run.code != b.run.code:
            return normalize.Comparison("codice d'uscita")
        found = normalize.compare(a.out, b.out, self.rules)
        if found.where is None and a.err is not None:
            err = normalize.compare(a.err, b.err, self.rules)
            found.tolerated += err.tolerated
            if err.where is not None:
                found.where = f"stderr, {err.where}"
        return found

    def case(self, path: Path) -> dict:
        """Vecchio, nuovo, vecchio, nuovo: la seconda volta si vede uno stato lasciato in giro, e un ordine
        casuale che coincide una volta sola. Il nuovo si ripete anche dopo una differenza, perché chi la accetta non
        accetti un'uscita che cambia a ogni avvio o un valore nascosto da una regola."""
        record: dict = {"runs": {}, "tolerated": [], "fixed": ["", ""]}
        sides: dict[str, _Side] = {}
        start = first_end = time.monotonic()  # inizio del caso, fine della prima esecuzione del nuovo

        def step(name: str) -> bool:
            """Un'esecuzione, confrontata con la prima del vecchio; falso se non finisce o è diversa."""
            run = _execute(self.root, self.commands[name[:3]], path, self.module)
            if run.problem:
                record["runs"][name] = {"problem": run.problem}
                return False
            side = _Side(run, normalize.prepare(run.out, self.rules),
                         normalize.prepare(run.err, self.rules) if self.module.compare_stderr else None)
            sides[name], record["runs"][name] = side, side.record()
            if name == "old1":
                return True
            found = self._diff(sides["old1"], sides[name])
            if found.where is not None:
                if name.startswith("old"):
                    record["reason"] = self._mask(found.where)
                return False
            if record["runs"][name]["out"] != record["runs"]["old1"]["out"]:
                record["tolerated"].append(name)
            if name == "new1":
                self.tolerated += found.tolerated
            return True

        def fixed(side: str) -> Counter:
            """I valori tolti dal confronto che in ogni esecuzione di questo lato sono gli stessi nello stesso posto."""
            runs = [item.values() for name, item in sides.items() if name.startswith(side)]
            common = runs[0]
            for values in runs[1:]:
                common = common & values
            return common

        def fixed_shas() -> list[str]:
            return [_sha(sorted(repr(item) for item in fixed(side).items())) for side in ("old", "new")]

        try:
            # il nuovo gira prima della seconda volta del vecchio, ma un vecchio instabile si dichiara per primo
            if step("old1"):
                step("new1")
                first_end = time.monotonic()
                if step("old2") and "new1" in sides:
                    step("new2")
                    if "new2" in sides:
                        record["fixed"] = fixed_shas()
                        if record["fixed"][0] != record["fixed"][1]:  # forse solo due avvii nello stesso secondo
                            time.sleep(max(0.0, _CLOCK_S - (time.monotonic() - first_end)))
                            if step("old3"):
                                step("new3")
                                if "new3" in sides:
                                    record["fixed"] = fixed_shas()
                        status = classify(record, self.module.compare_stderr)[0]
                        gap = self._clock_gap(sides["old1"].values() - fixed("old"), sides["new1"].values()
                                              - fixed("new"), first_end - start, status == "different")
                        if gap and status in ("equal", "different"):
                            record["unsure" if status == "equal" else "gap"] = gap
                        if status == "different":
                            record["tolerated"] += [
                                f"new1/{name}" for name in ("new2", "new3") if name in sides
                                and record["runs"][name] != record["runs"]["new1"]
                                and self._diff(sides["new1"], sides[name]).where is None]
        except normalize.NotComparable as exc:
            record["unsure"] = str(exc)
        status, reason = classify(record, self.module.compare_stderr)
        record["status"] = status
        if reason:
            record["reason"] = reason
        if status == "different":
            record.update(self._shown(sides["old1"], sides[_differing(record)]))
        self._observe(sides, status)
        return record

    def _clock_gap(self, old: Counter, new: Counter, elapsed: float, different: bool) -> str | None:
        """Gli orari che cambiano a ogni avvio da tutti e due i lati, nello stesso posto: il motivo per cui non sono
        la stessa ora, o `None`. Dove l'ordine non conta si abbinano ordinati: è l'abbinamento più favorevole."""
        times: dict[tuple, tuple[list, list]] = {}
        for i, values in enumerate((old, new)):
            for stream, place, value in values.elements():
                if place[-2] == "timestamps":
                    times.setdefault((stream, place), ([], []))[i].append(normalize.seconds(value))
        worst = 0.0
        for (_, place), (olds, news) in times.items():
            # con la regola per tutta l'uscita il posto è un numero d'ordine: un orario in più sposta tutti gli altri
            if different and len(place) == 2 and len(olds) != len(news):
                return ("un orario che cambia a ogni avvio c'è solo da un lato, e non si sa quali degli altri si "
                        "corrispondono. Correggi il nuovo, o in un JSON nomina i campi in `timestamps`")
            if None in olds or None in news:
                self.no_distance += len(olds)
            else:
                worst = max([worst, *(abs(a - b) for a, b in zip(sorted(olds), sorted(news)))])
        if worst <= _CLOCK_GAP_S + elapsed:
            return None
        minutes = worst / 60
        far = f"{minutes:.0f} minuti" if minutes < 2880 else f"{minutes / 1440:.0f} giorni"
        return (f"un orario che cambia a ogni avvio dista circa {far} tra vecchio e nuovo: ora locale contro UTC, o "
                "un altro campo. Togli la regola o correggi il nuovo")

    def _observe(self, sides: dict[str, _Side], status: str) -> None:
        if "old1" not in sides:
            return
        old = sides["old1"]
        self.seen_json += old.out.is_json
        loose = [place for _, place, _ in old.values().elements() if None in place]
        self.loose += len(loose)
        self.loose_uuids += bool(self.rules.unordered) and old.out.counts["uuids"] > 0
        for side in (old.out, old.err):
            if side:
                self.counts.update(side.counts)
                self.variable_keys += side.variable_keys
        if status != "equal":
            return
        raw = [(sides[name].run.out, sides[name].run.err) for name in ("old1", "new1", "old2")]
        ends = [[text.replace(b"\r\n", b"\n") for text in pair] for pair in raw]
        if raw[0] != raw[1] and ends[0] == ends[1]:
            self.line_ends += 1
        elif raw[0] != raw[1]:
            self.only_normalized += 1
            self.as_json += old.out.is_json
            self.hidden += raw[0] == raw[2]

    def _shown(self, a: _Side, b: _Side) -> dict:
        """Dove sono diversi, quante differenze ci sono, e i due valori della prima se non possono essere segreti."""
        found = normalize.Survey()
        if a.run.code != b.run.code:
            found.add("codice d'uscita", str(a.run.code), str(b.run.code), "fixed")
        normalize.survey(a.out, b.out, self.rules, found)
        if a.err is not None:
            normalize.survey(a.err, b.err, self.rules, found, "stderr, ")
        places = [self._mask(place) for place in found.places]
        self.shown += 1
        old, new = self._values(found) if self.shown <= MAX_SHOWN else ("(testo non conservato)", "")
        return {"where": places[0], "old_text": old, "new_text": new, "count": found.count,
                # oltre il tetto resta il conto: con migliaia di casi il file non si rileggerebbe più
                "others": places[1:] if self.shown <= MAX_SHOWN else ["…"] * (found.count > 1)}

    def _values(self, found: normalize.Survey) -> list[str]:
        hidden = None
        if found.kind == "tree":
            cleaner = inputcapture.Anonymizer()
            if any(cover is not None for node, key in found.context
                   for place, _, cover in cleaner.children(node) if place == key):
                hidden = inputcapture.SECRET
        elif found.kind == "text" and any(map(inputcapture.may_hide_secret, found.context)):
            hidden = inputcapture.NOT_SHOWN
        if found.kind == "fixed":
            return [found.old, found.new]
        clean = [None if value is normalize.ABSENT else hidden or self._clean(
            normalize.dump(value) if found.kind == "tree" else value) for value in (found.old, found.new)]
        both = [text for text in clean if text is not None]
        # il nome può esserci solo da un lato: allora l'altro valore, da solo, non sembra un segreto
        if inputcapture.NOT_SHOWN in both or (
                found.kind == "tree" and len({text.count(inputcapture.SECRET) for text in both}) > 1):
            clean = [None if text is None else inputcapture.NOT_SHOWN for text in clean]
        return ["(assente)" if text is None else self._cut(text) for text in clean]

    @staticmethod
    def _clean(text: str) -> str:
        return inputcapture.visible(text.encode("utf-8", "replace").decode("utf-8"))

    @staticmethod
    def _cut(clean: str) -> str:
        """I dati personali si cercano in ciò che si mostrerebbe: pulito, e non ancora tagliato."""
        return "(contiene dati personali: non mostrato)" if piiscan.find(clean) else clip(clean)

    def _mask(self, text: str) -> str:
        return self._cut(self._clean(text))

    def used(self) -> dict:
        """Le regole attive e quante volte hanno tolto qualcosa. In un JSON gli spazi non si contano."""
        return {key: self.tolerated if key == "float_tolerance" else self.counts[key] or (
            "attiva" if key == "whitespace" and self.seen_json else 0) for key in self.rules.used()}

    def notes(self) -> list[str]:
        """Ciò che un esito positivo non dimostra."""
        out = ["Confrontati solo stdout e codice d'uscita" + (", e stderr" if self.module.compare_stderr else "")
               + ": file scritti, database, chiamate di rete, tempi e memoria no"
               + ("" if self.module.compare_stderr else "; stderr no (`compare_stderr`)")]
        sources = self.module.sources
        out.append("L'impronta del codice copre solo i file nominati dai comandi" + (
            " e `sources` (" + "; ".join(f"{side}: {_listed(sources[side])}" for side in ("old", "new")) + ")"
            if sources else " (`sources` non è dichiarato)")
            + ": un altro file che cambia non si vede, nemmeno una dipendenza, un interprete o un servizio")
        if self.variable_keys:
            out.append(f"{self.variable_keys} chiavi JSON hanno la forma di un UUID o di un orario: le chiavi non si "
                       "normalizzano mai")
        if self.counts or self.tolerated:
            used = [f"{key} {count}" for key, count in sorted(self.counts.items())]
            out.append(f"Tolto dal confronto (sostituzioni nel vecchio): {', '.join(used) or 'nulla'}; numeri diversi "
                       f"accettati da float_tolerance: {self.tolerated}")
        if self.line_ends:
            out.append(f"In {self.line_ends} casi cambia solo la fine riga (CRLF o LF), che le regole non confrontano")
        if self.loose:
            out.append(f"{self.loose} orari o UUID stanno in liste senza ordine (`unordered`): sono confrontati come "
                       "insieme, per campo. Due valori scambiati tra un elemento e l'altro della lista non si vedono")
        if self.loose_uuids:
            out.append("Con `unordered` non si confrontano le ripetizioni degli UUID che cambiano a ogni avvio: un "
                       "riferimento all'elemento sbagliato non si vede")
        if self.no_distance:
            out.append(f"{self.no_distance} orari che cambiano a ogni avvio non sono istanti validi: la distanza tra "
                       "vecchio e nuovo non si calcola")
        if self.only_normalized:
            out.append(f"{self.only_normalized} casi sono uguali solo dopo la normalizzazione; in {self.hidden} di "
                       "questi il vecchio ripete sempre la stessa uscita e il nuovo ne dà un'altra: controlla che le "
                       "regole non nascondano una differenza vera")
        if self.as_json:
            out.append(f"{self.as_json} casi confrontati come JSON: spazi, ordine delle chiavi e modo di scrivere i "
                       "caratteri non contano")
        idle = [key for key in self.rules.used() if key != "float_tolerance" and not self.counts[key]
                and not (key == "whitespace" and self.seen_json)]  # in un JSON gli spazi non si contano
        if idle:
            out.append(f"Regole che non hanno mai trovato nulla: {', '.join(idle)}")
        return out


def _listed(names: tuple[str, ...]) -> str:
    return ", ".join(clip(name, 60) for name in names[:5]) + ("…" if len(names) > 5 else "")


def _unread(skipped: list[Detail]) -> int:
    return sum(d.severity == "warning" for d in skipped)


def results_path(root: Path, module: str) -> Path:
    return paths.area_path(root, "stato") / "porting" / f"{module}.json"


def classes_path(root: Path, module: str) -> Path:
    """Dove sta il file delle classificazioni che `standing` legge."""
    return results_path(root, module).with_name(f"{module}.classi.yaml")


def run(root: Path, name: str, inputs_arg: str, normalize_arg: str | None) -> tuple[str, dict, list[Detail]]:
    """Esegue i casi di `inputs_arg` su vecchio e nuovo e scrive i risultati: (stato, extra, rilievi)."""
    root = Path(os.path.abspath(root))
    try:
        module = load_module(root, name)
        commands = _programs(root, module)
    except NotRun as exc:
        return "not_run", {}, [exc.detail]
    params = config.load_parameters(root, config.active_profile(root))
    rules = normalize.load_rules(root, normalize_arg, params["porting.float_tolerance"])
    found, skipped = list_cases(root, inputs_arg)
    binding, skipped_sources = _binding(root, module, found, rules)
    folder_notes = ignored_folder(root, results_path(root, name).parent)
    harness = _Harness(root, module, commands, rules)
    deadline = time.monotonic() + timeout_from_env(os.environ, TOTAL_TIMEOUT_S)
    cases: list[dict] = []
    for case, (path, digest) in found.items():
        stuck = len(cases) >= _STOP_AFTER and all(c["status"] == "old_failed" for c in cases[:_STOP_AFTER])
        if stuck or time.monotonic() >= deadline:
            record = {"status": "not_run", "runs": {}, "reason": "il vecchio non parte o non finisce nei primi casi" if stuck
                      else "tempo complessivo finito (AVT_CHECK_TIMEOUT_S)"}
        else:
            record = harness.case(path)
        cases.append({"case": case, "input": digest, **record})
    now, _ = _binding(root, module, list_cases(root, inputs_arg)[0], rules)
    changed = [key for key in binding if binding[key] != now[key]]
    data = {"schema_version": RESULTS_VERSION, "module": name, "created": clock.iso(clock.now()),
            "inputs": inputs_arg, "normalize": normalize_arg, "binding": binding,
            "skipped": _unread(skipped), "changed_during_run": changed, "minimum": params["porting.inputs_per_module"],
            "compare_stderr": module.compare_stderr, "notes": harness.notes(), "cases": cases}
    path = results_path(root, name)
    text = json.dumps(data, indent=1) + "\n"
    if len(text.encode()) > MAX_INPUT_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"I risultati superano {MAX_INPUT_BYTES} byte e non si potrebbero rileggere: "
                       "dividi i casi in due cartelle, con un modulo per ognuna", status="fail")
    atomic_write_text(path, text)
    status, details = judge(data)
    totals = Counter(c["status"] for c in cases)
    extra = {"results": path.relative_to(root).as_posix(), "cases": {s: totals[s] for s in _STATUSES if totals[s]},
             "rules": harness.used(), "tolerated_numbers": harness.tolerated,
             "differences": [_public(c) for c in cases if c["status"] == "different"][:MAX_SHOWN]}
    capped = CappedDetails()
    capped.extend([*details, *skipped, *skipped_sources, *folder_notes])
    return status, extra, capped.result()


def _public(case: dict) -> dict:
    return {"case": clip(case["case"]), **{k: case[k] for k in ("where", "old_text", "new_text", "count", "others")}}


def _others(case: dict) -> str:
    """Le differenze del caso oltre alla prima, per un messaggio."""
    more = case["count"] - 1
    if more < 1:
        return ""
    return (". Nello stesso caso c'è un'altra differenza: " if more == 1 else
            f". Nello stesso caso ci sono altre {more} differenze: ") + ", ".join(case["others"])


# ---------------------------------------------------------------- giudizio

def _names(cases: list[dict]) -> str:
    return ", ".join(clip(c["case"], 60) for c in cases[:5]) + ("…" if len(cases) > 5 else "")


def judge(data: dict, *, differences: bool = True) -> tuple[str, list[Detail]]:
    """Lo stato dei risultati, calcolato dai casi. Senza `differences` le differenze le valuta chi chiama."""
    cases = data["cases"]
    by = {s: [c for c in cases if c["status"] == s] for s in _STATUSES}
    details: list[Detail] = []

    def add(code: str, severity: str, message: str) -> None:
        details.append(Detail(code, severity, message))

    if not cases:
        add("NO_FILES", "warning", "Nessun caso nella cartella degli ingressi")
        return "not_run", details
    ran = [(c, c["runs"]["old1"]) for c in cases if "exit" in c["runs"].get("old1", {})]
    if not any(old["exit"] == 0 for _, old in ran):
        reasons = sorted({c["reason"] for c in by["old_failed"]})[:3]
        add("RUN_FAILED", "warning", f"Il vecchio non riesce in nessuno dei {len(cases)} casi"
            + (f" ({'; '.join(reasons)})" if reasons else " (uscita diversa da zero)")
            + ": due versioni che falliscono allo stesso modo non sono equivalenti. Prova il comando a mano")
        return "not_run", details
    failed = False
    if by["different"] and differences:
        failed = True
        many = sum(c["count"] > 1 for c in by["different"])
        add("OUTPUT_DIFFERS", "error", f"{len(by['different'])} casi diversi su {len(cases)}: {_names(by['different'])}"
            + (f". {many} casi hanno più di una differenza" if many else ""))
    if by["different"] and all(c["runs"]["new1"].get("exit", 1) != 0 for c, _ in ran if "new1" in c["runs"]):
        add("RUN_FAILED", "error" if differences else "warning", _NEW_BROKEN)
    if by["new_failed"]:
        failed = True
        add("RUN_FAILED", "error", f"Il nuovo non finisce in {len(by['new_failed'])} casi: "
            f"{_names(by['new_failed'])} ({by['new_failed'][0]['reason']})")
    before = len(details)
    if by["old_failed"]:
        add("RUN_FAILED", "warning", f"Il vecchio non finisce in {len(by['old_failed'])} casi: "
            f"{_names(by['old_failed'])} ({by['old_failed'][0]['reason']})")
    if by["old_not_stable"]:
        add("OLD_NOT_STABLE", "warning", f"Il vecchio cambia uscita sullo stesso ingresso in "
            f"{len(by['old_not_stable'])} casi: {_names(by['old_not_stable'])} "
            f"({by['old_not_stable'][0]['reason']}). Serve una regola di normalizzazione, o un ambiente fermo")
    reasons = sorted({c["reason"] for c in by["not_comparable"]})
    if len(reasons) > 5:
        add("NOT_COMPARED", "warning", f"Altri {len(reasons) - 5} motivi per casi non confrontabili: sono nel file dei "
            "risultati")
    for reason in reasons[:5]:
        same = [c for c in by["not_comparable"] if c["reason"] == reason]
        add("NOT_COMPARED", "warning", f"{len(same)} casi non confrontabili: {_names(same)} ({reason})")
    if by["not_run"]:
        add("RUN_INCOMPLETE", "warning", f"{len(by['not_run'])} casi non eseguiti: {by['not_run'][0]['reason']}")
    if data["skipped"]:
        add("RUN_INCOMPLETE", "warning", f"{data['skipped']} voci della cartella dei casi non sono state lette")
    if data["changed_during_run"]:
        changed = ", ".join(_CHANGED.get(k, "?") for k in data["changed_during_run"])
        add("RESULT_STALE", "warning", f"Durante l'esecuzione {changed}: ripeti il confronto")
    distinct = len({c["input"] for c in cases})
    if len({(old["exit"], old["out"]) for _, old in ran}) == 1 and (
            len({c["input"] for c, _ in ran}) > 1 or all(old["empty"] for _, old in ran)):
        add("INPUT_NOT_EXERCISED", "warning", "Il vecchio dà sempre la stessa uscita, o nessuna: l'ingresso arriva su "
            "stdin, forse il comando non lo legge. Il confronto non dimostra nulla")
    blocked = len(details) > before
    if distinct < data["minimum"]:
        add("FEW_INPUTS", "warning", f"{distinct} ingressi distinti su {data['minimum']} previsti "
            "(porting.inputs_per_module)")
    errors = [c for c in by["equal"] if c["runs"]["old1"]["exit"] != 0]
    silent = [c for c in by["equal"] if c["runs"]["old1"]["exit"] == 0 and c["runs"]["old1"]["empty"]]
    if silent:
        add("NOT_COMPARED", "warning", f"In {len(silent)} casi entrambi riescono e non stampano nulla: è confrontato "
            f"solo il codice d'uscita: {_names(silent)}")
    if errors and not data["compare_stderr"]:
        add("NOT_COMPARED", "warning", f"In {len(errors)} casi entrambi danno un'uscita diversa da zero: il motivo, su "
            f"stderr, non è confrontato: {_names(errors)}")
    for note in data["notes"]:
        add("NOT_COMPARED", "warning", note)
    return ("fail" if failed else "not_run" if blocked else "pass"), details


# ---------------------------------------------------------------- rapporto

_CASE_FIELDS = {"case": str, "input": str, "status": str, "runs": dict}
_RUN_CASE_FIELDS = {"tolerated": list, "fixed": list}
_SHOWN_FIELDS = {"where": str, "old_text": str, "new_text": str, "count": int, "others": list}
_RUNS = ("old1", "old2", "old3", "new1", "new2", "new3")
_DATA_FIELDS = {"module": str, "inputs": str, "normalize": (str, type(None)), "binding": dict, "skipped": int,
                "changed_during_run": list, "minimum": (int, float), "compare_stderr": bool, "notes": list,
                "cases": list}


def _has(value, fields: dict) -> bool:
    return isinstance(value, dict) and all(
        key in value and isinstance(value[key], kind) and (kind is not int or not isinstance(value[key], bool))
        for key, kind in fields.items())


def _coherent(case, compare_stderr: bool) -> bool:
    """Il caso ha i campi attesi e il suo stato è quello che si ricava dalle sue esecuzioni."""
    if not _has(case, _CASE_FIELDS) or not set(case["runs"]) <= set(_RUNS):
        return False
    if case["runs"] and not (_has(case, _RUN_CASE_FIELDS) and len(case["fixed"]) == 2 and all(
            _has(r, {"problem": str}) or _has(r, {"exit": int, "out": str, "empty": bool})
            for r in case["runs"].values())):
        return False
    if any(not isinstance(case[key], str) for key in ("reason", "unsure", "gap") if key in case):
        return False
    try:
        status, reason = classify(case, compare_stderr)
    except KeyError:
        return False
    return status == case["status"] and (not reason or reason == case.get("reason")) and (
        status != "different" or (_has(case, _SHOWN_FIELDS) and all(isinstance(place, str) for place in case["others"])
                                  and case["count"] > 0 and (case["count"] > 1) == bool(case["others"])))


def _load_results(root: Path, arg: str) -> dict:
    _, text = inputs.read_text(root, arg, label="Risultati", missing_code="INPUT_NOT_FOUND", errors="strict")
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        data = None
    if (not _has(data, _DATA_FIELDS) or data.get("schema_version") != RESULTS_VERSION
            or not all(isinstance(v, str) for v in (*data["notes"], *data["changed_during_run"]))
            or not all(_coherent(c, data["compare_stderr"]) for c in data["cases"])
            or len({c["case"] for c in data["cases"]}) != len(data["cases"])):
        raise AvtError("INPUT_INVALID", f"{clip(arg)}: non sono risultati di diff-harness.py, o sono "
                       "stati modificati: rieseguilo", status="fail")
    return data


def _stale(root: Path, data: dict) -> tuple[list[str], list[Detail]]:
    """(che cosa è cambiato da quando si sono prodotti i risultati, voci saltate). Aggiorna in `data` ciò che
    si può ricalcolare; una tolleranza usata senza la regola è un file modificato."""
    module = load_module(root, data["module"])
    params = config.load_parameters(root, config.active_profile(root))
    rules = normalize.load_rules(root, data["normalize"], params["porting.float_tolerance"])
    cases, skipped = list_cases(root, data["inputs"])
    now, skipped_sources = _binding(root, module, cases, rules)
    changed = [label for key, label in _CHANGED.items() if data["binding"].get(key) != now[key]]
    if not changed and _cases_sha((c["case"], c["input"]) for c in data["cases"]) != now["inputs"]:
        changed = ["è cambiato l'elenco dei casi"]
    if not changed and rules.float_tolerance is None and any(c.get("tolerated") for c in data["cases"]):
        raise AvtError("INPUT_INVALID", "Risultati modificati: numeri accettati senza la regola float_tolerance",
                       status="fail")
    data.update(skipped=_unread(skipped),
                compare_stderr=module.compare_stderr, minimum=params["porting.inputs_per_module"])
    return changed, [*skipped, *skipped_sources]


def _class_error(message: str) -> AvtError:
    return AvtError("CLASSIFICATION_INVALID", message, status="fail")


def _load_classes(root: Path, arg: str, module: str) -> dict[str, dict]:
    """Caso -> {class, reason, approval}."""
    _, text = inputs.read_text(root, arg, label="Classificazioni", missing_code="INPUT_NOT_FOUND", errors="strict")
    data = parse_yaml_map(text, clip(arg))
    entries = data.get("differences")
    if set(data) != {"module", "differences"} or data["module"] != module or not isinstance(entries, list):
        raise _class_error(f"Servono solo `module: {module}` e la lista `differences`")
    out: dict[str, dict] = {}
    for i, entry in enumerate(entries, 1):
        if not isinstance(entry, dict) or not set(entry) <= {"cases", "class", "reason", "approval"}:
            raise _class_error(f"Voce {i}: ammessi solo cases, class, reason, approval")
        names, reason, approval = entry.get("cases"), entry.get("reason"), entry.get("approval")
        if entry.get("class") not in (BUG_NEW, BUG_KEPT, ACCEPTED):
            raise _class_error(f"Voce {i}: class deve essere «{BUG_NEW}», «{BUG_KEPT}» o «{ACCEPTED}»")
        if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
            raise _class_error(f"Voce {i}: cases deve essere una lista di nomi di casi")
        if not isinstance(reason, str) or not reason.strip():
            raise _class_error(f"Voce {i}: manca reason")
        if approval is not None and (entry["class"] != ACCEPTED or not isinstance(approval, str)):
            raise _class_error(f"Voce {i}: approval è un ID APR-nnnn e vale solo per «{ACCEPTED}»")
        for name in names:
            if name in out:
                raise _class_error(f"Voce {i}: {clip(name)} è classificato due volte")
            out[name] = {"class": entry["class"], "reason": reason, "approval": approval}
    return out


def acceptance_line(module: str, cases: list[dict]) -> str:
    """La riga che l'utente approva: l'impronta lega il sì a questi ingressi e a queste due uscite."""
    content = []
    for case in cases:
        old = case["runs"]["old1"]
        new = case["runs"][_differing(case)]
        content.append([case["case"], case["input"], old["exit"], old["out"], new["exit"], new["out"]])
    content.sort()
    return f"accept difference: {module} sha256:{_sha(content)}"


def _consent(root: Path, approval: str | None, line: str) -> Detail | None:
    """Il rilievo se `approval` non è il sì dell'utente a proprio queste differenze."""
    if approval is None:
        return Detail("APPROVAL_NOT_FOUND", "error", f"Differenze accettate senza approvazione: serve un'APR di tipo "
                      f"action con la riga `{line}` nella domanda")
    try:
        if not approvals.missing_lines(root, approval, [line], lasting=True):
            return None
    except AvtError as exc:
        if exc.status != "fail":
            raise
        return Detail(exc.code, "error", exc.message)
    return Detail("APPROVAL_MISMATCH", "error", f"{clip(approval)} vale per altre differenze: la domanda non contiene, "
                  f"da sola su una riga, `{line}`")


def report(root: Path, results: str, classification: str | None) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi): `pass` solo con risultati attuali e completi e nessuna differenza aperta."""
    root = Path(os.path.abspath(root))
    data = _load_results(root, results)
    try:
        stale, skipped = _stale(root, data)
    except NotRun as exc:
        return "not_run", {}, [exc.detail]
    if stale:
        return "not_run", {"module": data["module"]}, [Detail(
            "RESULT_STALE", "warning", f"Dopo l'esecuzione {', '.join(stale)}: ripeti diff-harness.py")]
    classes = _load_classes(root, classification, data["module"]) if classification is not None else {}
    status, base = judge(data, differences=False)
    details = CappedDetails()
    cases = {c["case"]: c for c in data["cases"]}
    accepted: dict[str | None, list[dict]] = {}
    totals: Counter = Counter()
    failed = False

    def error(code: str, message: str, where: str) -> None:
        nonlocal failed
        failed = True
        details.add(Detail(code, "error", message, clip(where)))

    for name, item in classes.items():
        case = cases.get(name)
        if case is None:
            error("CLASSIFICATION_INVALID", "Il caso non è nei risultati", name)
        elif item["class"] == BUG_KEPT:
            if case["status"] == "equal":
                totals["bug_kept"] += 1
                details.add(Detail("OLD_BUG_PRESERVED", "info", f"Bug del vecchio conservato: {clip(item['reason'])}",
                                   clip(name)))
            else:
                error("CLASSIFICATION_INVALID", "Un bug conservato dà uscite uguali, e qui non lo sono: se il nuovo lo "
                      f"corregge la differenza è «{ACCEPTED}», e la approva l'utente", name)
        elif case["status"] == "new_failed":
            if item["class"] == BUG_NEW:
                totals["bug_new"] += 1
                error("PORT_BUG", f"Il nuovo non finisce ({clip(case['reason'])}): {clip(item['reason'])}", name)
            else:
                error("CLASSIFICATION_INVALID", "Il nuovo non finisce: non c'è un'uscita da accettare", name)
        elif case["status"] != "different":
            details.add(Detail("CLASSIFICATION_UNUSED", "warning", "Il caso non ha una differenza da classificare",
                               clip(name)))
    for name, case in cases.items():
        if case["status"] != "different":
            continue
        item = classes.get(name, {"class": None})
        if item["class"] == ACCEPTED and _refusal(case):
            error("CLASSIFICATION_INVALID", f"Non si può accettare, oltre alla differenza che si vede: {_refusal(case)}",
                  name)
        elif item["class"] == ACCEPTED:
            accepted.setdefault(item["approval"], []).append(case)
        elif item["class"] == BUG_NEW:
            totals["bug_new"] += 1
            error("PORT_BUG", f"Bug nel nuovo: {clip(item['reason'])}", name)
        elif item["class"] is None:
            totals["open"] += 1
            error("DIFFERENCE_OPEN", f"Differenza non classificata, {clip(case['where'])}: "
                  f"{clip(case['old_text'])} -> {clip(case['new_text'])}{_others(case)}", name)
    lines, shown = [], []
    for approval, group in accepted.items():
        line = acceptance_line(data["module"], group)
        lines.append(line)
        shown.append({"line": line, "cases": [_public(c) for c in group[:MAX_SHOWN]],
                      "omitted": max(len(group) - MAX_SHOWN, 0)})
        problem = _consent(root, approval, line)
        if problem:
            failed = True
            details.add(problem)
        else:
            totals["accepted"] += len(group)
            details.add(Detail("DIFFERENCE_ACCEPTED", "warning", f"{len(group)} casi diversi accettati dall'utente con "
                               f"{approval}, {sum(c['count'] for c in group)} differenze in tutto: " + "; ".join(
                                   f"{clip(c['case'], 60)} ({', '.join([c['where'], *c['others']])})" for c in group[:5])
                               + ("; …" if len(group) > 5 else "")))
    details.extend([*base, *skipped])
    extra = {"module": data["module"], "cases": len(cases), "different": sum(
        c["status"] == "different" for c in cases.values()), "classes": dict(sorted(totals.items())),
        "approval_lines": lines, "approval_differences": shown}
    return ("fail" if failed else status), extra, details.result()


# ---------------------------------------------------------------- stato di un modulo

_NOT_A_REASON = {"DIFFERENCE_ACCEPTED", "CLASSIFICATION_UNUSED", "OLD_BUG_PRESERVED"}


def standing(root: Path, module: str) -> Detail | None:
    """`None` se il rapporto di `module` è `pass` adesso, altrimenti il motivo e il comando da rilanciare. Legge solo
    i risultati e le classificazioni al loro posto fisso: non esegue i programmi e non solleva."""
    return proof(root, module)[0]


def proof(root: Path, module: str) -> tuple[Detail | None, bool]:
    """`standing`, e se manca la prova perché il confronto non si è potuto fare: solo allora l'utente può chiudere il
    modulo senza. Una differenza, un bug o un risultato da rifare non sono mai «impossibile»."""
    try:
        problem, impossible = _not_proven(Path(os.path.abspath(root)), module)
    except NotRun as exc:
        problem, impossible = exc.detail.message, True
    except AvtError as exc:
        problem, impossible = exc.message, True
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        problem, impossible = f"controllo non riuscito ({type(exc).__name__})", False
    if problem is None:
        return None, False
    return Detail("EQUIVALENCE_NOT_PROVEN", "error", f"Equivalenza non dimostrata: {' '.join(problem.split())}",
                  clip(module)), impossible


def _not_proven(root: Path, name: str) -> tuple[str | None, bool]:
    if load_module(root, name).sources is None:
        return (f"porting.modules.{name}.sources non è dichiarato, e il codice cambiato dopo il confronto non si vedrebbe. "
                f"Elenca il codice dei due lati, poi {_harness_command(name, None)}"), False
    path, classes = results_path(root, name), classes_path(root, name)
    results = path.relative_to(root).as_posix()
    if not path.exists():
        return f"mai confrontato. Lancia {_harness_command(name, None)}", True
    chosen = classes.relative_to(root).as_posix()
    report_again = f"diff-report.py --results {results} --classification {chosen}"
    try:
        status, extra, details = report(root, results, chosen if classes.exists() else None)
    except AvtError as exc:
        again = report_again if exc.code == "CLASSIFICATION_INVALID" or chosen in exc.message \
            else _harness_command(name, path)
        return f"{exc.message.rstrip('.')}. Rilancia {again}", False
    if extra.get("module") != name:
        return f"i risultati sono di un altro modulo. Rilancia {_harness_command(name, None)}", False
    if status == "pass":
        return None, False
    if any(d.message == _NEW_BROKEN for d in details):
        return f"{_NEW_BROKEN}, poi {_harness_command(name, path)}", False
    first = next((d for d in details if d.code not in _NOT_A_REASON), None)
    totals = extra.get("classes", {})
    opened, bugs = totals.get("open", 0), totals.get("bug_new", 0)
    reasons = [text for count, text in (
        (opened, "1 differenza aperta" if opened == 1 else f"{opened} differenze aperte"),
        (bugs, "1 caso con un bug nel nuovo" if bugs == 1 else f"{bugs} casi con un bug nel nuovo")) if count]
    if reasons and not bugs:
        return f"{reasons[0]}. Classificale in {chosen}, poi {report_again}", False
    impossible = status == "not_run" and not reasons
    if not reasons and first:
        stale = first.code == "RESULT_STALE"
        reasons = [("risultati vecchi, " if stale else "") + first.message.split(": ripeti ")[0].rstrip(".")]
        if first.code.startswith(("APPROVAL_", "CLASSIFICATION_")):
            if first.code == "APPROVAL_NEGATIVE":
                return f"{reasons[0]}: la differenza è un `bug nel nuovo`. Correggi il nuovo e rifai il confronto", False
            return f"{reasons[0]}. Rilancia {report_again}", False
        impossible = impossible and not stale
    again = f"Correggi il nuovo, poi {_harness_command(name, path)}" if bugs else f"Rilancia {_harness_command(name, path)}"
    return f"{' e '.join(reasons)}. {again}", impossible


def _harness_command(module: str, results: Path | None) -> str:
    """Il comando con gli argomenti dell'ultima esecuzione, se il file dei risultati li dice ancora."""
    found = {}
    if results is not None:
        try:
            found = json.loads(results.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            pass
    found = found if isinstance(found, dict) else {}
    cases, rules = found.get("inputs"), found.get("normalize")
    return (f"diff-harness.py --module {module} --inputs {clip(cases) if isinstance(cases, str) else '<cartella-dei-casi>'}"
            + (f" --normalize {clip(rules)}" if isinstance(rules, str) else ""))
