"""Regole Semgrep delle buone pratiche: file della regola e prova sugli esempi della voce (K12 del
piano 1C-4). Il catalogo è in `avt.practices`."""

import json
import os
import re
import stat
import tempfile
from pathlib import Path

from avt import config, paths, tools
from avt.entries import EntryTooLarge, render_entry
from avt.errors import AvtError
from avt.locking import atomic_write_text, file_lock
from avt.practices import MAX_RULE_PATH, _guarded_entry, _has_link, catalog
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import clip

# ---------------------------------------------------------------- prova della regola

BPR_ID = re.compile(r"BPR-[0-9]{4,}")  # solo cifre ASCII
RULE_TIMEOUT_S = 120.0
# estensione dei file d'esempio per il primo linguaggio noto di `applies_to`
RULE_EXTENSIONS = {
    "python": ".py", "typescript": ".ts", "javascript": ".js", "go": ".go", "rust": ".rs",
    "java": ".java", "kotlin": ".kt", "c#": ".cs", "csharp": ".cs", "c": ".c", "c++": ".cpp",
    "cpp": ".cpp", "ruby": ".rb", "php": ".php", "swift": ".swift", "scala": ".scala",
    "bash": ".sh", "shell": ".sh", "terraform": ".tf", "hcl": ".tf", "yaml": ".yaml",
    "json": ".json", "solidity": ".sol", "lua": ".lua", "elixir": ".ex", "ocaml": ".ml",
}
# niente rete: metriche e controllo della versione spenti anche dall'ambiente
SEMGREP_ENV = {"SEMGREP_SEND_METRICS": "off", "SEMGREP_ENABLE_VERSION_CHECK": "0"}
# codici di uscita di Semgrep per una regola guasta: la prova non è superata (sentenza S9)
RULE_EXIT_CODES = {4: "pattern non valido", 5: "YAML non leggibile",
                   7: "configurazione non valida", 8: "linguaggio non valido"}
# tipi di `errors[]` che vengono dalla regola, dalla configurazione o dagli esempi (un esempio
# che non si analizza: S9), non dallo strumento
_RULE_ERROR = re.compile(r"rule|pattern|config|yaml|language|schema|syntax|lexical|pars(?:e|ing)",
                         re.IGNORECASE)


def check_bpr(value: str) -> str:
    if not isinstance(value, str) or not BPR_ID.fullmatch(value):
        raise AvtError("ARGS_INVALID",
                       f"Pratica non valida (attesa BPR-nnnn): {clip(value)!r}")
    return value


def _not_applicable(message: str) -> AvtError:
    return AvtError("RULE_NOT_APPLICABLE", message, status="fail")


def _rule_invalid(message: str) -> AvtError:
    return AvtError("RULE_FILE_INVALID", message, status="fail")


def _too_large(what: str) -> AvtError:
    return AvtError("INPUT_TOO_LARGE", f"{what} supera {MAX_INPUT_BYTES} byte: non viene letto",
                    status="fail")


def rule_path(practice: dict) -> Path:
    """Il file della regola di una pratica del catalogo (`path` e `rule_file` come li dà
    `catalog`). Come nello spec 00 §3.5 (`rule_file: buone-pratiche/regole/BPR-n.semgrep.yml`)
    un percorso relativo parte dalla radice della memoria che contiene il catalogo (la cartella
    sopra `buone-pratiche`: `.team-memory/conoscenza` o la memoria generale). Il file deve
    stare dentro la cartella del catalogo, senza collegamenti in nessun tratto, essere un file
    regolare e al massimo `MAX_INPUT_BYTES`; altrimenti `AvtError` `RULE_FILE_INVALID` (o
    `INPUT_TOO_LARGE`), stato `fail`."""
    raw = practice.get("rule_file")
    if not isinstance(raw, str) or len(raw) > MAX_RULE_PATH or "\x00" in raw:
        raise _rule_invalid("rule_file deve essere un percorso di testo (al massimo "
                            f"{MAX_RULE_PATH} caratteri)")
    folder = Path(os.path.normpath(Path(practice["path"]).parent))
    base = folder.parent
    given = Path(raw.strip())
    candidate = Path(os.path.normpath(given if given.is_absolute() else base / given))
    if candidate == folder or not candidate.is_relative_to(folder):
        raise _rule_invalid(f"rule_file deve stare dentro la cartella del catalogo "
                            f"({folder.name}/): {clip(raw)}")
    if _has_link(base, candidate):
        raise _rule_invalid(f"rule_file passa da un collegamento: {clip(raw)}")
    try:
        info = os.lstat(candidate)
    except OSError:
        raise _rule_invalid(f"rule_file non trovato: {clip(raw)}") from None
    if not stat.S_ISREG(info.st_mode):
        raise _rule_invalid(f"rule_file non è un file regolare: {clip(raw)}")
    if info.st_size > MAX_INPUT_BYTES:
        raise _too_large("rule_file")
    return candidate


