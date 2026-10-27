"""Adattatori Semgrep e gitleaks (K11 del piano 1C-4).

I file da controllare (aggiunti o modificati in un pacchetto di revisione, o passati dal livello 3)
si copiano in una cartella temporanea mantenendo i percorsi relativi, entro i tetti di K11: lo
strumento gira li e non legge mai le configurazioni del repository (`.semgrep.yml`,
`.semgrepignore`, `.gitleaks.toml`, `.gitleaksignore`), che non si copiano. Semgrep usa solo
regole locali: i file di `checks.semgrep_rules` di project.yaml e le regole provate del catalogo
delle buone pratiche; mai il registro online, mai la rete. gitleaks gira con `--redact` e il
valore di un segreto non entra mai nell'uscita: solo regola, file e riga."""

import json
import os
import re
import stat
import tempfile
from pathlib import Path

from avt import config, diffs, guardrails, paths, practices, tools
from avt.errors import AvtError
from avt.links import is_link, is_link_info
from avt.result import Detail
from avt.text import MAX_DETAILS, cap_details, clip

TOOLS = ("semgrep", "gitleaks")
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_FILES = 10000
MAX_RULES = 200
MAX_FINDINGS = 1000
MAX_SKIP_DETAILS = MAX_DETAILS
MAX_REPORT_BYTES = 10 * 1024 * 1024
MAX_PATH_CHARS = 1000
SCAN_TIMEOUT_S = 600.0
_BINARY_PROBE = 8192
# file che gli strumenti leggono da soli nella cartella controllata: non si copiano mai
CONTROL_FILES = {".gitleaks.toml", ".gitleaksignore", ".semgrepignore", ".semgrep.yml",
                 ".semgrep.yaml"}
CONTROL_DIRS = {".git", ".semgrep"}
# nomi di dispositivo di Windows: non si possono creare nella cartella temporanea
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)),
             *(f"lpt{i}" for i in range(10))}
_DRIVE = re.compile(r"^[A-Za-z]:")
_RULE_NAME = re.compile(r"[^A-Za-z0-9._-]")
# gravita dei rilievi (00 §3.9) per la gravita di Semgrep; gitleaks: un segreto e `critical`
SEMGREP_SEVERITY = {"CRITICAL": "critical", "ERROR": "important", "HIGH": "important"}
GITLEAKS_SEVERITY = "critical"
# gitleaks legge una configurazione anche dall'ambiente: si toglie (solo le regole predefinite)
GITLEAKS_ENV = {"GITLEAKS_CONFIG": None, "GITLEAKS_CONFIG_TOML": None}
MAX_CATALOG_DETAILS = 20
CASE_COLLISION = "stesso nome di un altro file a meno delle maiuscole"


class _Skips:
    """File non controllati: al massimo `MAX_SKIP_DETAILS` dettagli, poi solo il conto.
    `benign` conta i file senza nulla da controllare (cancellati o binari, sentenza S10)."""

    def __init__(self):
        self.items: list[Detail] = []
        self.total = 0
        self.benign = 0

    @property
    def only_benign(self) -> bool:
        return self.total > 0 and self.benign == self.total

    def add(self, reason: str, where: str, benign: bool = False) -> None:
        self.total += 1
        self.benign += benign
        if len(self.items) < MAX_SKIP_DETAILS:
            self.items.append(Detail("FILE_SKIPPED", "warning",
                                     f"File non controllato ({reason}): {where}", where))

    def details(self) -> list[Detail]:
        if self.total <= len(self.items):
            return list(self.items)
        return self.items + [Detail(
            "FILE_SKIPPED", "warning",
            f"Altri {self.total - len(self.items)} file non controllati (in tutto {self.total})")]


