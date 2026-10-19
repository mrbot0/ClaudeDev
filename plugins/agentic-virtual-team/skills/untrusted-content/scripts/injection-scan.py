#!/usr/bin/env python3
"""injection-scan.py: cerca testo sospetto e dati personali in file esterni (skill untrusted-content)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import injection, paths  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "injection-scan"
VERSION = "1.0.0"
BINARY_PROBE = 8192


def _files(target: Path) -> list[Path]:
    if target.is_dir():
        return sorted(p for p in target.rglob("*") if p.is_file())
    return [target]


def _label(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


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
    scanned = n_injection = n_pii = 0
    for file in _files(target):
        try:
            data = file.read_bytes()
        except OSError as e:
            details.append(Detail("FILE_UNREADABLE", "warning",
                                  f"File non leggibile: {type(e).__name__}", _label(file, root)))
            continue
        if b"\x00" in data[:BINARY_PROBE]:
            continue
        scanned += 1
        for f in injection.scan_text(data.decode("utf-8", errors="replace")):
            where = f"{_label(file, root)}:{f.line}"
            if f.kind == "injection":
                n_injection += 1
                details.append(Detail("INJECTION_SUSPECT", "warning",
                                      f"Testo sospetto ({f.subtype}): {f.excerpt}", where))
            else:
                n_pii += 1
                details.append(Detail("PII_FOUND", "warning",
                                      f"Dato personale ({f.subtype}): {f.excerpt}", where))
    return Result(TOOL, VERSION, Status.PASS,
                  f"{scanned} file letti: {n_injection} testi sospetti, {n_pii} dati personali",
                  details, extra={"files": scanned, "injection": n_injection, "pii": n_pii})


def main() -> int:
    parser = argparse.ArgumentParser(prog="injection-scan.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("scan")
    p.add_argument("path")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