def _read_rule(path: Path) -> bytes:
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_INPUT_BYTES + 1)
    except OSError as exc:
        raise _rule_invalid(f"rule_file illeggibile ({exc.strerror})") from None
    if len(data) > MAX_INPUT_BYTES:
        raise _too_large("rule_file")
    return data


def _extension(applies_to: list[str]) -> str:
    for item in applies_to:
        if item in RULE_EXTENSIONS:
            return RULE_EXTENSIONS[item]
    raise _not_applicable("applies_to non nomina un linguaggio noto: non si sa con quale "
                          "estensione provare gli esempi")


def _example(meta: dict, field: str) -> str:
    value = meta.get(field)
    if not isinstance(value, str) or not value.strip():
        raise _not_applicable(f"{field} assente o vuoto: la regola non si può provare")
    return value


def _semgrep_command(root: Path) -> list[str]:
    """`tools.semgrep` con le stesse regole degli adattatori (`tools.plain_command`): niente
    opzioni proprie, programma relativo risolto rispetto alla radice."""
    project = None
    if (paths.area_path(root, "config") / "project.yaml").is_file():
        project = config.load_project(root)
    return tools.plain_command("semgrep", project, root)


def _tool_error(message: str) -> AvtError:
    return AvtError("TOOL_ERROR", clip(message), status="error")


def _error_type(item) -> str:
    kind = item.get("type") if isinstance(item, dict) else None
    if isinstance(kind, list) and kind:
        kind = kind[0]
    return kind if isinstance(kind, str) else ""


def _match_counts(run: "tools.ToolRun", good: str, bad: str) -> tuple[int, int, str | None]:
    """(risultati sul file giusto, su quello sbagliato, motivo se la regola è guasta).
    Una regola guasta (codici di uscita di `RULE_EXIT_CODES` o errori di regola/configurazione
    in `errors[]`) è un difetto del contenuto: la prova non è superata (sentenza S9). Ogni
    altra anomalia è un guasto dello strumento -> `AvtError` `error`."""
    if run.timed_out:
        raise AvtError("TOOL_TIMEOUT", f"semgrep oltre {RULE_TIMEOUT_S:g} secondi",
                       status="error")
    if run.returncode is None:
        raise _tool_error(f"semgrep non avviato: {run.stderr.strip() or 'motivo ignoto'}")
    if run.returncode in RULE_EXIT_CODES:
        text = run.stderr.strip() or run.stdout.strip() or "nessun messaggio"
        return 0, 0, clip(f"semgrep uscito con {run.returncode} "
                          f"({RULE_EXIT_CODES[run.returncode]}): {text}")
    if run.returncode != 0:
        raise _tool_error(f"semgrep uscito con {run.returncode}: "
                          f"{run.stderr.strip() or run.stdout.strip() or 'nessun messaggio'}")
    if run.truncated:
        raise _tool_error("uscita di semgrep oltre il tetto: risultato non affidabile")
    try:
        data = json.loads(run.stdout)
    except (ValueError, RecursionError):
        raise _tool_error("uscita di semgrep non leggibile come JSON") from None
    results = data.get("results") if isinstance(data, dict) else None
    errors = data.get("errors", []) if isinstance(data, dict) else None
    if not isinstance(results, list) or not isinstance(errors, list):
        raise _tool_error("uscita di semgrep senza 'results' o 'errors' validi")
    serious = [e for e in errors if not (isinstance(e, dict) and e.get("level") == "warn")]
    broken = [e for e in serious if _RULE_ERROR.search(_error_type(e))]
    for group, rule_fault in ((broken, True), (serious, False)):
        if not group:
            continue
        first = group[0]
        text = first.get("message") if isinstance(first, dict) else first
        message = (f"semgrep ha segnalato {len(group)} errori ({clip(_error_type(first), 60)}): "
                   f"{clip(text)}")
        if rule_fault:
            return 0, 0, message
        raise _tool_error(message)
    counts = {good: 0, bad: 0}
    for item in results:
        where = item.get("path") if isinstance(item, dict) else None
        name = Path(where).name if isinstance(where, str) else None
        if name in counts:
            counts[name] += 1
    return counts[good], counts[bad], None