def _clean_rel(raw, control: bool = True) -> tuple[str | None, str]:
    """Percorso relativo pulito (`/`, senza `.`) o `None` col motivo. Mai assoluti, `..`, `:`
    (unita o flussi alternativi di Windows), nomi di dispositivo; con `control` neppure i file
    di configurazione degli strumenti."""
    if not isinstance(raw, str) or not raw or "\x00" in raw or len(raw) > MAX_PATH_CHARS:
        return None, "percorso non valido"
    text = raw.replace("\\", "/")
    if text.startswith("/") or _DRIVE.match(text):
        return None, "percorso assoluto"
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        return None, "fuori dalla radice"
    for part in parts:
        if ":" in part or part.endswith((".", " ")) or part.split(".")[0].lower() in _RESERVED:
            return None, "nome di file non ammesso"
    if control and (parts[-1].lower() in CONTROL_FILES
                    or any(p.lower() in CONTROL_DIRS for p in parts[:-1])):
        return None, "configurazione di uno strumento: non si copia"
    return "/".join(parts), ""


def _source(root: Path, rel: str) -> tuple[Path | None, os.stat_result | str]:
    """Il file `rel` sotto la radice: nessun tratto e un collegamento, file regolare. Altrimenti
    `None` col motivo."""
    current = Path(root)
    for part in rel.split("/"):
        current = current / part
        if is_link(current):
            return None, "collegamento: non si segue"
    try:
        info = os.lstat(current)
    except OSError:
        return None, "non trovato"
    if is_link_info(info):
        return None, "collegamento: non si segue"
    if not stat.S_ISREG(info.st_mode):
        return None, "non e un file regolare"
    return current, info


def _read_bounded(path: Path, info: os.stat_result, limit: int) -> bytes | None:
    """Contenuto del file (al massimo `limit` byte) se e ancora lo stesso file visto da
    `lstat`; `None` se illeggibile, cambiato o cresciuto oltre `limit`."""
    try:
        with open(path, "rb") as f:
            now = os.fstat(f.fileno())
            if (now.st_ino, now.st_dev) != (info.st_ino, info.st_dev):
                return None
            data = f.read(limit + 1)
    except OSError:
        return None
    return None if len(data) > limit else data


# ---------------------------------------------------------------- pacchetto

def files_from_package(root: Path, package: Path) -> tuple[list[str], list[Detail]]:
    """File aggiunti o modificati del pacchetto (o diff) `package` che esistono nell'albero di
    lavoro dentro la radice, senza collegamenti; cancellati, binari, fuori dalla radice,
    collegamenti, nomi uguali a meno delle maiuscole e configurazioni degli strumenti ->
    `FILE_SKIPPED` (`warning`)."""
    files, skips = _package_files(root, package)
    return files, skips.details()


def _package_files(root: Path, package: Path) -> tuple[list[str], _Skips]:
    root = Path(root)
    text = guardrails.read_input(root, str(package), "Pacchetto", "PACKAGE_NOT_FOUND")
    skips = _Skips()
    files: list[str] = []
    seen: dict[str, str] = {}
    for change in diffs.parse(text):
        where = clip(change.path)
        if change.unparsed:
            skips.add("percorso illeggibile nel diff", where)
            continue
        if change.status == "deleted":
            skips.add("cancellato", where, benign=True)
            continue
        if change.binary:
            skips.add("binario", where, benign=True)
            continue
        rel, reason = _clean_rel(change.path)
        if rel is None:
            skips.add(reason, where)
            continue
        if rel.casefold() in seen:
            if seen[rel.casefold()] != rel:
                skips.add(CASE_COLLISION, clip(rel))
            continue
        source, why = _source(root, rel)
        if source is None:
            skips.add(why, clip(rel))
            continue
        seen[rel.casefold()] = rel
        files.append(rel)
    return files, skips


# ---------------------------------------------------------------- regole

def _config_invalid(message: str) -> AvtError:
    return AvtError("CONFIG_INVALID", message, status="error")


def _project(root: Path) -> dict:
    if not (paths.area_path(root, "config") / "project.yaml").is_file():
        return {}
    return config.load_project(root)


