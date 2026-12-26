"""Controlli deterministici di livello 2 (tipi e test collegati ai file cambiati) e di livello 3
(suite intera e scansioni, con i risultati per il gate della wave). Le parti comuni sono in
`avt.checks`."""

import json
import time
from pathlib import Path

from avt import clock, config, locking, openapi, paths, tools, waves
from avt.checks import (
    _MAX_LINES, _MAX_RESULT_FILES, EXIT_CODES, _checks_section, _Command, _known_argv, _overall,
    _project_rels, _result_details, _run_command, _trim, entry_specs, language_of, level2_specs,
)
from avt.errors import AvtError
from avt.links import is_link
from avt.options import MAX_NODES, count_nodes
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail, Result, Status
from avt.text import cap_details, clip
from avt.walk import bounded_walk

LEVEL2_TIMEOUT_S = 300.0
LEVEL3_TIMEOUT_S = 1800.0
# Livello 3 (K3): nome noto -> argv (il primo elemento si sostituisce con `tools.<nome>` di
# project.yaml se dichiarato). `None`: non e un processo lanciato da qui. `semgrep` e `gitleaks`
# passano dagli adattatori di `avt.sast` (K11) sui file di --files. `openapi-lint` usa
# nel processo le regole interne dello script del piano 1C-3 su ogni contratto OpenAPI.
LEVEL3_TOOLS: dict[str, list[str] | None] = {
    "pytest": ["pytest"],
    "vitest": ["vitest", "run"],
    "semgrep": None,
    "gitleaks": None,
    "osv-scanner": ["osv-scanner", "--format", "json", "-r", "."],
    "openapi-lint": None,
}
RESULTS_VERSION = "1.0.0"
_ADAPTERS = ("semgrep", "gitleaks")
# voci (file e cartelle) visitate: sotto tests/ oltre il tetto un avviso, sotto contratti/ un errore
MAX_WALK_ENTRIES = 10_000
_MAX_CONTRACTS = 1000
_CONTRACT_SUFFIXES = (".yaml", ".yml", ".json")


def _base_command(project: dict, name: str) -> list[str]:
    return tools.declared_command(name, project) or [name]


def _test_index(root: Path, names: set[str], skipped: list[Detail]
                ) -> tuple[dict[str, list[str]], bool]:
    """File `test_<stem>.py` sotto `tests/` (una sola visita, senza collegamenti) e `True` se
    la visita si e fermata oltre `MAX_WALK_ENTRIES` voci."""
    index: dict[str, list[str]] = {}
    tests_dir = root / "tests"
    if not names or not tests_dir.is_dir() or is_link(tests_dir):
        return index, False
    found, truncated = bounded_walk(root, tests_dir, accept=names.__contains__,
                                    max_entries=MAX_WALK_ENTRIES, skipped=skipped)
    for path, _ in found:
        index.setdefault(path.name, []).append(path.relative_to(root).as_posix())
    return index, truncated


def _related_tests(root: Path, rels: list[str], skipped: list[Detail]
                   ) -> tuple[list[str], list[str], bool]:
    """Test collegati ai file Python cambiati, i file che non ne hanno e `True` se la visita di
    `tests/` si e interrotta."""
    names = {f"test_{Path(rel).stem}.py" for rel in rels}
    index, truncated = _test_index(root, names, skipped)
    tests: list[str] = []
    orphans: list[str] = []
    for rel in rels:
        path = Path(rel)
        target = f"test_{path.stem}.py"
        own = [rel] if path.name.startswith("test_") else []
        sibling = root / path.parent / target
        near = ([(path.parent / target).as_posix()]
                if sibling.is_file() and not is_link(sibling) else [])
        related = own + near + index.get(target, [])
        if not related:
            orphans.append(rel)
        for test in related:
            if test not in tests:
                tests.append(test)
    return tests, orphans, truncated


