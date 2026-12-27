"""`advisories.py`: vulnerabilità note delle versioni bloccate, con osv-scanner (M5).

Un manifest che non dice le versioni vere (`package.json`, `pyproject.toml`, `Cargo.toml`) si
controlla attraverso il suo lockfile. osv-scanner interroga OSV in rete: senza rete, senza strumento o
con un'uscita che non si legge l'esito non è mai `pass`. Lo stesso vale se una versione non è scritta
per intero o se `osv-scanner.toml` esclude delle vulnerabilità."""

import json
import os
import posixpath
from pathlib import Path

from avt import checks, deps, inputs, lockverify, pkgtools, versions
from avt.errors import AvtError
from avt.result import Detail, Status
from avt.text import cap_details, clip

TIMEOUT_S = 300.0
_MAX_IDS = 20
# tabelle di `osv-scanner.toml` e chiavi conosciute delle loro voci
_OSV_KEYS = {
    "ignoredvulns": {"id", "ignoreuntil", "effectiveuntil", "reason"},
    "packageoverrides": {"name", "nameisregex", "version", "ecosystem", "group", "ignore", "vulnerability",
                         "license", "effectiveuntil", "reason"}}
# file che osv-scanner legge -> nome con cui riconosce il formato
_FORMATS = {name: name for name in (
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "uv.lock", "poetry.lock",
    "pdm.lock", "Pipfile.lock", "Cargo.lock", "go.mod", "pom.xml", "packages.lock.json",
    "gradle.lockfile")}
_FORMATS["npm-shrinkwrap.json"] = "package-lock.json"
_ECOSYSTEMS = {"npm": "npm", "pypi": "python", "crates.io": "cargo", "go": "go"}


def _format(file: str) -> str | None:
    if deps._is_requirements(file):
        return "requirements.txt"
    return _FORMATS.get(posixpath.basename(file))


def _argument(file: str) -> str:
    """`--lockfile=[formato:]percorso`; i due punti iniziali valgono per un percorso che ne contiene."""
    kind = _format(file)
    if kind != posixpath.basename(file):
        return f"--lockfile={kind}:{file}"
    return f"--lockfile={':' if ':' in file else ''}{file}"


def sources(root: Path, file: str) -> tuple[list[str], Detail | None]:
    """I file da dare a osv-scanner per `file` (relativo alla radice), o perché non ce ne sono."""
    if posixpath.basename(file) == "go.sum":
        file = posixpath.join(posixpath.dirname(file), "go.mod")
    if _format(file) == "requirements.txt" and (problem := _unpinned(root, file)):
        return [], problem
    if _format(file):
        return [file], None
    locks: set[str] = set()
    known = False
    for eco in deps.scan(root)[0]:
        if file in eco.manifests:
            known = known or eco.supported or any(_format(f) for f in eco.lockfiles)
            locks.update(f for f in eco.lockfiles if _format(f))
    if locks:
        return sorted(locks), None
    if known:
        return [], Detail("NO_PACKAGE_SOURCES", "warning", "Il manifest non ha un lockfile: le "
                          "versioni installate non si conoscono, controllo non eseguito", clip(file))
    return [], Detail("ECOSYSTEM_UNSUPPORTED", "warning",
                      "Formato non gestito: vulnerabilità non controllate", clip(file))


def _unpinned(root: Path, file: str) -> Detail | None:
    """Una voce senza `==`, in `file` o in un file che include: osv-scanner la controllerebbe come
    versione 0 e non troverebbe nulla. Lo stesso per un include remoto o una voce senza nome."""
    manifest = next((deps.read(root, eco) for eco in deps.scan(root)[0] if file in eco.manifests), None)
    if manifest is None:
        return Detail("NO_PACKAGE_SOURCES", "warning", "File fuori dalle cartelle del progetto lette: "
                      "vulnerabilità non controllate", clip(file))
    reached = _included(root, file)
    shown = {deps._show(f) for f in reached}
    loose = [clip(d.name) for d in manifest.declared if d.file in reached and d.source != "path"
             and (d.source != "registry" or not versions.is_exact("python", d.spec))]
    loose += [f"{p.message} ({p.where})" for p in manifest.problems
              if (p.where in shown or (p.where or "").rpartition(":")[0] in shown)
              and (p.severity == "error" or p.severity == "warning"
                   and p.code in ("FILE_SKIPPED", "DEPENDENCY_UNNAMED"))]
    if not loose:
        return None
    return Detail("NO_PACKAGE_SOURCES", "warning", f"{len(loose)} voci senza versione esatta o non "
                  f"leggibili ({clip(', '.join(loose[:5]))}): vulnerabilità non controllabili", clip(file))