def _declared_rules(root: Path, project: dict) -> list[tuple[str, bytes]]:
    """`checks.semgrep_rules`: file locali dentro la radice, senza collegamenti; una voce non
    valida e un errore di configurazione (mai saltata in silenzio)."""
    section = project.get("checks")
    raw = section.get("semgrep_rules") if isinstance(section, dict) else None
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_RULES:
        raise _config_invalid(f"checks.semgrep_rules deve essere una lista di al massimo "
                              f"{MAX_RULES} file di regole locali")
    out: list[tuple[str, bytes]] = []
    used = 0
    for item in raw:
        rel, reason = _clean_rel(item, control=False)
        source, info = _source(root, rel) if rel is not None else (None, reason)
        if source is None:
            raise _config_invalid(f"checks.semgrep_rules: {clip(item)}: {info} (sono ammessi "
                                  "solo file locali dentro il progetto)")
        data = _read_bounded(source, info, min(MAX_FILE_BYTES, MAX_TOTAL_BYTES - used))
        if data is None:
            raise _config_invalid(f"checks.semgrep_rules: {clip(item)}: illeggibile o oltre "
                                  f"{MAX_FILE_BYTES} byte (al massimo {MAX_TOTAL_BYTES} in "
                                  "tutto)")
        used += len(data)
        out.append((source.name, data))
    return out


def _catalog_rules(root: Path, details: list[Detail], room: int, budget: int
                   ) -> list[tuple[str, bytes]]:
    """Le regole provate del catalogo (`check: mechanical`, `rule_tested: true`), al massimo
    `room` regole e `budget` byte; una regola non piu valida -> avviso e non si usa."""
    items, own, state = practices.catalog_report(root)
    if state == "missing":  # nessuna cartella del catalogo: nessuna regola provata, nessun avviso
        return []
    if state == "refused":
        details.append(Detail("RULES_UNAVAILABLE", "warning",
                              "Catalogo delle buone pratiche presente ma non utilizzabile: le sue "
                              "regole provate non si usano"))
    details.extend(own[:MAX_CATALOG_DETAILS])
    if len(own) > MAX_CATALOG_DETAILS:
        details.append(Detail("RULES_UNAVAILABLE", "warning",
                              f"Altri {len(own) - MAX_CATALOG_DETAILS} problemi del catalogo "
                              "delle buone pratiche non mostrati"))
    out: list[tuple[str, bytes]] = []
    for item in items:
        if not (item["rule_tested"] and item["check"] == "mechanical" and item["rule_file"]):
            continue
        if len(out) >= room:
            details.append(Detail("RULES_TRUNCATED", "warning",
                                  f"Oltre {MAX_RULES} regole: le regole del catalogo da "
                                  f"{item['id']} in poi non si usano", item["id"]))
            break
        try:
            path = practices.rule_path(item)
        except AvtError as exc:
            details.append(Detail(exc.code, "warning",
                                  f"{item['id']}: regola provata non usata: {exc.message}",
                                  item["id"]))
            continue
        try:
            data = _read_bounded(path, os.lstat(path), min(MAX_FILE_BYTES, budget))
        except OSError:  # tolta dopo il controllo di rule_path
            data = None
        if data is None:
            details.append(Detail("RULE_FILE_INVALID", "warning",
                                  f"{item['id']}: regola provata illeggibile: non usata",
                                  item["id"]))
            continue
        budget -= len(data)
        out.append((path.name, data))
    return out


def _rules(root: Path, project: dict, details: list[Detail]) -> list[tuple[str, bytes]]:
    """Regole dichiarate e provate, al massimo `MAX_RULES` e `MAX_TOTAL_BYTES` in tutto."""
    rules = _declared_rules(root, project)
    used = sum(len(data) for _, data in rules)
    rules += _catalog_rules(root, details, MAX_RULES - len(rules), MAX_TOTAL_BYTES - used)
    unique: dict[bytes, tuple[str, bytes]] = {}
    for name, data in rules:
        unique.setdefault(data, (name, data))  # stessa regola dichiarata due volte: una sola
    return list(unique.values())


# ---------------------------------------------------------------- copia ed esecuzione