def _nearest_tsconfig(root: Path, rel: str) -> str | None:
    folder = (root / rel).parent
    base = root.resolve()
    while True:
        candidate = folder / "tsconfig.json"
        if candidate.is_file() and not is_link(candidate):
            return candidate.relative_to(root).as_posix()
        if folder.resolve() == base or folder == folder.parent:
            return None
        folder = folder.parent


def _custom_command(command: list[str], rels: list[str]) -> _Command:
    """Una voce `{name, command}`: `"{files}"` diventa l'elenco dei file (diviso in gruppi);
    senza file l'elemento si toglie."""
    if "{files}" not in command:
        return (list(command), [], [], rels)
    at = command.index("{files}")
    return (command[:at], rels, command[at + 1:], rels)


def _level2_commands(root: Path, project: dict, name: str, command: list[str] | None,
                     rels: list[str], details: list[Detail], skipped: list[Detail]
                     ) -> list[_Command]:
    """Comandi di una voce del livello 2; l'elenco dei file si divide poi con `tools.batches`.
    Le voci saltate nella visita di `tests/` vanno in `skipped`, gli altri avvisi in `details`."""
    if command is not None:
        return [_custom_command(command, rels)]
    if name == "pytest-module":
        tests, orphans, truncated = _related_tests(root, rels, skipped)
        if truncated:
            details.append(Detail("WALK_TRUNCATED", "warning",
                                  f"tests: oltre {MAX_WALK_ENTRIES} voci: visita interrotta",
                                  "tests"))
        scope = " nella parte visitata di tests/" if truncated else ""
        for rel in orphans:
            details.append(Detail("NO_RELATED_TESTS", "warning",
                                  f"Nessun test collegato a {clip(rel)}{scope}", clip(rel)))
        covered = [r for r in rels if r not in orphans]
        return [(_base_command(project, "pytest"), tests, [], covered)] if tests else []
    if name == "mypy":
        return [(_base_command(project, "mypy"), rels, [], rels)]
    if name == "vitest-module":
        return [(_base_command(project, "vitest") + ["related", "--run"], rels, [], rels)]
    groups: dict[str, list[str]] = {}  # tsc: un comando per tsconfig.json più vicino
    for rel in rels:
        tsconfig = _nearest_tsconfig(root, rel)
        if tsconfig is None:
            details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                                  f"tsc: nessun tsconfig.json per {clip(rel)}", clip(rel)))
            continue
        groups.setdefault(tsconfig, []).append(rel)
    return [(_base_command(project, "tsc") + ["--noEmit", "-p", tsconfig], [], [], group)
            for tsconfig, group in groups.items()]


def run_level2(root: Path, files: list[str], timeout_s: float = LEVEL2_TIMEOUT_S
               ) -> tuple[Status, list[Detail], list[dict]]:
    """Livello 2 (K2): per linguaggio, gli strumenti di `checks.level2.<linguaggio>` sui file
    cambiati, con una sola scadenza per tutti; ogni processo passa da `tools.run`."""
    root = Path(root)
    project = config.load_project(root)
    details: list[Detail] = []
    results: list[dict] = []
    by_language: dict[str, list[str]] = {}
    for rel in _project_rels(root, files, details):
        language = language_of(rel)
        if language is not None:
            by_language.setdefault(language, []).append(rel)
    configured = False
    unchecked: list[Detail] = []
    walk_skips: list[Detail] = []  # in fondo: possono essere migliaia, oltre il tetto
    deadline = time.monotonic() + timeout_s
    for language, rels in by_language.items():
        specs = level2_specs(project, language)
        if not specs:  # file cambiati di un linguaggio senza strumenti: mai in silenzio
            unchecked.append(Detail(
                "NO_CHECKS_CONFIGURED", "warning",
                f"Nessuno strumento di livello 2 per {language} (checks.level2.{language}): "
                f"{len(rels)} file non controllati", clip(", ".join(rels))))
        for name, command in specs:
            configured = True
            # strumenti noti: i codici di uscita propri di pytest e mypy (R16)
            exit_map = None if command is not None else EXIT_CODES.get(
                {"pytest-module": "pytest"}.get(name, name))
            for cmd in _level2_commands(root, project, name, command, rels, details,
                                        walk_skips):
                res = _run_command(name, cmd, root, deadline, exit_map=exit_map)
                results.append(res)
                details.extend(_result_details(name, res, clip(", ".join(cmd[3])) or None,
                                               timeout_s))
    if not configured:
        details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                              "Nessuno strumento di livello 2 configurato per questi file."))
    else:
        details.extend(unchecked)
    details.extend(walk_skips)
    return _overall(results), cap_details(details), results