def _included(root: Path, file: str) -> set[str]:
    """`file` e i file che include con `-r` o `-c`, qualunque nome abbiano, come li legge `deps`."""
    reached, pending = set(), [file]
    while pending:
        file = pending.pop()
        if file in reached:
            continue
        reached.add(file)
        try:
            text = pkgtools._text(root, file) or ""
        except AvtError:
            continue  # il problema è già tra quelli del manifest
        for _, line in deps._logical_lines(text):
            option = deps._INCLUDE.match(line)
            if option and (option[1] or option[2])[0] != "e":
                target = line[option.end():].strip().strip("'\"")
                pending.append(posixpath.normpath(posixpath.join(posixpath.dirname(file), target)))
    return reached


def _lower(table) -> dict | None:
    """`table` con le chiavi minuscole: osv-scanner non distingue le maiuscole. `None` se non è una
    tabella o se due chiavi diventano uguali: non si sa quale vale."""
    if not isinstance(table, dict):
        return None
    out = {k.lower(): _lower(v) if isinstance(v, dict) else v for k, v in table.items()}
    return out if len(out) == len(table) and None not in out.values() else None


def _exceptions(root: Path, file: str) -> tuple[Detail | None, list[dict]]:
    """Le vulnerabilità che l'`osv-scanner.toml` accanto a `file` toglie dal risultato."""
    path = posixpath.join(posixpath.dirname(file), "osv-scanner.toml")
    if not os.path.lexists(Path(root) / path):
        return None, []
    data = _lower(pkgtools._toml(Path(root), path))
    found, readable = [], data is not None
    for key, known in _OSV_KEYS.items() if readable else ():
        entries = data.pop(key, [])
        entries = [_lower(e) for e in entries] if isinstance(entries, list) else [None]
        readable = readable and None not in entries
        for entry in entries if readable else ():
            unknown = [k for k in entry if k not in known]
            if key == "packageoverrides":
                license_ = entry.get("license")
                unknown += [f"license.{k}" for k in license_ if k not in ("ignore", "override")] \
                    if isinstance(license_, dict) else []
                if not entry.get("ignore") and "vulnerability" not in entry and not unknown:
                    continue  # cambia solo la licenza
            name = entry.get("id") or entry.get("name") or "ogni pacchetto"
            reason = str(entry.get("reason") or "")
            if unknown:
                reason = f"chiavi non riconosciute: {', '.join(unknown)}; {reason}".removesuffix("; ")
            found.append({"id": clip(str(name)), "reason": clip(reason)})
    if readable:
        data.pop("scangomodversion", None)  # aggiunge un controllo, non ne toglie
        if data.pop("goversionoverride", None):
            found.append({"id": "GoVersionOverride", "reason": "cambia la versione di Go controllata"})
        found += [{"id": clip(k), "reason": "chiave non riconosciuta"} for k in data]
    if readable and not found:
        return None, []
    shown = "; ".join(f"{e['id']} ({e['reason'] or 'senza motivo'})" for e in found[:20])
    message = (f"{len(found)} eccezioni tolgono delle vulnerabilità dal controllo: {shown}" if readable
               else "osv-scanner.toml non si legge: può escludere delle vulnerabilità")
    return Detail("ADVISORY_EXCEPTIONS", "warning", message, clip(path)), found


def check(root: Path, manifest: str) -> tuple[Status, list[Detail], dict]:
    """`advisories.py --manifest F`."""
    base, path = inputs.resolve(Path(root), manifest, kind="file", label="--manifest",
                                missing_code="INPUT_NOT_FOUND")
    files, problem = sources(base, path.relative_to(base).as_posix())
    if problem is not None:
        return Status.NOT_RUN, [problem], {"sources": [], "vulnerable": [], "exceptions": []}
    return scan(base, files)


def scan(root: Path, files: list[str]) -> tuple[Status, list[Detail], dict]:
    """Controlla uno o più lockfile, uno per volta: l'esito dice da quale file viene."""
    project = lockverify.project_config(root)
    details: list[Detail] = []
    vulnerable: list[dict] = []
    exceptions: list[dict] = []
    for file in files:
        run = pkgtools.execute(["osv-scanner", "--format", "json", _argument(file)], root, ".",
                               project, TIMEOUT_S)
        own, found = _judge(run, file)
        details += own
        vulnerable += found
        detail, listed = _exceptions(root, file)
        details += [detail] if detail else []
        exceptions += listed
    return pkgtools.verdict(details), cap_details(details), {
        "sources": [clip(f) for f in files], "vulnerable": vulnerable[:1000],
        "exceptions": exceptions[:1000]}


