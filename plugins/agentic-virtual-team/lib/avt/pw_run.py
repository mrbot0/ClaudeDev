"""Esecuzione (`run`) e ripetizione (`flaky`) dei test Playwright, con il report JSON normalizzato
(K13 del piano 1C-4)."""

import json
import os
import re
from pathlib import Path

from avt import config, inputs, paths, scheduler, tools
from avt.errors import AvtError
from avt.result import Detail
from avt.text import cap_details, clip

# ---------------------------------------------------------------- esecuzione (K13)
#
# `run` e `flaky` lanciano `npx --no-install playwright test --reporter=json` nella radice
# (Playwright legge la configurazione del progetto: e l'uso previsto, K13). `--no-install`: npx
# non scarica mai pacchetti; nessuno script scarica i browser. Il report JSON su stdout e un
# input ostile: al massimo `MAX_TOOL_OUTPUT` byte (oltre -> `error`), annidamento e numero di
# nodi visitati con un tetto, titoli e messaggi tagliati.

RUN_TIMEOUT_S = 30 * 60
MAX_REPEAT = 100  # ripetizioni di pw-flaky
MAX_FLAKY_TESTS = 50  # filtri di --tests
MAX_FILTER_CHARS = 500
MAX_GREP_CHARS = 1000
MAX_REPORT_NODES = 200_000  # suite, spec, test e risultati visitati nel report
MAX_SUITE_DEPTH = 50
MAX_TESTS = 10_000  # test distinti (file, riga, titolo, progetto) ricordati
_TITLE_PART_CHARS = 100
_TITLE_CHARS = 300
_ERROR_CHARS = 300
_ERROR_READ_CHARS = 4000

_PROJECT = re.compile(r"[A-Za-z0-9_.-]{1,50}")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_SPACES = re.compile(r"\s+")
_LINE_SUFFIX = re.compile(r":\d+(?::\d+)?$")
_REPORT_START = re.compile(r"(?m)^\{")
_NOT_INSTALLED = re.compile(
    r"canceled due to missing packages|could not determine executable to run"
    r"|cannot find module ['\"](?:@playwright/test|playwright)"
    r"|playwright: (?:command )?not found|'playwright' is not recognized"
    r"|please install @playwright/test", re.IGNORECASE)
_BROWSER_MISSING = "Executable doesn't exist"
_NO_TESTS = "No tests found"

# il report va su stdout: le variabili che lo manderebbero in un file si tolgono; npm non
# controlla aggiornamenti (nessuna rete)
PLAYWRIGHT_ENV = {"PLAYWRIGHT_JSON_OUTPUT_NAME": None, "PLAYWRIGHT_JSON_OUTPUT_FILE": None,
                  "PLAYWRIGHT_JSON_OUTPUT_DIR": None, "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1",
                  "NPM_CONFIG_UPDATE_NOTIFIER": "false"}

_STATUS_OF = {"expected": "passed", "unexpected": "failed", "flaky": "flaky",
              "skipped": "skipped"}
_RANK = {"skipped": 0, "passed": 1, "flaky": 2, "failed": 3}


def _report_error(message: str) -> AvtError:
    return AvtError("TOOL_ERROR", clip(message, 400), status="error")


def _load_json(text: str):
    """Il report JSON; se stdout ha righe di rumore attorno (log del webServer), il report
    dalla prima riga che inizia con `{`."""
    try:
        return json.loads(text)
    except RecursionError as exc:
        raise _report_error("report di Playwright troppo annidato") from exc
    except ValueError:
        pass
    start = _REPORT_START.search(text)
    if start is not None:
        try:
            return json.JSONDecoder().raw_decode(text, start.start())[0]
        except RecursionError as exc:
            raise _report_error("report di Playwright troppo annidato") from exc
        except ValueError:
            pass
    raise _report_error("uscita di Playwright non leggibile come JSON")