def _results_dir(root: Path, wave: str) -> Path:
    """`stato/wave/<W>.tools` (la legge `wavegate`); nessun tratto puo essere un collegamento."""
    target = paths.area_path(root, "wave") / f"{wave}.tools"
    current = Path(root)
    for part in target.relative_to(root).parts:
        current = current / part
        if is_link(current):
            raise AvtError("CONFIG_INVALID",
                           f"Collegamento non ammesso nel percorso dei risultati: {clip(current)}")
    return target


def _write_result(out_dir: Path, wave: str, res: dict, own: list[Detail],
                  duration_ms: int, run_at: str) -> None:
    """Un JSON del contratto degli script (7.1) per strumento, scritto sotto lock. `run_at` e
    l'ora d'avvio dell'esecuzione del livello 3: il gate la confronta con l'ultimo `complete`."""
    name = res["tool"]
    summaries = {"pass": f"{name}: controlli superati", "fail": f"{name}: controlli falliti",
                 "error": f"{name}: strumento in errore o oltre il tempo",
                 "not_run": f"{name}: controlli non eseguiti"}
    extra = {k: v for k, v in res.items() if k not in ("tool", "status")}
    extra.update(level=3, wave=wave, run_at=run_at)
    data = Result(name, RESULTS_VERSION, Status(res["status"]), summaries[res["status"]],
                  cap_details(own), duration_ms, extra).to_dict()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}.json"
    if is_link(path):
        raise AvtError("CONFIG_INVALID", f"Collegamento non ammesso: {clip(path)}")
    with locking.file_lock(path):
        locking.atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _contracts(root: Path, skipped: list[Detail], deadline: float) -> list[str]:
    """Contratti OpenAPI (YAML o JSON con la chiave `openapi`) in `progetto/contratti/`,
    senza collegamenti. Dopo `deadline` si ferma al primo file non letto e lo conta come un
    contratto: chi chiama segnala il tempo scaduto. Oltre `MAX_WALK_ENTRIES`
    voci o `_MAX_CONTRACTS` contratti -> `CONFIG_INVALID` (un contratto non controllato non
    passa il gate). Le voci saltate -> `FILE_SKIPPED` in `skipped`."""
    base = paths.area_path(root, "contratti")
    if not base.is_dir() or is_link(base):
        return []
    visited, truncated = bounded_walk(
        root, base, accept=lambda name: Path(name).suffix.lower() in _CONTRACT_SUFFIXES,
        max_entries=MAX_WALK_ENTRIES, skipped=skipped)
    if truncated:
        raise AvtError("CONFIG_INVALID",
                       f"Oltre {MAX_WALK_ENTRIES} voci in progetto/contratti/")
    found: list[str] = []
    for path, _ in visited:
        if len(found) >= _MAX_CONTRACTS:
            raise AvtError("CONFIG_INVALID",
                           f"Oltre {_MAX_CONTRACTS} contratti in progetto/contratti/")
        late = time.monotonic() >= deadline
        if late or _is_openapi(path):
            found.append(path.relative_to(root).as_posix())
        if late:
            break
    return found


