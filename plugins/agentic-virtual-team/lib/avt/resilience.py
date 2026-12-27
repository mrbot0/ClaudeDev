"""Regole Semgrep sulla resilienza delle chiamate esterne (`resilience-lint.py`, M6 del piano 2A).

Le regole stanno nella skill `integration-engineering` e girano con l'adattatore di `avt.sast`
(copia dei file, nessun registro online, configurazioni del repository ignorate). Il messaggio di
ogni regola comincia con il codice del rilievo. Le regole del progetto e del catalogo restano
all'adattatore: qui non si aggiungono."""
import re
from pathlib import Path, PurePosixPath

from . import inputs, sast
from .result import Detail
from .text import clip

RULES_FILE = (Path(__file__).resolve().parents[2]
              / "skills/integration-engineering/rules/resilience.yml")
CODES = ("NO_TIMEOUT", "UNBOUNDED_RETRY", "UNHANDLED_ERROR")
SUFFIXES = {".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}  # Semgrep non legge .mts e .cts
_CODED = re.compile(rf"(?:^|: )({'|'.join(CODES)}): ", re.ASCII)


def _coded(detail: Detail) -> Detail:
    match = _CODED.search(detail.message) if detail.code == "CHECK_FAILED" else None
    if match is None:
        return detail
    return Detail(match[1], detail.severity, detail.message[match.end():], detail.where)


def lint(root: Path, files: list[str]) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, conti) dei file indicati, relativi alla radice o assoluti."""
    wanted, details = [], []
    for name in files:
        base, path = inputs.resolve(root, name, kind="file", label="Il file da controllare",
                                    missing_code="PATH_NOT_FOUND")
        rel = path.relative_to(base).as_posix()
        if PurePosixPath(rel).suffix.lower() in SUFFIXES:
            wanted.append(rel)
        else:
            details.append(Detail("FILE_SKIPPED", "warning", "Linguaggio non coperto: le regole "
                                  "sono per Python, JavaScript e TypeScript (non .mts e .cts)",
                                  clip(rel)))
    counts = {"scanned": 0, "skipped": 0, "findings": 0}
    skipped: list[Detail] = []
    if wanted:
        command = sast._command(root, sast._project(root), "semgrep")
        rules = [(RULES_FILE.name, RULES_FILE.read_bytes())]
        try:
            status, own, _ = sast._scan(root, "semgrep", wanted, sast.SCAN_TIMEOUT_S, command,
                                        rules, counts, skipped, len(details))
        except OSError as exc:
            status, own, _ = sast._tool_error("semgrep: cartella temporanea non utilizzabile "
                                              f"({type(exc).__name__})")
        if status in ("pass", "fail") and counts["scanned"]:
            left_out = {d.where for d in skipped}
            unread = [clip(rel) for rel in dict.fromkeys(wanted)
                      if clip(rel) not in counts["paths"] | left_out]
            details += [Detail("FILE_SKIPPED", "warning", "Semgrep non dichiara di averlo letto",
                               rel) for rel in unread]
            counts["scanned"] = max(0, counts["scanned"] - len(unread))
            if unread and status == "pass":
                status = "not_run"
    else:
        status, own = "not_run", [Detail("NO_FILES", "warning", "Nessun file da controllare")]
    extra = {"files_checked": counts["scanned"] if status != "error" else 0,
             "files_skipped": counts["skipped"] + len(details), "findings": counts["findings"]}
    return status, details + skipped + [_coded(d) for d in own], extra


def summary(status: str, details: list[Detail], extra: dict) -> str:
    files = f"{extra['files_checked']} file"
    if extra["files_skipped"]:
        files += f" ({extra['files_skipped']} non controllati)"
    if status == "pass":
        return f"Nessun problema di resilienza in {files}"
    if status == "fail":
        return f"{extra['findings']} problemi di resilienza in {files}"
    first = next((d for d in details if d.code != "FILE_SKIPPED"), None)
    if first is None:
        where = next((d.where for d in details), "")
        return clip(f"Controllo non completo: {files}, il primo non letto e {where}", 300)
    return clip(f"Controllo non eseguito: {first.code}: {first.message}", 300)