def _message(value) -> str:
    """Testo di un errore di Playwright: senza colori ANSI, spazi compattati, tagliato."""
    text = value.get("message") if isinstance(value, dict) else value
    if not isinstance(text, str):
        text = value.get("value") if isinstance(value, dict) else None
    if not isinstance(text, str) or not text:
        return ""
    text = _ANSI.sub("", text[:_ERROR_READ_CHARS])
    return clip(_SPACES.sub(" ", text).strip(), _ERROR_CHARS)


def _result_error(result: dict) -> str:
    text = _message(result.get("error"))
    if not text and isinstance(result.get("errors"), list):
        for item in result["errors"][:10]:
            text = _message(item)
            if text:
                break
    return text


def _report_file(root: Path | None, root_dir, file) -> str:
    """Percorso del file di un test relativo alla radice: `file` e relativo a `config.rootDir`;
    se la cartella non sta dentro la radice, il percorso cosi come lo da il report."""
    if not isinstance(file, str) or not file or "\x00" in file:
        return "?"
    if (root is not None and isinstance(root_dir, str) and 0 < len(root_dir) <= 4096
            and "\x00" not in root_dir and len(file) <= 4096 and os.path.isabs(root_dir)):
        full = Path(os.path.normpath(os.path.join(root_dir, file)))
        for base in (Path(os.path.normpath(Path(root))), Path(root).resolve()):
            try:
                return clip(full.relative_to(base).as_posix())
            except ValueError:
                continue
    return clip(file[:4096].replace("\\", "/"))