def _is_openapi(path: Path) -> bool:
    """Contratto OpenAPI: `openapi` come chiave di primo livello del documento letto. Un YAML si
    legge solo se i suoi byte contengono la parola `openapi` o una barra rovesciata, con cui una
    chiave tra virgolette puo scriverla (`"open\\x61pi"`). Un file da leggere ma non leggibile
    conta come contratto: lo segnala `openapi.load`."""
    try:
        if path.stat().st_size > MAX_INPUT_BYTES:
            return True  # openapi.load lo rifiuta con INPUT_TOO_LARGE
        raw = path.read_bytes()
    except OSError:
        return True  # openapi.load segnala il file illeggibile
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except (ValueError, RecursionError):
            return True  # openapi.load segnala il JSON non valido
        return isinstance(data, dict) and "openapi" in data
    plain = raw.replace(b"\0", b"")  # senza NUL: anche in UTF-16
    if b"openapi" not in plain and b"\\" not in plain:
        return False
    try:
        data = openapi.parse(raw)
    except openapi.PARSE_ERRORS:
        return True
    if count_nodes(data, MAX_NODES) > MAX_NODES:
        return True  # alias a cascata: openapi.load lo rifiuta con INPUT_TOO_LARGE
    return isinstance(data, dict) and "openapi" in data


def _openapi_lint(root: Path, deadline: float, skipped: list[Detail]) -> dict:
    """Regole interne di `openapi-lint.py` (piano 1C-3) su ogni contratto: un contratto con
    errori -> `fail`; nessun contratto -> `not_run`; tempo finito prima di un contratto ->
    `TOOL_TIMEOUT` (come per gli strumenti esterni). Una voce saltata (aggiunta a `skipped`) ->
    sempre `error`: il gate legge solo lo stato, e un contratto non letto non deve passare."""
    contracts = _contracts(root, skipped, deadline)
    res: dict = {"tool": "openapi-lint", "files": contracts[:_MAX_RESULT_FILES]}
    if len(contracts) > _MAX_RESULT_FILES:
        res["files_total"] = len(contracts)
    if not contracts and not skipped:
        res.update(status="not_run", output="nessun contratto OpenAPI in progetto/contratti/")
        return res
    statuses: list[str] = []
    problems: list[str] = []
    timed_out = False

    def note(line: str) -> None:
        if len(problems) < _MAX_LINES:  # mai oltre il tetto dell'uscita; una riga ciascuno
            problems.append(" ".join(line.split()))
    if skipped:
        note(f"{len(skipped)} voci di progetto/contratti/ non controllate (FILE_SKIPPED)")
    for rel in contracts:
        if time.monotonic() >= deadline:
            timed_out = True
            break
        try:
            doc = openapi.load(root, rel)
        except AvtError as exc:
            statuses.append(exc.status if exc.status in ("fail", "not_run") else "error")
            note(f"{clip(rel)}: {exc.code} {clip(exc.message)}")
            continue
        blocking = [d for d in openapi.lint_internal(doc) if d.severity == "error"]
        statuses.append("fail" if blocking else "pass")
        for d in blocking[:_MAX_LINES]:
            note(f"{clip(rel)}: {d.code} {clip(d.message)}")
    status = "error" if skipped else next(
        (s for s in ("fail", "error", "not_run") if s in statuses), "pass")
    if timed_out and status in ("pass", "not_run"):
        res.update(status="error", output="TOOL_TIMEOUT")
        return res
    res["status"] = status
    res["output"] = "" if status == "pass" else _trim("\n".join(problems))
    if timed_out:
        res["timed_out"] = True
    return res


def _adapter(root: Path, name: str, rels: list[str], upstream: int, deadline: float
             ) -> tuple[dict, list[Detail]]:
    """`semgrep`/`gitleaks` del livello 3 con gli adattatori (K11) sui file di --files.
    `upstream` sono i file di --files gia saltati (fuori dalla radice o non trovati: il livello
    3 non sa delle cancellazioni, sentenza S15): contano tra i non controllati."""
    from avt import sast  # import tardivo: serve solo alle voci semgrep e gitleaks
    counts: dict = {"scanned": 0, "skipped": 0, "findings": 0}
    try:
        status, own, findings = sast.scan_files(root, name, rels, deadline - time.monotonic(),
                                                counts=counts, upstream_skips=upstream)
    except AvtError as exc:
        status = exc.status if exc.status in ("fail", "not_run") else "error"
        own, findings = [Detail(exc.code, "error", clip(exc.message))], []
    skipped = counts["skipped"] + upstream
    res: dict = {"tool": name, "status": status, "files": rels[:_MAX_RESULT_FILES]}
    if len(rels) > _MAX_RESULT_FILES:
        res["files_total"] = len(rels)
    res.update(scanned=counts["scanned"], skipped=skipped, findings=findings,
               findings_total=counts["findings"])
    first = next((d for d in own if d.code != "FILE_SKIPPED"), None)
    output = "" if status == "pass" or first is None else clip(first.message)
    if skipped:
        note = f"{skipped} file non controllati"
        output = f"{output} ({note})" if output else note
    res["output"] = output
    return res, own