def _store_tested(path: Path, bpr_id: str, rule_file: str, value: bool) -> None:
    """`rule_tested` nella voce, sotto lock e con la voce riletta (stessa pratica, stessa
    regola: altrimenti l'esito non vale e nulla si scrive)."""
    with file_lock(path):
        meta, body = _guarded_entry(path)
        if (meta.get("id") != bpr_id or meta.get("type") != "practice"
                or meta.get("rule_file") != rule_file):
            raise AvtError("PRACTICE_INVALID", f"{bpr_id} è cambiata durante la prova")
        meta["rule_tested"] = value
        try:
            text = render_entry(meta, body, MAX_INPUT_BYTES)
        except EntryTooLarge:
            text = None
        if text is None or len(text.encode("utf-8")) > MAX_INPUT_BYTES:
            raise AvtError("INPUT_TOO_LARGE", f"{bpr_id} supererebbe {MAX_INPUT_BYTES} byte: "
                           f"non viene riscritta")
        atomic_write_text(path, text)


def test_rule(root: Path, bpr_id: str) -> tuple[bool | None, list[Detail]]:
    """Prova la regola Semgrep scritta dall'agente in `rule_file` (K12): 0 risultati su
    `example_good`, almeno 1 su `example_bad`. L'esito va in `rule_tested` della voce;
    `None` (e nessuna scrittura) se Semgrep manca. Guasti dello strumento -> `AvtError`
    `error` e la voce non cambia."""
    root = Path(root)
    check_bpr(bpr_id)
    practices, _ = catalog(root)
    practice = next((p for p in practices if p["id"] == bpr_id), None)
    if practice is None:
        raise AvtError("PRACTICE_NOT_FOUND", f"Pratica non trovata nel catalogo: {bpr_id}",
                       status="fail")
    path = Path(practice["path"])
    meta, _ = _guarded_entry(path)
    if meta.get("check") != "mechanical":
        raise _not_applicable(f"{bpr_id} non è una pratica meccanica (check: "
                              f"{clip(meta.get('check'), 30)}): resta di giudizio")
    raw_rule = meta.get("rule_file")
    if raw_rule is None or (isinstance(raw_rule, str) and not raw_rule.strip()):
        raise _not_applicable(f"{bpr_id} non ha rule_file: scrivi prima la regola")
    rule = rule_path({"path": str(path), "rule_file": raw_rule})
    ext = _extension(practice["applies_to"])
    good_text, bad_text = _example(meta, "example_good"), _example(meta, "example_bad")
    rule_bytes = _read_rule(rule)
    good, bad = f"good{ext}", f"bad{ext}"
    with tempfile.TemporaryDirectory(prefix="avt-rule-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        (work / "rule.yaml").write_bytes(rule_bytes)
        (work / good).write_text(good_text, encoding="utf-8", newline="")
        (work / bad).write_text(bad_text, encoding="utf-8", newline="")
        # gli esempi arrivano fino a MAX_INPUT_BYTES: oltre il tetto predefinito di Semgrep
        # (1 MB) verrebbero saltati in silenzio e la prova sembrerebbe superata
        # --disable-nosem: un `# nosemgrep` negli esempi non falsa la prova (S11)
        argv = _semgrep_command(root) + ["scan", "--json", "--metrics=off",
                                         "--disable-version-check", "--disable-nosem",
                                         f"--max-target-bytes={MAX_INPUT_BYTES + 1}",
                                         "--config", "rule.yaml", good, bad]
        run = tools.run(argv, work, RULE_TIMEOUT_S, SEMGREP_ENV)
    if run.missing:
        return None, [Detail("TOOL_NOT_INSTALLED", "warning",
                             "semgrep non installato: la regola non è stata provata e la voce "
                             "non cambia", bpr_id)]
    on_good, on_bad, broken = _match_counts(run, good, bad)
    ok = broken is None and on_good == 0 and on_bad >= 1
    _store_tested(path, bpr_id, raw_rule, ok)
    if broken is not None:
        return False, [Detail("RULE_INVALID", "error",
                              f"La regola non è valida e non è stata provata: {broken}",
                              clip(str(raw_rule)))]
    if ok:
        return True, []
    return False, [Detail("RULE_TEST_FAILED", "error",
                          f"La regola dà {on_good} risultati sull'esempio giusto (attesi 0) e "
                          f"{on_bad} su quello sbagliato (attesi almeno 1)",
                          clip(str(raw_rule)))]