def _line_of(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 \
        else None


class _Report:
    """Report normalizzato: conti per esito, test distinti (al massimo `MAX_TESTS`), errori
    fuori dai test."""

    def __init__(self) -> None:
        self.counts = {"passed": 0, "failed": 0, "skipped": 0, "flaky": 0}
        self.tests: dict[tuple, dict] = {}
        self.unlisted = 0
        self.errors: list[str] = []
        self.errors_total = 0
        self.nodes = 0

    def visit(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_REPORT_NODES:
            raise _report_error(f"report di Playwright oltre {MAX_REPORT_NODES} voci")

    @property
    def executed(self) -> int:
        return self.counts["passed"] + self.counts["failed"] + self.counts["flaky"]


def _shape(message: str) -> AvtError:
    return _report_error(f"report di Playwright non valido: {message}")


def _list(container: dict, key: str) -> list:
    value = container.get(key, [])
    if not isinstance(value, list):
        raise _shape(f"'{key}' non e un elenco")
    return value


def _add_test(report: _Report, root: Path | None, root_dir, spec: dict, suite: dict,
              titles: tuple, case) -> None:
    if not isinstance(case, dict):
        raise _shape("un test non e un oggetto")
    raw_status = case.get("status")
    status = _STATUS_OF.get(raw_status, "failed") if isinstance(raw_status, str) else "failed"
    report.counts[status] += 1
    expected = case.get("expectedStatus")
    expected = expected if isinstance(expected, str) else "passed"
    runs = passes = 0
    error = ""
    for result in _list(case, "results"):
        report.visit()
        if not isinstance(result, dict):
            raise _shape("un risultato non e un oggetto")
        outcome = result.get("status")
        if not isinstance(outcome, str) or outcome in ("skipped", "interrupted"):
            continue
        runs += 1
        if outcome == expected:
            passes += 1
        elif not error:
            error = _result_error(result) or f"esito {clip(outcome, 30)}"
    if status == "failed" and not error:
        error = "esito sconosciuto" if raw_status not in _STATUS_OF else "nessun messaggio"
    file = spec.get("file") if spec.get("file") is not None else suite.get("file")
    title = spec.get("title")
    parts = titles + ((clip(title, _TITLE_PART_CHARS),) if isinstance(title, str) else ())
    project = case.get("projectName")
    entry_key = (file if isinstance(file, str) else None, _line_of(spec.get("line")),
                 parts, project if isinstance(project, str) else "")
    entry = report.tests.get(entry_key)
    if entry is None:
        if len(report.tests) >= MAX_TESTS:
            report.unlisted += 1
            return
        entry = {"title": clip(" › ".join(parts) or "?", _TITLE_CHARS),
                 "file": _report_file(root, root_dir, file), "line": entry_key[1],
                 "project": clip(entry_key[3], 50), "status": status, "runs": 0, "passes": 0,
                 "error": None}
        report.tests[entry_key] = entry
    elif _RANK[status] > _RANK[entry["status"]]:
        entry["status"] = status
    entry["runs"] += runs
    entry["passes"] += passes
    if error and entry["error"] is None:
        entry["error"] = error


def _parse(text: str, root: Path | None) -> _Report:
    data = _load_json(text)
    if not isinstance(data, dict) or not isinstance(data.get("suites"), list):
        raise _shape("manca l'elenco 'suites'")
    config_ = data.get("config")
    root_dir = config_.get("rootDir") if isinstance(config_, dict) else None
    report = _Report()
    stack = [(suite, 1, ()) for suite in reversed(data["suites"])]
    while stack:
        suite, depth, titles = stack.pop()
        report.visit()
        if not isinstance(suite, dict):
            raise _shape("una suite non e un oggetto")
        if depth > MAX_SUITE_DEPTH:
            raise _report_error(f"report di Playwright con suite annidate oltre "
                                f"{MAX_SUITE_DEPTH} livelli")
        title = suite.get("title")
        # il primo livello e il file: il suo titolo non entra nel nome del test
        if depth > 1 and isinstance(title, str) and title:
            titles = titles + (clip(title, _TITLE_PART_CHARS),)
        for spec in _list(suite, "specs"):
            report.visit()
            if not isinstance(spec, dict):
                raise _shape("uno spec non e un oggetto")
            for case in _list(spec, "tests"):
                report.visit()
                _add_test(report, root, root_dir, spec, suite, titles, case)
        for child in reversed(_list(suite, "suites")):
            stack.append((child, depth + 1, titles))
    errors = data.get("errors", [])
    if isinstance(errors, list):
        for item in errors:
            report.visit()
            report.errors_total += 1
            if len(report.errors) < 10:
                report.errors.append(_message(item) or "errore senza messaggio")
    return report


def parse_report(json_text: str) -> tuple[dict, list[dict]]:
    """Conti (`passed`, `failed`, `skipped`, `flaky`) e test distinti di un report JSON di
    Playwright (percorsi relativi a `config.rootDir`). Report illeggibile -> `TOOL_ERROR`."""
    report = _parse(json_text, None)
    return dict(report.counts), [dict(e) for e in report.tests.values()]


# ---------------------------------------------------------------- argomenti

def _args_invalid(message: str) -> AvtError:
    return AvtError("ARGS_INVALID", message)


def _has_control(value: str) -> bool:
    """Caratteri di controllo (codice < 32, compresi NUL, CR e LF) o DEL."""
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _check_grep(grep: str | None) -> None:
    if grep is None:
        return
    if (not isinstance(grep, str) or not grep or len(grep) > MAX_GREP_CHARS
            or _has_control(grep) or grep.startswith("-")):
        raise _args_invalid(f"--grep non valido (1-{MAX_GREP_CHARS} caratteri, senza caratteri "
                            f"di controllo e senza '-' iniziale): {clip(grep)!r}")


def _check_project(project: str | None) -> None:
    if project is None:
        return
    if (not isinstance(project, str) or not _PROJECT.fullmatch(project)
            or project.startswith("-")):
        raise _args_invalid(f"--project non valido (1-50 caratteri tra A-Z a-z 0-9 _ . -, senza "
                            f"'-' iniziale): {clip(project)!r}")


def _check_filters(root: Path, tests: list[str]) -> None:
    if not isinstance(tests, list) or not tests:
        raise _args_invalid("--tests: indica almeno un test (file, file:riga o parte del nome)")
    if len(tests) > MAX_FLAKY_TESTS:
        raise _args_invalid(f"--tests: al massimo {MAX_FLAKY_TESTS} test, non {len(tests)}")
    for value in tests:
        if (not isinstance(value, str) or not value or len(value) > MAX_FILTER_CHARS
                or _has_control(value) or value.startswith("-")):
            raise _args_invalid(f"--tests: filtro non valido (1-{MAX_FILTER_CHARS} caratteri, "
                                f"senza caratteri di controllo e senza '-' iniziale): "
                                f"{clip(value)!r}")
        path = _LINE_SUFFIX.sub("", value)
        parts = path.replace("\\", "/").split("/")
        if os.path.isabs(path) or ".." in parts:  # S13: un percorso resta dentro la radice
            inputs.locate(root, path, label="--tests")


def _repeat(root: Path, repeat: int | None) -> int:
    if repeat is None:
        value = _parameter(root, "playwright.flaky_repeats")
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_REPEAT:
            raise AvtError("PARAMETER_INVALID", f"playwright.flaky_repeats deve essere un "
                           f"intero tra 1 e {MAX_REPEAT}, non {clip(value)}")
        return value
    if isinstance(repeat, bool) or not isinstance(repeat, int) or not 1 <= repeat <= MAX_REPEAT:
        raise _args_invalid(f"--repeat deve essere un intero tra 1 e {MAX_REPEAT}, "
                            f"non {clip(repeat)}")
    return repeat


def _pass_rate(root: Path) -> float:
    value = _parameter(root, "playwright.flaky_pass_rate")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
        raise AvtError("PARAMETER_INVALID", f"playwright.flaky_pass_rate deve essere un numero "
                       f"in (0, 1], non {clip(value)}")
    return float(value)


def flaky_settings(root: Path, repeat: int | None) -> tuple[int, float]:
    """(ripetizioni, soglia) di pw-flaky: `repeat` o `playwright.flaky_repeats`, e
    `playwright.flaky_pass_rate`, controllati."""
    return _repeat(root, repeat), _pass_rate(root)


def _parameter(root: Path, name: str):
    return config.load_parameters(root, scheduler.profile(root)).get(name)


# ---------------------------------------------------------------- esecuzione

def _npx(root: Path) -> list[str]:
    """`tools.npx` di project.yaml (un programma relativo si risolve dalla radice) o `npx`."""
    project = None
    if (paths.area_path(root, "config") / "project.yaml").is_file():
        project = config.load_project(root)
    command = tools.declared_command("npx", project) or ["npx"]
    first = command[0]
    if ("/" in first or "\\" in first) and not os.path.isabs(first):
        command[0] = tools.resolve(first, root) or str(Path(root) / first)
    return command


def _not_installed(message: str) -> tuple[str, None, list[Detail]]:
    return "not_run", None, [Detail("PLAYWRIGHT_NOT_INSTALLED", "warning", message)]


def _fault(code: str, message: str) -> tuple[str, None, list[Detail]]:
    return "error", None, [Detail(code, "error", clip(message, 400))]


def _execute(root: Path, extra: list[str]) -> tuple[str, "_Report | None", list[Detail]]:
    """Esegue Playwright; ("ok", report, []) o (stato, None, rilievi) per un guasto."""
    argv = _npx(root) + ["--no-install", "playwright", "test", "--reporter=json"] + extra
    try:
        run = tools.run(argv, root, RUN_TIMEOUT_S, PLAYWRIGHT_ENV)
    except AvtError as exc:
        if exc.code != "ARGS_INVALID":
            raise
        # S16: ARGS_INVALID e sempre `error` (anche da `tools.run`, che rifiuta gli argomenti
        # che cmd.exe interpreterebbe quando npx e un lanciatore .cmd/.bat): qui si aggiunge
        # solo il suggerimento.
        raise AvtError("ARGS_INVALID",
                       f"{exc.message}. npx e un lanciatore .cmd: cmd.exe non ammette & | < > "
                       "^ % negli argomenti; usa una forma equivalente (per esempio "
                       "--grep REQ-001[23] invece di REQ-0012|REQ-0013)") from exc
    if run.missing:
        return _not_installed("npx non trovato: Playwright non eseguito (test non eseguiti)")
    if run.timed_out:
        return _fault("TOOL_TIMEOUT", f"Playwright oltre il tempo massimo di {RUN_TIMEOUT_S} s")
    if run.returncode is None:
        return _fault("TOOL_ERROR", "Playwright non avviato: "
                      f"{run.stderr.strip() or 'motivo ignoto'}")
    if run.truncated:
        return _fault("TOOL_ERROR", "uscita di Playwright oltre il tetto: report non affidabile")
    try:
        report = _parse(run.stdout, root)
    except AvtError as exc:
        if exc.code != "TOOL_ERROR":
            raise
        if _NOT_INSTALLED.search(run.stderr[:65536]) or _NOT_INSTALLED.search(run.stdout[:65536]):
            return _not_installed("Playwright non installato nel progetto (npx --no-install non "
                                  "scarica pacchetti): test non eseguiti")
        tail = _message(run.stderr.strip()[-_ERROR_READ_CHARS:])
        return _fault("TOOL_ERROR", f"{exc.message} (uscita {run.returncode})"
                      + (f": {tail}" if tail else ""))
    failed = [e for e in report.tests.values() if e["status"] == "failed"]
    if (failed and not report.counts["passed"] and not report.counts["flaky"]
            and all(_BROWSER_MISSING in (e["error"] or "") for e in failed)):
        return _not_installed("browser di Playwright non installati: lo script non li scarica "
                              "(serve `npx playwright install`, con rete): test non eseguiti")
    return "ok", report, []


def _where(entry: dict) -> str:
    return f"{entry['file']}:{entry['line']}" if entry["line"] else entry["file"]


def _name(entry: dict) -> str:
    return f"{entry['title']} [{entry['project']}]" if entry["project"] else entry["title"]


def _outside_tests(report: _Report) -> tuple[str, list[Detail]] | None:
    """Esito quando nessun test e stato eseguito, oppure None. Nessun test trovato o tutti
    saltati -> `not_run`; errori della configurazione senza test -> `error`."""
    if report.executed:
        return None
    if report.errors_total and not any(_NO_TESTS in e for e in report.errors):
        return "error", [Detail("TOOL_ERROR", "error",
                                f"Playwright non ha eseguito test: {report.errors[0]}")]
    return "not_run", [Detail("NO_TESTS_RUN", "warning",
                              "Nessun test eseguito (nessun test trovato o tutti saltati): non "
                              "e un successo")]


def _global_errors(report: _Report) -> list[Detail]:
    details = [Detail("RUN_ERROR", "error", f"Errore fuori dai test: {message}")
               for message in report.errors]
    if report.errors_total > len(report.errors):
        details.append(Detail("RUN_ERROR", "error",
                              f"Altri {report.errors_total - len(report.errors)} errori fuori "
                              "dai test"))
    return details


def _unlisted(report: _Report) -> list[Detail]:
    if not report.unlisted:
        return []
    return [Detail("TESTS_UNLISTED", "warning",
                   f"Oltre {MAX_TESTS} test distinti: {report.unlisted} esecuzioni contate ma "
                   "non elencate")]


def run(root: Path, grep: str | None, project: str | None) -> tuple[str, dict, list[Detail]]:
    """`pw-run.py`: esegue i test e normalizza il report (K13). Restituisce (stato, conti
    `passed`/`failed`/`skipped`/`flaky` e `errors_outside_tests`, rilievi)."""
    _check_grep(grep)
    _check_project(project)
    extra: list[str] = []
    if grep is not None:
        extra += ["--grep", grep]
    if project is not None:
        extra += ["--project", project]
    counts = {"passed": 0, "failed": 0, "skipped": 0, "flaky": 0, "errors_outside_tests": 0}
    state, report, details = _execute(Path(root), extra)
    if report is None:
        return state, counts, details
    counts = dict(report.counts, errors_outside_tests=report.errors_total)
    empty = _outside_tests(report)
    if empty:
        return empty[0], counts, empty[1]
    for entry in report.tests.values():
        if entry["status"] == "failed":
            details.append(Detail("TESTS_FAILED", "error",
                                  f"Test fallito: {_name(entry)}: {entry['error']}",
                                  _where(entry)))
        elif entry["status"] == "flaky":
            details.append(Detail("TEST_FLAKY", "warning",
                                  f"Test riuscito solo al nuovo tentativo: {_name(entry)}",
                                  _where(entry)))
    details += _global_errors(report) + _unlisted(report)
    status = "fail" if counts["failed"] or report.errors_total else "pass"
    return status, counts, cap_details(details)


def _percent(value: float) -> str:
    return f"{round(value * 100, 1):g}%"


def _rate_percent(passes: int, runs: int) -> str:
    """Percentuale con un decimale troncata (aritmetica intera): 20000 su 20001 e 99.9%, mai
    un 100% che nasconde un fallimento."""
    tenths = passes * 1000 // runs
    return f"{tenths // 10}%" if tenths % 10 == 0 else f"{tenths // 10}.{tenths % 10}%"


def flaky(root: Path, tests: list[str], repeat: int | None,
          stats: dict | None = None) -> tuple[str, list[dict], list[Detail]]:
    """`pw-flaky.py`: ripete i test `repeat` volte (`--repeat-each`, senza nuovi tentativi) e
    calcola il tasso di successo di ciascuno: sotto `playwright.flaky_pass_rate` e sopra 0 ->
    `FLAKY`; 0 -> `TESTS_FAILED` (K13). Restituisce (stato, test, rilievi); `stats`, se dato,
    riceve `errors_outside_tests` (errori del report fuori dai test)."""
    root = Path(root)
    _check_filters(root, tests)
    count, threshold = flaky_settings(root, repeat)
    state, report, details = _execute(
        root, ["--repeat-each", str(count), "--retries=0", "--max-failures=0", *tests])
    if stats is not None:
        stats["errors_outside_tests"] = report.errors_total if report is not None else 0
    if report is None:
        return state, [], details
    out: list[dict] = []
    bad = 0
    for entry in report.tests.values():
        runs, passes = entry["runs"], entry["passes"]
        out.append({"title": entry["title"], "file": entry["file"], "line": entry["line"],
                    "project": entry["project"], "runs": runs, "passes": passes,
                    "pass_rate": round(passes / runs, 4) if runs else None})  # solo uscita
        if not runs:
            continue
        if passes == 0:
            bad += 1
            details.append(Detail("TESTS_FAILED", "error",
                                  f"Test mai riuscito in {runs} esecuzioni: {_name(entry)}: "
                                  f"{entry['error'] or 'nessun messaggio'}", _where(entry)))
        elif passes / runs < threshold:  # confronto senza arrotondare
            bad += 1
            details.append(Detail("FLAKY", "error",
                                  f"Test instabile: {_name(entry)}: riuscito {passes} volte su "
                                  f"{runs} ({_rate_percent(passes, runs)}, "
                                  f"soglia {_percent(threshold)})",
                                  _where(entry)))
    empty = _outside_tests(report)
    if empty:
        return empty[0], out, empty[1]
    details += _global_errors(report)
    if report.unlisted:
        details.append(Detail("TESTS_UNLISTED", "error",
                              f"Oltre {MAX_TESTS} test distinti: {report.unlisted} esecuzioni "
                              "non valutate"))
    if bad or report.errors_total:
        status = "fail"
    else:
        status = "error" if report.unlisted else "pass"
    return status, out, cap_details(details)