def run_level3(root: Path, files: list[str] | None, wave: str | None,
               timeout_s: float = LEVEL3_TIMEOUT_S) -> tuple[Status, list[Detail], list[dict]]:
    """Livello 3 (K3): gli strumenti di `checks.level3` sull'intero progetto, con una sola
    scadenza. Con `wave` ogni risultato si scrive in `stato/wave/<W>.tools/<nome>.json` per il
    gate della wave; `files` vale per le voci `{files}` e per gli adattatori `semgrep` e
    `gitleaks` (K11)."""
    root = Path(root)
    if wave is not None and (not isinstance(wave, str) or not waves.WAVE_ID.fullmatch(wave)):
        raise AvtError("ARGS_INVALID", f"Wave non valida: {clip(wave)} (forma Wnn)")
    project = config.load_project(root)
    specs = entry_specs(_checks_section(project).get("level3"), "checks.level3",
                         tuple(LEVEL3_TOOLS), "{files}", 3, unique=True)
    details: list[Detail] = []
    results: list[dict] = []
    if not specs:
        details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                              "Nessuno strumento di livello 3 configurato (checks.level3)."))
        return Status.NOT_RUN, details, results
    out_dir = _results_dir(root, wave) if wave is not None else None
    run_at = clock.iso(clock.now())  # una sola ora per tutti i risultati di questa esecuzione
    if out_dir is not None:
        # Prima dei controlli ogni strumento riceve `not_run`: un'esecuzione interrotta non
        # lascia al gate un `pass` di un'esecuzione precedente.
        for name, _ in specs:
            pending = {"tool": name, "status": "not_run",
                       "output": "esecuzione del livello 3 in corso o interrotta"}
            _write_result(out_dir, wave, pending,
                          [Detail("RUN_INCOMPLETE", "warning",
                                  f"{name}: esecuzione del livello 3 non conclusa")], 0, run_at)
    before = len(details)
    rels = _project_rels(root, files or [], details)
    upstream = len(details) - before  # file di --files saltati: fuori dalla radice o non trovati
    deadline = time.monotonic() + timeout_s
    for name, command in specs:
        started = time.monotonic()
        if command is not None:
            cmd = _custom_command(command, rels)
            res = _run_command(name, cmd, root, deadline)
            own = _result_details(name, res, clip(", ".join(cmd[3])) or None, timeout_s)
        elif name in _ADAPTERS:
            res, own = _adapter(root, name, rels, upstream, deadline)
        elif name == "openapi-lint":
            skipped: list[Detail] = []
            res = _openapi_lint(root, deadline, skipped)
            if res["status"] == "not_run":  # nessun contratto, o nessuno controllabile
                own = [Detail("NO_CHECKS_CONFIGURED", "warning", f"openapi-lint: {res['output']}")]
            else:
                own = _result_details(name, res, None, timeout_s)
            own = skipped + own
        else:
            argv = _known_argv(project, LEVEL3_TOOLS[name] or [name], name)
            res = _run_command(name, (argv, [], [], []), root, deadline,
                               exit_map=EXIT_CODES.get(name))
            res.pop("files", None)  # suite intera: nessun elenco di file
            own = _result_details(name, res, None, timeout_s)
        results.append(res)
        details.extend(own)
        if out_dir is not None:
            _write_result(out_dir, wave, res, own, int((time.monotonic() - started) * 1000),
                          run_at)
    return _overall(results), cap_details(details), results