def _judge(run, file: str) -> tuple[list[Detail], list[dict]]:
    where = clip(file)
    entry = checks.exit_entry(checks.EXIT_CODES["osv-scanner"], run)
    if entry is not None and entry[1] == "NO_PACKAGE_SOURCES":
        return [Detail("NO_PACKAGE_SOURCES", "warning",
                       "osv-scanner non ha trovato pacchetti da controllare", where)], []
    detail = pkgtools.broken(run, "osv-scanner", where, TIMEOUT_S)
    if detail is not None:
        return [detail], []

    def failed(reason: str) -> tuple[list[Detail], list[dict]]:
        return [Detail("TOOL_ERROR", "error", f"osv-scanner: {reason} (uscita {run.returncode}): "
                       f"{pkgtools.tail(run)}", where)], []

    if entry is not None and entry[1] == "TOOL_ERROR":
        return failed("errore dello strumento")
    if run.truncated:
        if run.returncode == 1:
            return [Detail("VULNERABLE", "error", "Vulnerabilità trovate, ma l'elenco supera il tetto "
                           "di lettura: esegui osv-scanner a mano", where)], []
        return failed("uscita troppo lunga")
    try:
        found = _vulnerable(json.loads(run.stdout), file)
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
        return failed("uscita non riconosciuta")
    if not found and run.returncode:
        return failed("nessuna vulnerabilità nell'elenco ma uscita diversa da 0")
    return [Detail("VULNERABLE", "error",
                   f"{clip(v['package'])} {clip(v['version'])}: {', '.join(v['ids'])}"
                   + (f", gravità {v['severity']}" if v["severity"] else "")
                   + (f", corretta in {', '.join(v['fixed'])}" if v["fixed"]
                      else ", nessuna versione corretta nota"), where) for v in found], found


def _vulnerable(data, file: str) -> list[dict]:
    """Un gruppo di avvisi per voce; solleva se la forma non è quella di osv-scanner."""
    results = data["results"]
    if results is None:
        return []
    found = []
    for result in results:
        for item in result["packages"]:
            package = item["package"]
            name, version = str(package["name"]), str(package.get("version", ""))
            ecosystem = str(package.get("ecosystem", ""))
            by_id = {str(v["id"]): v for v in item.get("vulnerabilities") or []}
            groups = item.get("groups") or [{"ids": [i]} for i in by_id]
            for group in groups:
                ids = [str(i) for i in group["ids"]]
                aliases = {a for i in ids for a in (by_id.get(i) or {}).get("aliases") or []}
                names = sorted({clip(str(i), 60) for i in (
                    *ids, *(group.get("aliases") or []), *aliases)})
                found.append({
                    "package": clip(name), "version": clip(version), "ecosystem": clip(ecosystem),
                    "ids": names[:_MAX_IDS], "severity": clip(str(group.get("max_severity") or ""), 20),
                    "fixed": _fixed([by_id[i] for i in ids if i in by_id], name, version, ecosystem),
                    "source": clip(file)})
    return found


def _fixed(vulnerabilities: list[dict], name: str, version: str, ecosystem: str) -> list[str]:
    """Le versioni corrette più recenti di `version`, dalla più vicina. Se un avviso del gruppo non ne
    ha, le altre restano utili: la scelta si ricontrolla con una nuova scansione."""
    eco = _ECOSYSTEMS.get(ecosystem.lower(), "npm")
    current = versions.parse(eco, version)
    found: dict[str, tuple] = {}
    for vulnerability in vulnerabilities:
        for affected in vulnerability.get("affected") or []:
            if str((affected.get("package") or {}).get("name", "")).lower() != name.lower():
                continue
            for item in affected.get("ranges") or []:
                for event in item.get("events") or [] if item.get("type") != "GIT" else []:
                    fixed = event.get("fixed")
                    # Go: OSV scrive le versioni senza `v`
                    key = versions.parse(eco, fixed) if isinstance(fixed, str) else None
                    if key is not None and (current is None or key > current):
                        found[fixed] = key
    return sorted(found, key=found.__getitem__)[:_MAX_IDS]