def _copy(root: Path, files: list[str], work: Path) -> tuple[list[str], _Skips]:
    """Copia in `work` i file controllabili, entro i tetti di K11 (numero, byte per file, byte
    totali); gli altri -> `FILE_SKIPPED`."""
    skips = _Skips()
    copied: list[str] = []
    seen: dict[str, str] = {}
    total = 0
    for raw in files:
        rel, reason = _clean_rel(raw)
        if rel is None:
            skips.add(reason, clip(raw))
            continue
        where = clip(rel)
        if rel.casefold() in seen:
            if seen[rel.casefold()] != rel:
                skips.add(CASE_COLLISION, where)
            continue
        seen[rel.casefold()] = rel
        if len(copied) >= MAX_FILES:
            skips.add(f"oltre il massimo di {MAX_FILES} file", where)
            continue
        source, info = _source(root, rel)
        if source is None:
            skips.add(info, where)
            continue
        if info.st_size > MAX_FILE_BYTES:
            skips.add(f"oltre {MAX_FILE_BYTES} byte", where)
            continue
        if total + info.st_size > MAX_TOTAL_BYTES:
            skips.add(f"oltre il totale di {MAX_TOTAL_BYTES} byte", where)
            continue
        data = _read_bounded(source, info, min(MAX_FILE_BYTES, MAX_TOTAL_BYTES - total))
        if data is None:
            skips.add("illeggibile o cambiato durante la lettura", where)
            continue
        if b"\x00" in data[:_BINARY_PROBE]:
            skips.add("binario", where, benign=True)
            continue
        dest = work.joinpath(*rel.split("/"))
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open(dest, "xb") as f:
                f.write(data)
        except OSError:
            skips.add("non copiabile nella cartella temporanea", where)
            continue
        total += len(data)
        copied.append(rel)
    return copied, skips


def _command(root: Path, project: dict, tool: str) -> list[str]:
    """`tools.<tool>` di project.yaml o il nome; un programma relativo si risolve rispetto alla
    radice (lo strumento gira nella cartella temporanea). Ammessi solo il programma o la forma
    `[<interprete>, -m, <modulo>]`: opzioni proprie (`--config p/python`, un `.gitleaks.toml`
    del diff) cambierebbero le regole -> `CONFIG_INVALID`."""
    command = tools.declared_command(tool, project) or [tool]
    plain = len(command) == 1 or (len(command) == 3 and command[1] == "-m"
                                  and not command[2].startswith("-"))
    if not plain or command[0].startswith("-"):
        raise _config_invalid(f"tools.{tool}: ammessi solo il programma o la forma "
                              f"[<interprete>, -m, <modulo>], senza opzioni proprie: "
                              f"{clip(' '.join(command))}")
    first = command[0]
    if ("/" in first or "\\" in first) and not os.path.isabs(first):
        command[0] = tools.resolve(first, root) or str(Path(root) / first)
    return command


def _rule_file_name(index: int, name: str) -> str:
    base = _RULE_NAME.sub("_", name)[:60]
    if not base.lower().endswith((".yml", ".yaml")):
        base += ".yml"
    return f"{index:03d}-{base}"


def _fault(run: tools.ToolRun, tool: str, timeout_s: float):
    if run.missing:
        return "not_run", [Detail("TOOL_NOT_INSTALLED", "warning",
                                  f"{tool} non installato: controllo non eseguito")], []
    if run.timed_out:
        return "error", [Detail("TOOL_TIMEOUT", "error",
                                f"{tool} oltre il tempo massimo di {timeout_s:g} secondi")], []
    if run.returncode is None:
        return _tool_error(f"{tool} non avviato: {run.stderr.strip() or 'motivo ignoto'}")
    return None


def _tool_error(message: str, code: str = "TOOL_ERROR"):
    return "error", [Detail(code, "error", clip(message))], []


def _rel_of(raw, work: Path) -> str:
    """Percorso di un risultato relativo alla radice del progetto (= alla copia)."""
    if not isinstance(raw, str) or not raw:
        return "?"
    path = Path(raw)
    if path.is_absolute():
        for base in (work, work.resolve()):
            try:
                return clip(path.relative_to(base).as_posix())
            except ValueError:
                continue
        return clip(path.name)
    text = raw.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return clip(text)


