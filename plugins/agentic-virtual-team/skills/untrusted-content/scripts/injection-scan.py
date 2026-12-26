#!/usr/bin/env python3
"""injection-scan.py: cerca testo sospetto e dati personali in file esterni (skill untrusted-content)."""
import argparse
import codecs
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import injection, links, paths  # noqa: E402
from avt.ingest import MAX_FILE_BYTES  # noqa: E402
from avt.ingest.text import decode  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "injection-scan"
VERSION = "1.0.0"
BINARY_PROBE = 8192


def _files(target: Path, skipped: list[tuple[Path, str]]) -> list[Path]:
    """File da leggere; collegamenti simbolici e giunzioni non si seguono e finiscono in `skipped`."""
    if not target.is_dir():
        return [target]
    out: list[Path] = []
    for current, dirnames, filenames in os.walk(target):
        here = Path(current)
        kept = []
        for name in sorted(dirnames):
            if links.is_link(here / name):
                skipped.append((here / name, "collegamento o giunzione non seguito"))
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = here / name
            if links.is_link(path):
                skipped.append((path, "collegamento o giunzione non seguito"))
            elif path.is_file():
                out.append(path)
    return sorted(out)


def _label(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _read(file: Path) -> tuple[str | None, str]:
    """(testo, motivo): testo None se il file si salta (troppo grande, illeggibile, binario)."""
    try:
        if file.stat().st_size > MAX_FILE_BYTES:
            return None, f"file oltre {MAX_FILE_BYTES // 2**20} MB"
        data = file.read_bytes()
    except OSError as e:
        return None, f"file non leggibile ({type(e).__name__})"
    utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    if not utf16 and b"\x00" in data[:BINARY_PROBE]:
        return None, "file binario"
    return decode(data)[0], ""


def handler(args) -> Result:
    root = paths.project_root(args.root).resolve()
    target = Path(args.path)
    if not target.is_absolute():
        target = root / target
    if not target.exists():
        return Result(TOOL, VERSION, Status.FAIL, f"Percorso non trovato: {args.path}",
                      [Detail("PATH_NOT_FOUND", "error", f"Il percorso non esiste: {args.path}",
                              args.path)])
    details: list[Detail] = []
    skipped: list[tuple[Path, str]] = []
    scanned = n_injection = n_pii = 0
    files = _files(target, skipped)
    for file in files:
        text, reason = _read(file)
        if text is None:
            skipped.append((file, reason))
            continue
        scanned += 1
        for f in injection.scan_text(text):
            where = f"{_label(file, root)}:{f.line}"
            if f.kind == "injection":
                n_injection += 1
                details.append(Detail("INJECTION_SUSPECT", "warning",
                                      f"Testo sospetto ({f.subtype}): {f.excerpt}", where))
            else:
                n_pii += 1
                details.append(Detail("PII_FOUND", "warning",
                                      f"Dato personale ({f.subtype}): {f.excerpt}", where))
    for path, reason in skipped:
        details.append(Detail("FILE_SKIPPED", "warning", f"File non controllato: {reason}",
                              _label(path, root)))
    summary = f"{scanned} file letti: {n_injection} testi sospetti, {n_pii} dati personali"
    if skipped:
        summary += f"; {len(skipped)} non controllati"
    return Result(TOOL, VERSION, Status.PASS, summary, details,
                  extra={"files": scanned, "injection": n_injection, "pii": n_pii})


def main() -> int:
    parser = argparse.ArgumentParser(prog="injection-scan.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("scan")
    p.add_argument("path")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