def _line(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 \
        else None


class _Findings:
    """Risultati normalizzati: al massimo `MAX_FINDINGS`, poi solo il conto."""

    def __init__(self):
        self.items: list[dict] = []
        self.details: list[Detail] = []
        self.total = 0

    def add(self, rule, file: str, line, severity: str, text) -> None:
        self.total += 1
        if len(self.items) >= MAX_FINDINGS:
            return
        rule = clip(rule if isinstance(rule, str) and rule else "?", 100)
        line = _line(line)
        self.items.append({"rule": rule, "file": file, "line": line, "severity": severity})
        where = f"{file}:{line}" if line is not None else file
        self.details.append(Detail("CHECK_FAILED", "error", f"{rule}: {clip(text)}", where))

    def result(self) -> list[Detail]:
        if self.total <= len(self.items):
            return self.details
        return self.details + [Detail("DETAILS_TRUNCATED", "error",
                                      f"Mostrati {len(self.items)} risultati su {self.total}")]


def _semgrep_result(run: tools.ToolRun, work: Path, timeout_s: float, counts: dict):
    fault = _fault(run, "semgrep", timeout_s)
    if fault:
        return fault
    detail = run.stderr.strip() or run.stdout.strip() or "nessun messaggio"
    if run.returncode in practices.RULE_EXIT_CODES:
        return _tool_error(f"regole Semgrep non valide ({practices.RULE_EXIT_CODES[run.returncode]}"
                           f", uscita {run.returncode}): {detail}", "RULES_INVALID")
    if run.returncode not in (0, 1):
        return _tool_error(f"semgrep uscito con {run.returncode}: {detail}")
    if run.truncated:
        return _tool_error("uscita di semgrep oltre il tetto: risultato non affidabile")
    try:
        data = json.loads(run.stdout)
    except (ValueError, RecursionError):
        return _tool_error("uscita di semgrep non leggibile come JSON")
    results = data.get("results") if isinstance(data, dict) else None
    errors = data.get("errors", []) if isinstance(data, dict) else None
    if not isinstance(results, list) or not isinstance(errors, list):
        return _tool_error("uscita di semgrep senza 'results' o 'errors' validi")
    found = _Findings()
    for item in results:
        if not isinstance(item, dict):
            continue
        extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
        start = item.get("start") if isinstance(item.get("start"), dict) else {}
        severity = SEMGREP_SEVERITY.get(str(extra.get("severity", "")).upper(), "minor")
        found.add(item.get("check_id"), _rel_of(item.get("path"), work), start.get("line"),
                  severity, extra.get("message", ""))
    serious = warned = 0
    first = None
    for error in errors:
        if isinstance(error, dict) and error.get("level") in ("warn", "info"):
            warned += 1
            continue
        serious += 1
        first = error if first is None else first
    details = found.result()
    if serious:
        text = first.get("message") if isinstance(first, dict) else first
        details.append(Detail("TOOL_ERROR", "error",
                              f"semgrep ha segnalato {serious} errori: {clip(text)}"))
    if warned:
        details.append(Detail("TOOL_WARNINGS", "warning",
                              f"semgrep ha segnalato {warned} avvisi (file non analizzati del "
                              "tutto)"))
    status = "fail" if found.total else ("error" if serious else "pass")
    counts["findings"] = found.total
    return status, details, found.items


def _gitleaks_result(run: tools.ToolRun, report: Path, work: Path, timeout_s: float,
                     counts: dict):
    """Esito di gitleaks dal rapporto JSON. Uscita 0 nessun segreto, 1 segreti (o guasto: si
    distingue col rapporto); `Secret`, `Match` e `Line` non si leggono mai nell'uscita."""
    fault = _fault(run, "gitleaks", timeout_s)
    if fault:
        return fault
    detail = run.stderr.strip() or run.stdout.strip() or "nessun messaggio"
    if run.returncode not in (0, 1):
        return _tool_error(f"gitleaks uscito con {run.returncode}: {detail}")
    try:
        info = os.lstat(report)
    except OSError:
        return _tool_error(f"gitleaks senza rapporto (uscita {run.returncode}): {detail}")
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_REPORT_BYTES:
        return _tool_error(f"rapporto di gitleaks oltre {MAX_REPORT_BYTES} byte o non regolare: "
                           "risultato non affidabile")
    try:
        leaks = json.loads(report.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError, RecursionError):
        return _tool_error("rapporto di gitleaks non leggibile come JSON")
    if not isinstance(leaks, list):
        return _tool_error("rapporto di gitleaks non e una lista")
    found = _Findings()
    for item in leaks:
        if not isinstance(item, dict):
            continue
        found.add(item.get("RuleID"), _rel_of(item.get("File"), work), item.get("StartLine"),
                  GITLEAKS_SEVERITY, item.get("Description") or "segreto trovato")
    if run.returncode == 1 and not found.total:
        return _tool_error(f"gitleaks uscito con 1 senza risultati: {detail}")
    counts["findings"] = found.total
    return ("fail" if found.total else "pass"), found.result(), found.items


def scan_files(root: Path, tool: str, files: list[str], timeout_s: float = SCAN_TIMEOUT_S,
               counts: dict | None = None, upstream_skips: int = 0
               ) -> tuple[str, list[Detail], list[dict]]:
    """K11: `tool` (`semgrep` o `gitleaks`) sui file `files` (relativi alla radice) copiati in
    una cartella temporanea. Restituisce stato (`pass|fail|error|not_run`), dettagli e
    `findings: [{"rule", "file", "line", "severity"}]` (al massimo `MAX_FINDINGS`). `counts`,
    se dato, riceve `scanned` (file copiati e controllati), `skipped` (file non controllati) e
    `findings` (risultati in tutto, anche oltre il tetto). `upstream_skips` sono i salti di
    sicurezza fatti dal chiamante prima (pacchetto, --files): con uno solo di essi l'esito
    "solo binari o cancellati" non vale.

    Ordine: nessun file -> `NO_FILES`; poi il comando (`CONFIG_INVALID`) e le regole
    (`NO_RULES`), poi la copia. Solo file binari o cancellati -> `pass` con `NO_FILES` e
    strumento non avviato (sentenza S10); nessun file copiato per altri motivi -> `not_run`."""
    if tool not in TOOLS:
        raise AvtError("ARGS_INVALID", f"Strumento non previsto: {clip(tool)} (attesi "
                       f"{', '.join(TOOLS)})", status="fail")
    counts = {} if counts is None else counts
    counts.update(scanned=0, skipped=0, findings=0)
    root = Path(root)
    details: list[Detail] = []
    if not files:
        details.append(Detail("NO_FILES", "warning", f"{tool}: nessun file da controllare"))
        return "not_run", details, []
    project = _project(root)
    command = _command(root, project, tool)
    rules = _rules(root, project, details) if tool == "semgrep" else []
    if tool == "semgrep" and not rules:
        details.append(Detail("NO_RULES", "warning",
                              "Nessuna regola Semgrep locale: dichiarale in checks.semgrep_rules "
                              "o prova le regole del catalogo (mai il registro online)"))
        return "not_run", details, []
    skipped: list[Detail] = []  # salti della copia: restano anche se poi c'e un guasto
    try:
        status, own, findings = _scan(root, tool, files, timeout_s, command, rules, counts,
                                      skipped, upstream_skips)
    except OSError as exc:  # cartella temporanea, copia delle regole: guasto, non un esito
        status, own, findings = _tool_error(f"{tool}: cartella temporanea non utilizzabile "
                                            f"({type(exc).__name__}: {exc.strerror or exc})")
    return status, cap_details(skipped + details + own), findings


def _scan(root: Path, tool: str, files: list[str], timeout_s: float, command: list[str],
          rules: list[tuple[str, bytes]], counts: dict, skipped: list[Detail], upstream: int
          ) -> tuple[str, list[Detail], list[dict]]:
    """Copia ed esecuzione; i salti della copia vanno in `skipped`, il resto si restituisce."""
    with tempfile.TemporaryDirectory(prefix="avt-sast-", ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        work = base / "files"
        work.mkdir()
        copied, skips = _copy(root, files, work)
        counts.update(scanned=len(copied), skipped=skips.total)
        skipped.extend(skips.details())
        details: list[Detail] = []
        if not copied:
            if skips.only_benign and not upstream:
                details.append(Detail("NO_FILES", "warning",
                                      f"{tool}: solo file binari o cancellati, nulla da "
                                      "controllare"))
                return "pass", details, []
            details.append(Detail("NO_FILES", "warning",
                                  f"{tool}: nessun file controllabile tra quelli dati"))
            return "not_run", details, []
        if timeout_s <= 0:
            status, own, findings = _tool_error(f"{tool}: tempo finito prima dell'avvio",
                                                "TOOL_TIMEOUT")
            return status, own, findings
        if tool == "semgrep":
            (base / "rules").mkdir()
            # --disable-nosem: il codice in revisione non zittisce i propri risultati (S11)
            argv = command + ["scan", "--json", "--metrics=off", "--disable-version-check",
                              "--disable-nosem", "--no-git-ignore",
                              f"--max-target-bytes={MAX_FILE_BYTES + 1}"]
            for index, (name, data) in enumerate(rules):
                target = _rule_file_name(index, name)
                (base / "rules" / target).write_bytes(data)
                argv += ["--config", f"../rules/{target}"]
            argv.append(".")
            # vuoto: niente esclusioni predefinite (tests/, build/...) ne del repository
            (work / ".semgrepignore").write_text("", encoding="utf-8")
            env = practices.SEMGREP_ENV
        else:
            # --ignore-gitleaks-allow: i commenti `gitleaks:allow` del diff non valgono (S11)
            argv = command + ["dir", ".", "--report-format", "json", "--report-path",
                              "../r.json", "--redact", "--no-banner", "--ignore-gitleaks-allow"]
            env = GITLEAKS_ENV
        try:
            run = tools.run(argv, work, timeout_s, env)
        except AvtError as exc:
            if exc.code != "ARGS_INVALID":
                raise
            status, own, findings = _tool_error(f"{tool} non avviato: {exc.message}")
        else:
            if tool == "semgrep":
                status, own, findings = _semgrep_result(run, work, timeout_s, counts)
            else:
                status, own, findings = _gitleaks_result(run, base / "r.json", work, timeout_s,
                                                         counts)
    return status, own, findings


# ---------------------------------------------------------------- script

def scan_package(root: Path, tool: str, package: Path) -> tuple[str, list[Detail], dict]:
    """Gli adattatori `scan --diff P`: file del pacchetto, poi `scan_files`. Extra: `files`
    (file controllati), `skipped` (file non controllati), `findings`, `findings_total`."""
    files, skips = _package_files(root, package)
    counts: dict = {"scanned": 0, "skipped": 0, "findings": 0}
    if not files and skips.only_benign:  # S10: solo file cancellati o binari (diff)
        status, findings = "pass", []
        details = [Detail("NO_FILES", "warning",
                          f"{tool}: solo file binari o cancellati, nulla da controllare")]
    else:
        status, details, findings = scan_files(root, tool, files, counts=counts,
                                               upstream_skips=skips.total - skips.benign)
    extra = {"files": counts["scanned"], "skipped": skips.total + counts["skipped"],
             "findings": findings, "findings_total": counts["findings"]}
    return status, cap_details(skips.details() + details), extra


def summary(tool: str, status: str, details: list[Detail], extra: dict) -> str:
    files, skipped = extra["files"], extra["skipped"]
    found = extra.get("findings_total", len(extra["findings"]))
    unchecked = f" ({skipped} non controllati)" if skipped else ""
    if status == "pass" and files == 0:
        return f"{tool}: nessun file da controllare (solo file binari o cancellati){unchecked}"
    if status == "pass":
        return f"{tool}: nessun problema in {files} file{unchecked}"
    if status == "fail":
        return f"{tool}: {found} risultati in {files} file{unchecked}"
    first = next((d for d in details if d.severity == "error"), None) if status == "error" \
        else next((d for d in details if d.code != "FILE_SKIPPED"), None)
    reason = f"{first.code}: {first.message}" if first else status
    what = "strumento in errore" if status == "error" else "controllo non eseguito"
    return clip(f"{tool}: {what} ({reason})", 300)
