"""`deps-update.py`: proposte di aggiornamento e loro applicazione su un ramo nuovo (M4).

`propose` legge il progetto, chiede le versioni al gestore di pacchetti e scrive soltanto un file per
gruppo in `.team-memory/stato/dipendenze/`. `apply` lavora in un **git worktree temporaneo** con il ramo
nuovo: l'albero, l'indice e il ramo dell'utente non si toccano mai, quindi un guasto a metà non ha
niente da ripristinare. Se tutto riesce il ramo resta, con un solo commit di manifest e lockfile;
altrimenti si tolgono worktree e ramo. Mai push, mai `reset`, `clean`, `checkout` o `stash`.

Come si lanciano i gestori senza codice di terzi: `avt.pkgtools`. I test del progetto eseguono invece le
versioni nuove: è il loro scopo."""

import contextlib
import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from avt import (advisories, approvals, checks, checks_wave, clock, config, depcheck, deps, inputs,
                 locking, lockverify, pkgtools, tools, versions)
from avt.deps import Declared, Ecosystem, Manifest
from avt.errors import AvtError
from avt.paths import area_path
from avt.result import Detail, Status
from avt.text import cap_details, clip

KINDS = (*versions.KINDS, "security")
SCHEMA_VERSION = 1
GIT_TIMEOUT_S = 300.0
MAX_UPDATES = 500
_WORKERS = 6  # richieste contemporanee al registro
_MANAGED = ("npm", "python", "cargo", "go")
_NAMES = {
    "npm": re.compile(r"(?:@[A-Za-z0-9~_][\w.~-]{0,200}/)?[A-Za-z0-9~_][\w.~-]{0,200}", re.A),
    "python": re.compile(r"[a-z0-9](?:[a-z0-9-]{0,200}[a-z0-9])?"),
    "cargo": re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,200}"),
    "go": re.compile(r"[A-Za-z0-9][A-Za-z0-9._~-]{0,200}(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,200}){0,20}"),
}
_VERSION = re.compile(r"v?[0-9][0-9A-Za-z.+-]{0,100}")
_NPM_STYLE = re.compile(r"([~^]?)=?v?[0-9]+(?:\.[0-9]+){0,2}(?:-[0-9A-Za-z.-]+)?")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
_IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "rebase-merge",
                "rebase-apply")
_UV_UPDATE = re.compile(r"^\s*Updat(?:e|ed|ing)\s+(\S+)\s+v(\S+)\s+->\s+v(\S+)", re.M)
_UV_LATEST = re.compile(r"([A-Za-z0-9][\w.-]*)(?:\[[^\]\n]*\])?\s+v(\S+).{0,200}?\(latest: v([^)\s]+)\)")
_CARGO = re.compile(r"^\s*(Updating|Unchanged)\s+(\S+)\s+v(\S+)(?:\s+->\s+v([^\s(]+))?"
                    r"(?:.{0,200}?\((?:available|latest): v([^)\s,]+))?", re.M)


# ---------------------------------------------------------------- dipendenze dirette
def _unsupported(message: str, where: str) -> Detail:
    return Detail("UPDATE_UNSUPPORTED", "warning", message, where)


def _lock_kind(eco: Ecosystem) -> str | None:
    """Il gestore che sa aggiornare il lockfile di `eco`, `None` se non c'è."""
    names = {posixpath.basename(f) for f in eco.lockfiles}
    for tool, files in (("npm", {"package-lock.json", "npm-shrinkwrap.json"}), ("uv", {"uv.lock"}),
                        ("cargo", {"Cargo.lock"}), ("go", {"go.sum"})):
        if names & files:
            return tool
    return None


def _refusal(root: Path, eco: Ecosystem) -> Detail | None:
    """Perché `eco` non si aggiorna con questo script."""
    where = clip((eco.manifests or eco.lockfiles)[0])
    tool = _lock_kind(eco)
    if tool is None or not eco.manifests:
        return _unsupported(f"{depcheck.label(eco)}: serve il lockfile di npm, uv, cargo o go; "
                            "aggiorna a mano seguendo la guida del gestore", where)
    return _unsafe(root, eco, tool)


def _unsafe(root: Path, eco: Ecosystem, tool: str) -> Detail | None:
    reason = pkgtools.refusal(root, eco, tool)
    return Detail("UNSAFE_COMMAND", "warning", f"{tool} non si lancia: {reason}",
                  clip(eco.manifests[0])) if reason else None


def _npm_installed(root: Path, eco: Ecosystem) -> dict[str, dict] | None:
    """La mappa `packages` del lockfile, `None` con il formato 1, che npm riscriverebbe per intero."""
    lock = lockverify._npm_lock(eco)
    try:
        data = json.loads(inputs.read_text(root, lock, label=clip(lock),
                                           missing_code="INPUT_NOT_FOUND")[1])
    except (AvtError, ValueError, RecursionError):
        return None
    packages = data.get("packages") if isinstance(data, dict) else None
    return packages if isinstance(packages, dict) else None


def _resolved(eco: Ecosystem, d: Declared, locked: dict, packages: dict | None) -> list[str]:
    """Le versioni installate per questa dichiarazione: una sola, se si può dire quale. Per npm è quella
    che Node trova partendo dalla cartella del manifest, non una copia annidata sotto altri pacchetti."""
    if eco.name == "go":
        return [d.spec]  # go.sum elenca anche versioni non in uso
    if eco.name != "npm":
        return [v for v in locked.get(d.name, ()) if versions.satisfies(eco.name, v, d.spec) is not False]
    folder = posixpath.relpath(posixpath.dirname(d.file) or ".", eco.directory)
    for place in pkgtools._above(folder):
        entry = (packages or {}).get(posixpath.join(place, "node_modules", d.name))
        if isinstance(entry, dict):
            return [str(entry.get("version", ""))]
    return []


def _direct(root: Path, eco: Ecosystem, manifest: Manifest) -> tuple[dict[str, str], dict[str, Detail]]:
    """({nome: versione installata} delle dipendenze dirette aggiornabili, {nome: perché no} delle
    altre). La versione è quella diretta: da lì si misura la distanza di un aggiornamento."""
    locked = manifest.versions()
    packages = _npm_installed(root, eco) if eco.name == "npm" else None
    out: dict[str, str] = {}
    left: dict[str, Detail] = {}
    for d in manifest.declared:
        if d.indirect or d.source == "path" or d.group == "peerDependencies" or d.name in left:
            continue
        where = depcheck._where(d)
        found = [v for v in _resolved(eco, d, locked, packages)
                 if versions.parse(eco.name, v) is not None]
        reason = None
        if d.source != "registry":
            reason = "la sorgente non è il registro dei pacchetti"
        elif not _NAMES[eco.name].fullmatch(d.name) or (eco.name == "npm" and d.key != d.name):
            reason = "è un alias o ha un nome non gestito"
        elif eco.name == "npm" and not _NPM_STYLE.fullmatch(d.spec.strip()):
            reason = f"la specifica {clip(d.spec) or 'vuota'} si riscriverebbe diversa"
        elif not found:
            reason = "la versione bloccata non si trova: esegui prima deps-check"
        elif len(found) > 1 or out.get(d.name, found[0]) != found[0]:
            reason = "è installata in più versioni: non si può dire quale aggiornare"
        if reason:
            out.pop(d.name, None)
            left[d.name] = _unsupported(f"{clip(d.name)}: {reason}", where)
        else:
            out[d.name] = found[0]
    return out, left


# ---------------------------------------------------------------- versioni disponibili
def _failed(run: tools.ToolRun, tool: str, what: str, where: str) -> Detail | None:
    """Il problema di un comando che doveva riuscire, `None` se è riuscito."""
    detail = pkgtools.broken(run, tool, where)
    if detail is not None or run.returncode == 0:
        return detail
    if tool == "uv" and pkgtools.needs_build(run):
        return Detail("UNSAFE_COMMAND", "warning", "uv dovrebbe compilare un sorgente", where)
    return Detail("TOOL_ERROR", "error", f"{tool} {what}: uscita {run.returncode}: "
                  f"{pkgtools.tail(run)}", where)


def _available(root: Path, eco: Ecosystem, direct: dict[str, str], project: dict
               ) -> tuple[dict[str, list[str]], list[Detail]]:
    """Versioni più recenti pubblicate per ogni dipendenza diretta."""
    tool = _lock_kind(eco)
    where = clip(eco.manifests[0])

    def execute(*argv: str) -> tools.ToolRun:
        return pkgtools.execute([tool, *argv], root, eco.directory, project)

    if tool == "npm":
        return _npm_available(execute, list(direct), where)
    found: dict[str, list[str]] = {name: [] for name in direct}
    if tool == "uv":
        run = execute("lock", "--upgrade", "--dry-run", "--no-build", "--no-python-downloads")
        if problem := _failed(run, tool, "lock", where):
            return {}, [problem]
        tree = execute("tree", "--outdated", "--depth", "1", "--frozen", "--no-python-downloads")
        problem = _failed(tree, tool, "tree", where)
        rows = [(n, new) for n, _, new in _UV_UPDATE.findall(pkgtools.text_of(run))]
        rows += [(n, new) for n, _, new in _UV_LATEST.findall(tree.stdout)] if not problem else []
        for name, new in rows:
            found.get(deps.normalize(name), []).append(new)
        return found, [problem] if problem else []
    if tool == "cargo":
        run = execute("update", "--dry-run", "--verbose")
        if problem := _failed(run, tool, "update", where):
            return {}, [problem]
        for _, name, _, new, latest in _CARGO.findall(pkgtools.text_of(run)):
            found.get(name, []).extend(v for v in (new, latest) if v)
        return found, []
    run = execute("list", "-mod=readonly", "-m", "-u", "-json", "all")
    if problem := _failed(run, tool, "list", where):
        return {}, [problem]
    decoder, text, at = json.JSONDecoder(), run.stdout, 0
    try:
        while text[at:at + 1000].strip():
            while text[at].isspace():
                at += 1
            module, at = decoder.raw_decode(text, at)
            update = module.get("Update") or {}
            if update.get("Version"):
                found.get(str(module.get("Path")), []).append(str(update["Version"]))
    except (ValueError, AttributeError, RecursionError):
        return {}, [Detail("TOOL_ERROR", "error", "go list: uscita non riconosciuta", where)]
    return found, []


def _npm_available(execute, names: list[str], where: str) -> tuple[dict[str, list[str]], list[Detail]]:
    """`npm view` per ogni pacchetto: `npm outdated` senza `node_modules` ne tralascia alcuni."""
    def view(name: str):
        run = execute("view", name, "versions", "dist-tags.latest", "--json")
        if problem := _failed(run, "npm", f"view {name}", where):
            return problem
        try:
            data = json.loads(run.stdout)
            listed, latest = data["versions"], versions.parse("npm", data["dist-tags.latest"])
            listed = [listed] if isinstance(listed, str) else listed
            # oltre `latest` ci sono versioni che chi pubblica non consiglia ancora
            return [v for v in listed if (key := versions.parse("npm", v)) is not None
                    and latest is not None and key <= latest]
        except (ValueError, KeyError, TypeError, RecursionError):
            return Detail("TOOL_ERROR", "error", f"npm view {name}: uscita non riconosciuta", where)

    if not names:
        return {}, []
    first = view(names[0])  # senza npm o senza rete basta una prova
    if isinstance(first, Detail) and first.code in ("TOOL_NOT_INSTALLED", "REGISTRY_UNREACHABLE",
                                                    "TOOL_TIMEOUT"):
        return {}, [first]
    with ThreadPoolExecutor(_WORKERS) as pool:
        answers = [first, *pool.map(view, names[1:])]
    return ({n: a for n, a in zip(names, answers) if not isinstance(a, Detail)},
            [a for a in answers if isinstance(a, Detail)])


# ---------------------------------------------------------------- propose
def propose(root: Path, kind: str | None) -> tuple[Status, list[Detail], dict]:
    root = Path(root)
    project = lockverify.project_config(root)
    found, details = depcheck.load(root)
    proposals: list[dict] = []
    for eco, manifest in found:
        details += manifest.problems
        if not eco.supported:
            continue
        refusal = _refusal(root, eco)
        if refusal is not None:
            details.append(refusal)
            continue
        make = _security if kind == "security" else _newer
        groups, own = make(root, eco, manifest, project, kind)
        details += own
        proposals += [_save(root, eco, name, updates) for name, updates in groups if updates]
    return pkgtools.verdict(details), cap_details(details), {"proposals": proposals}


def _update(eco: Ecosystem, name: str, old: str, new: str, ids: list[str] = ()) -> dict | None:
    kind = versions.step(eco.name, old, new)
    if kind is None or not _VERSION.fullmatch(new) or not _VERSION.fullmatch(old):
        return None
    update = {"name": name, "from": old, "to": new, "kind": kind, "ids": list(ids)}
    if kind == "major":
        update["approval_line"] = approval_line(eco.name, eco.directory, name, old, new)
    return update


def approval_line(ecosystem: str, directory: str, name: str, old: str, new: str) -> str:
    """La riga che la domanda dell'approvazione deve contenere, da sola e identica; con la cartella, se
    non è la radice."""
    return f"{ecosystem}: {name} {old} -> {new}" + ("" if directory == "." else f" ({directory})")


def _newer(root: Path, eco: Ecosystem, manifest: Manifest, project: dict, kind: str | None):
    """Gruppi di aggiornamento: patch insieme, minor insieme, ogni major da solo. Senza `kind` una
    dipendenza compare con la versione compatibile più recente e, a parte, con la major."""
    direct, left = _direct(root, eco, manifest)
    details = list(left.values())
    available, problems = _available(root, eco, direct, project)
    grouped: dict[str, list[dict]] = {"patch": [], "minor": []}
    majors: list[tuple[str, list[dict]]] = []
    for name in sorted(available):
        best: dict[str, dict] = {}
        for version in available[name]:
            update = _update(eco, name, direct[name], version)
            if update is None or versions.is_prerelease(eco.name, version):
                continue
            known = best.get(update["kind"])
            if known is None or versions.parse(eco.name, version) > versions.parse(
                    eco.name, known["to"]):
                best[update["kind"]] = update
        if kind is None and "minor" in best:
            best.pop("patch", None)
        for step, update in best.items():
            if kind not in (None, step):
                continue
            if step == "major":
                majors.append((step, [update]))
            else:
                grouped[step].append(update)
    return [*grouped.items(), *majors], details + problems


def _security(root: Path, eco: Ecosystem, manifest: Manifest, project: dict, kind: str | None):
    """Le versioni corrette più vicine per i pacchetti vulnerabili. Di un pacchetto diretto si aggiorna
    solo la versione diretta e di uno indiretto solo la copia unica: le altre dipendono da chi le porta."""
    direct, left = _direct(root, eco, manifest)
    locked = manifest.versions()
    files = [f for f in eco.lockfiles if advisories._format(f)] or [
        f for f in eco.manifests if advisories._format(f)]
    _, details, extra = advisories.scan(root, files)
    vulnerable = extra["vulnerable"]
    if vulnerable:
        details = [d for d in details if d.code != "VULNERABLE"]
    where = clip(files[0]) if files else None
    wanted: dict[tuple[str, str], tuple[str, set[str]]] = {}
    for item in vulnerable:
        name = deps.normalize(item["package"]) if eco.name == "python" else item["package"]
        old = item["version"]
        if eco.name == "go" and not old.startswith("v"):
            old = "v" + old
        fixed = [f"v{f}" if eco.name == "go" and not f.startswith("v") else f for f in item["fixed"]]
        fixed = [f for f in fixed if _update(eco, name, old, f)]
        reason = None
        if eco.name == "go" and name in ("stdlib", "toolchain"):
            newer = ", ".join(item["fixed"]) or "nessuna versione corretta nota"
            reason = f"è Go stesso: aggiorna la direttiva go di go.mod ({newer})"
        elif not fixed or not _NAMES[eco.name].fullmatch(name):
            reason = "nessuna versione corretta nota"
        elif name in left:
            reason = f"corretta in {fixed[0]}, da aggiornare a mano"
        elif direct.get(name, old) != old:
            reason = (f"copia annidata (la diretta è {direct[name]}), corretta in {fixed[0]}: aggiorna il "
                      "pacchetto che la porta")
        elif name not in direct and locked.get(name) != [old]:
            reason = f"è in più copie, corretta in {fixed[0]}: aggiorna il pacchetto che la porta"
        if reason:
            details.append(Detail("VULNERABLE", "error", f"{clip(name)} {clip(old)}: "
                                  f"{', '.join(item['ids'])}, {reason}", where))
            continue
        best, ids = wanted.get((name, old), (fixed[0], set()))
        # la più alta tra le prime versioni corrette: chiude tutti gli avvisi del pacchetto
        best = max(best, fixed[0], key=lambda v: versions.parse(eco.name, v))
        wanted[name, old] = best, ids | set(item["ids"])
    grouped, majors = [], []
    for (name, old), (new, ids) in sorted(wanted.items()):
        update = _update(eco, name, old, new, sorted(ids))
        if update["kind"] == "major":
            majors.append(("security", [update]))
        else:
            grouped.append(update)
    return [("security", grouped), *majors], details


def _save(root: Path, eco: Ecosystem, kind: str, updates: list[dict]) -> dict:
    """Scrive la proposta; lo stesso contenuto ha lo stesso nome, quindi non si ripete."""
    data = {"schema_version": SCHEMA_VERSION, "ecosystem": eco.name, "directory": eco.directory,
            "kind": kind, "updates": updates[:MAX_UPDATES]}
    text = json.dumps(data, ensure_ascii=False, sort_keys=True)
    name = f"{eco.name}-{kind}-{hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]}.json"
    path = area_path(root, "stato", create=True) / "dipendenze" / name
    stamped = {**data, "created": clock.iso(clock.now())}
    locking.create_exclusive(path, json.dumps(stamped, ensure_ascii=False, indent=2) + "\n")
    return {"file": path.relative_to(root).as_posix(), **data}


# ---------------------------------------------------------------- apply
class _Stop(Exception):
    """L'applicazione si ferma con questo esito; chi la riceve ha già annullato tutto."""

    def __init__(self, status: Status, details: list[Detail]) -> None:
        super().__init__(details[0].code)
        self.status = status
        self.details = details


def _stop(code: str, message: str, where: str | None = None) -> _Stop:
    return _Stop(Status.FAIL, [Detail(code, "error", message, where)])


def _halt(detail: Detail) -> _Stop:
    return _Stop(pkgtools.verdict([detail]), [detail])


def load_proposal(root: Path, file: str) -> dict:
    """La proposta, convalidata campo per campo: finisce in argomenti di comandi."""
    path, text = inputs.read_text(root, file, label="--proposal", missing_code="INPUT_NOT_FOUND")

    def bad(reason: str) -> AvtError:
        return AvtError("INPUT_INVALID", f"{clip(file)}: {reason}", "fail")

    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise bad("non è JSON valido") from None
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise bad("non è una proposta di deps-update")
    eco, directory, updates = data.get("ecosystem"), data.get("directory"), data.get("updates")
    if eco not in _MANAGED:
        raise bad("ecosistema non gestito")
    if (not isinstance(directory, str) or posixpath.isabs(directory) or "\\" in directory
            or ":" in directory or posixpath.normpath(directory) != directory
            or directory.split("/")[0] == ".."):
        raise bad("cartella non valida")
    if not isinstance(updates, list) or not 0 < len(updates) <= MAX_UPDATES:
        raise bad(f"servono da 1 a {MAX_UPDATES} aggiornamenti")
    seen: set[str] = set()
    for update in updates:
        fields = [update.get(k) for k in ("name", "from", "to")] if isinstance(update, dict) else []
        if len(fields) != 3 or not all(isinstance(f, str) for f in fields):
            raise bad("ogni aggiornamento ha name, from e to")
        name, old, new = fields
        if (not _NAMES[eco].fullmatch(name) or not _VERSION.fullmatch(old)
                or not _VERSION.fullmatch(new) or versions.step(eco, old, new) is None):
            raise bad(f"aggiornamento non valido: {clip(name)} {clip(old)} -> {clip(new)}")
        if name in seen:
            raise bad(f"{clip(name)} compare due volte")
        seen.add(name)
    return data


def _check_majors(root: Path, proposal: dict, base: dict[str, str], approval: str | None) -> None:
    """Ogni major vuole un'approvazione la cui domanda contiene la sua riga, da sola e identica. La
    distanza si misura dalla versione installata (`base`): ciò che la proposta dice di sé non conta."""
    eco = proposal["ecosystem"]
    lines = [approval_line(eco, proposal["directory"], u["name"], base[u["name"]], u["to"])
             for u in proposal["updates"]
             if versions.step(eco, base[u["name"]], u["to"]) not in ("patch", "minor")]
    if not lines:
        return
    wanted = "; ".join(f"`{line}`" for line in lines[:5])
    if approval is None:
        raise _stop("MAJOR_NEEDS_APPROVAL", "Aggiornamento major senza --approval. Servono le "
                    "opzioni `approve` e `reject` e una domanda che contenga, su una riga propria: "
                    f"{clip(wanted, 1000)}")
    approvals.require_approved(root, approval, answer="approve", kinds=approvals.DECISIONS)
    question = str(approvals._read(approvals._path(root, approval))[0].get("question") or "")
    approved = {line.strip() for line in question.splitlines()}
    if not approved.issuperset(lines):
        raise _stop("MAJOR_NEEDS_APPROVAL", f"La domanda di {approval} non contiene, su una riga propria: "
                    f"{clip(wanted, 1000)}")


@contextlib.contextmanager
def _environment(changes: dict[str, str | None]):
    """Variabili d'ambiente cambiate (o tolte, con `None`) e poi rimesse."""
    before = {name: os.environ.get(name) for name in changes}

    def put(values: dict) -> None:
        for name, value in values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    put(changes)
    try:
        yield
    finally:
        put(before)


def apply(root: Path, file: str, branch: str, approval: str | None = None
          ) -> tuple[Status, list[Detail], dict]:
    root = Path(root).resolve()
    extra = {"proposal": clip(file), "branch": clip(branch), "commit": None}
    # GIT_DIR e simili porterebbero git su un altro repository
    hidden: dict[str, str | None] = {n: None for n in os.environ if n.upper().startswith("GIT_")}
    with _environment({**hidden, **pkgtools.moved_variables(), "GIT_TERMINAL_PROMPT": "0"}):
        try:
            proposal = load_proposal(root, file)
            project = config.load_project(root)
            tests = _tests(project)
            _check_majors(root, proposal, _check_current(root, proposal), approval)
            work = _Worktree(root, branch, project)
            details, extra["commit"] = work.run(proposal, tests)
        except _Stop as stop:
            return stop.status, cap_details(stop.details), extra
    return Status.PASS, details, extra


def _tests(project: dict) -> list:
    """Le voci di `checks.level3` che sono test: pytest, vitest e i comandi del progetto."""
    section = project.get("checks") or {}
    if not isinstance(section, dict):
        raise AvtError("CONFIG_INVALID", "checks deve essere una mappa.")
    entries = section.get("level3")
    specs = checks.entry_specs(entries, "checks.level3", tuple(checks_wave.LEVEL3_TOOLS), "{files}", 3,
                               unique=True)
    found = [entry for entry, (name, command) in zip(entries or [], specs)
             if command is not None or name in ("pytest", "vitest")]
    if not found:
        raise _Stop(Status.NOT_RUN, [Detail(
            "NO_CHECKS_CONFIGURED", "warning", "Nessun test in checks.level3: senza una verifica "
            "l'aggiornamento non si applica")])
    return found


def _find(root: Path, proposal: dict) -> tuple[Ecosystem, Manifest] | None:
    for eco in deps.scan(root)[0]:
        if (eco.name, eco.directory) == (proposal["ecosystem"], proposal["directory"]):
            return eco, deps.read(root, eco)
    return None


def _check_current(root: Path, proposal: dict) -> dict[str, str]:
    """{nome: versione installata} da cui misurare gli aggiornamenti: la diretta, o per un pacchetto
    indiretto l'unica copia. `from` deve essere quella."""
    found = _find(root, proposal)
    if found is None:
        raise _stop("PROPOSAL_STALE", "Il manifest della proposta non c'è più: ripeti propose")
    eco, manifest = found
    if (refusal := _refusal(root, eco)) is not None:
        raise _halt(refusal)
    if manifest.problems:
        raise _Stop(pkgtools.verdict(manifest.problems), manifest.problems)
    locked = manifest.versions()
    direct, left = _direct(root, eco, manifest)
    base = {}
    for update in proposal["updates"]:
        name = update["name"]
        if name in left:
            raise _halt(left[name])
        have = [direct[name]] if name in direct else locked.get(name, [])
        if have != [update["from"]]:
            raise _stop("PROPOSAL_STALE", f"{clip(name)} non è alla versione {update['from']} "
                        f"({clip(', '.join(have)) or 'assente'}): ripeti propose")
        base[name] = update["from"]
    return base


class _Worktree:
    """Il ramo nuovo in una cartella temporanea: i controlli nel costruttore, il lavoro in `run`."""

    def __init__(self, root: Path, branch: str, project: dict) -> None:
        self.root = root
        self.branch = branch
        self.project = project
        self.left: list[Detail] = []
        self.top = Path(self._ask("rev-parse", "--show-toplevel"))
        self.prefix = self._ask("rev-parse", "--show-prefix")
        self.head = self._ask("rev-parse", "--verify", "HEAD^{commit}")
        self.tip = self.head
        git_dir = Path(self._ask("rev-parse", "--absolute-git-dir"))
        busy = [n for n in _IN_PROGRESS if os.path.lexists(git_dir / n)]
        if busy:
            raise _stop("GIT_OPERATION_IN_PROGRESS", f"C'è un'operazione git da concludere ({busy[0]}): "
                        "merge, rebase, cherry-pick, revert o bisect")
        self._check_branch()
        dirty = [f for f in self._changed(root)
                 if not f.startswith(f"{self.prefix}.team-memory/")]
        if dirty:
            raise _stop("TREE_NOT_CLEAN", f"{len(dirty)} file modificati o non tracciati: "
                        f"{clip(', '.join(dirty[:5]))}. Fai un commit o mettili da parte")

    # ------------------------------------------------------------ git
    def _git(self, *args: str, cwd: Path | None = None) -> tools.ToolRun:
        run = tools.run(["git", *args], cwd or self.root, GIT_TIMEOUT_S)
        if run.missing:
            raise AvtError("GIT_MISSING", "git non è installato.", "not_run")
        return run

    def _ask(self, *args: str, cwd: Path | None = None) -> str:
        run = self._git(*args, cwd=cwd)
        if run.returncode != 0 or run.truncated:
            raise AvtError("GIT_FAILED", f"git {args[0]} non riuscito (serve un repository con almeno un "
                           f"commit): {pkgtools.tail(run)}", "fail")
        return run.stdout.rstrip("\r\n")

    def _changed(self, cwd: Path) -> list[str]:
        """File modificati o non tracciati, relativi alla cima del repository."""
        parts = self._ask("--no-optional-locks", "status", "--porcelain=v1", "-z",
                          "--untracked-files=all", cwd=cwd).split("\0")
        out, at = [], 0
        while at < len(parts) and parts[at]:
            out.append(parts[at][3:])
            at += 2 if parts[at][0] in "RC" else 1
        return out

    def _check_branch(self) -> None:
        name = self.branch
        ok = (_BRANCH.fullmatch(name) is not None and name.upper() != "HEAD"
              and not name.startswith("refs/")
              and self._git("check-ref-format", "--branch", name).returncode == 0)
        if not ok:
            raise _stop("BRANCH_INVALID", f"Nome di ramo non valido: {clip(name) or '(vuoto)'}")
        lower = name.lower()
        for known in self._ask("for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads").split("\n"):
            other = known.strip().lower()  # Windows e macOS non distinguono le maiuscole
            if other and (other == lower or lower.startswith(other + "/")
                          or other.startswith(lower + "/")):
                raise _stop("BRANCH_INVALID", f"Esiste già il ramo {clip(known)}: scegli un altro nome")

    # ------------------------------------------------------------ lavoro
    def run(self, proposal: dict, tests: list) -> tuple[list[Detail], str]:
        temp = pkgtools.private_temp(self.root, "avt-deps-")
        tree = temp / "w"
        done = False
        created = True
        try:
            (temp / "hooks").mkdir()  # post-checkout potrebbe installare pacchetti con i loro script
            run = self._git("-c", f"core.hooksPath={temp / 'hooks'}", "worktree", "add", "-b",
                            self.branch, str(tree), self.head)
            if run.returncode != 0:
                created = "already exists" not in run.stderr
                raise _stop("GIT_FAILED", f"git worktree add non riuscito: {pkgtools.tail(run)}")
            details = self._work(tree, tree / self.prefix if self.prefix else tree, proposal, tests)
            done = True
        except _Stop as stop:
            stop.details += self._clean(temp, tree, not done and created)
            raise
        except BaseException:
            self._clean(temp, tree, created)
            raise
        return details + self._clean(temp, tree, False), self.tip

    def _work(self, tree: Path, base: Path, proposal: dict, tests: list) -> list[Detail]:
        found = _find(base, proposal)
        if found is None or not found[0].lockfiles:
            raise _stop("TREE_NOT_CLEAN", "Manifest o lockfile non sono in git: aggiungili con un commit")
        eco, manifest = found
        if (refusal := _refusal(base, eco)) is not None:
            raise _halt(refusal)
        direct = _direct(base, eco, manifest)[0]
        allowed = {self.prefix + f for f in (*eco.manifests, *eco.lockfiles)}
        for argv, folder in _commands(base, eco, manifest, proposal["updates"]):
            self._manager(argv, base, folder)
        changed = self._changed(tree)
        extra = [f for f in changed if f not in allowed]
        if extra:
            raise _stop("UPDATE_FAILED", "L'aggiornamento ha cambiato altri file: "
                        f"{clip(', '.join(extra[:5]))}")
        self._check_versions(base, proposal, direct, manifest.versions())
        self._ask("add", "--", *changed, cwd=tree)  # prima dei test, che possono scrivere dei file
        warnings = self._test(base, tests)
        names = [f"{u['name']} a {u['to']}" for u in proposal["updates"]]
        subject = names[0] if len(names) == 1 else f"{len(names)} dipendenze"
        message = f"chore(deps): aggiorna {subject}\n\n" + "\n".join(f"- {n}" for n in names[:50])
        run = self._git("commit", "-m", message, cwd=tree)
        self.tip = self._ask("rev-parse", "HEAD", cwd=tree)
        if run.returncode != 0 or self.tip == self.head:
            raise _stop("GIT_FAILED", f"git commit non riuscito: {pkgtools.tail(run)}")
        committed = self._ask("diff-tree", "-r", "-z", "--no-commit-id", "--name-only", self.head,
                              self.tip, cwd=tree).split("\0")
        if not {f for f in committed if f} <= allowed:
            raise _stop("GIT_FAILED", "Un hook ha aggiunto altri file al commit")
        return warnings

    def _manager(self, argv: list[str], base: Path, folder: str, env: dict | None = None) -> None:
        run = pkgtools.execute(argv, base, folder, self.project, env=env)
        problem = _failed(run, argv[0], argv[1], clip(folder))
        if problem is None:
            return
        if problem.code == "TOOL_ERROR" and run.returncode is not None and run.returncode > 0:
            problem = Detail("UPDATE_FAILED", "error", problem.message, problem.where)
        raise _halt(problem)

    def _check_versions(self, base: Path, proposal: dict, before: dict[str, str],
                        locked_before: dict[str, list[str]]) -> None:
        """Il lockfile nuovo contiene le versioni chieste e nessun major che non sia stato approvato."""
        found = _find(base, proposal)
        if found is None or found[1].problems:
            raise _stop("UPDATE_FAILED", "Il lockfile aggiornato non si legge")
        locked = found[1].versions()
        direct = _direct(base, *found)[0]
        eco = proposal["ecosystem"]
        approved = {u["name"]: u["to"] for u in proposal["updates"]
                    if versions.step(eco, u["from"], u["to"]) == "major"}  # vedi _check_majors
        if jumps := _jumps(eco, locked_before, locked, approved):
            raise _stop("UPDATE_FAILED", f"{len(jumps)} pacchetti cambierebbero major senza approvazione: "
                        f"{clip('; '.join(jumps[:20]), 1000)}")
        for update in proposal["updates"]:
            have = locked.get(update["name"], ())
            wanted = versions.parse(eco, update["to"])
            reached = direct.get(update["name"]) == update["to"] if update["name"] in before else any(
                (key := versions.parse(eco, v)) is not None and key >= wanted for v in have)
            # un avviso di sicurezza si chiude solo se la versione vulnerabile sparisce
            if not reached or (update.get("ids") and update["from"] in have):
                raise _stop("UPDATE_FAILED", f"{clip(update['name'])}: il lockfile ha "
                            f"{clip(', '.join(have)) or 'nessuna versione'}, serve {update['to']}")

    def _test(self, base: Path, tests: list) -> list[Detail]:
        """Installa dal lockfile senza script e lancia i test con le versioni nuove."""
        paths: list[str] = []
        sources: list[str] = []
        for eco in deps.scan(base)[0]:
            tool = _lock_kind(eco) if eco.supported else None
            if tool in ("npm", "uv") and eco.manifests and (unsafe := _unsafe(base, eco, tool)):
                raise _halt(unsafe)
            folder = base / eco.directory
            if tool == "npm" and eco.manifests:
                self._manager(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], base,
                              eco.directory)
                paths.append(str(folder / "node_modules" / ".bin"))
            elif tool == "uv" and eco.manifests:
                # un `.venv` in git non si usa: uv ne lancerebbe l'interprete
                venv = folder / ".venv"
                if os.path.lexists(venv):
                    venv = Path(tempfile.mkdtemp(prefix=".venv-", dir=folder)) / "env"
                # il progetto non si installa (sarebbe una build): si importa dalle sue cartelle
                self._manager(["uv", "sync", "--frozen", "--no-build", "--no-python-downloads",
                               "--no-install-workspace", "--all-groups", "--all-extras"], base,
                              eco.directory, {"UV_PROJECT_ENVIRONMENT": str(venv)})
                paths.append(str(venv / ("Scripts" if os.name == "nt" else "bin")))
                sources += [str(p) for p in (folder / "src", folder) if p.is_dir()]
        self._configure(base, tests)
        search = {"PATH": os.pathsep.join([*paths, os.environ.get("PATH", "")])}
        if sources:
            search["PYTHONPATH"] = os.pathsep.join(
                sources + [p for p in (os.environ.get("PYTHONPATH"),) if p])
        timeout_s = checks.timeout_from_env(os.environ, checks_wave.LEVEL3_TIMEOUT_S)
        with _environment(search):
            status, details, _ = checks_wave.run_level3(base, None, None, timeout_s)
        if status == Status.FAIL:
            raise _Stop(status, [Detail("TESTS_FAILED_AFTER_UPDATE", "error", "I test del progetto non "
                                        "passano con le versioni nuove: aggiornamento annullato"),
                                 *details])
        if status != Status.PASS:
            raise _Stop(status, details or [Detail("NO_CHECKS_CONFIGURED", "warning",
                                                   "Nessun test eseguito: aggiornamento annullato")])
        return details

    def _configure(self, base: Path, tests: list) -> None:
        """Nel worktree `project.yaml` ha solo i test: gli altri controlli non riguardano le versioni."""
        memory = base / ".team-memory"
        for path in (memory, memory / "config", memory / "config/project.yaml"):
            if os.path.lexists(path) and (tools.is_link(path) or not path.is_dir()):
                os.unlink(path)
        data = {"schema_version": 1, "checks": {"level3": tests}}
        if self.project.get("tools"):
            data["tools"] = self.project["tools"]
        (memory / "config").mkdir(parents=True, exist_ok=True)
        (memory / "config/project.yaml").write_text(yaml.safe_dump(data, allow_unicode=True),
                                                    encoding="utf-8")

    # ------------------------------------------------------------ pulizia
    def _clean(self, temp: Path, tree: Path, drop_branch: bool) -> list[Detail]:
        """Toglie la cartella temporanea, la voce del worktree e, se serve, il ramo creato qui."""
        _remove(tree)  # `rmtree` non segue collegamenti e giunzioni di node_modules
        left = []
        self._git("worktree", "remove", "--force", str(tree))
        listed = self._git("worktree", "list", "--porcelain").stdout.replace("\\", "/")
        if tree.exists() or tree.as_posix() in listed:
            left.append(f"git worktree remove --force {tree}")
        elif drop_branch:
            # si toglie solo se punta ancora al commit messo qui: il lavoro di altri resta
            ref = f"refs/heads/{self.branch}"
            self._git("update-ref", "-d", ref, self.tip)
            if self._git("rev-parse", "--verify", "--quiet", ref).returncode == 0:
                left.append(f"git branch -D {self.branch}")
        _remove(temp)
        return [Detail("CLEANUP_INCOMPLETE", "warning", f"Pulizia da completare a mano: {command}")
                for command in left]


def _jumps(eco: str, before: dict[str, list[str]], after: dict[str, list[str]],
           approved: dict[str, str]) -> list[str]:
    """I pacchetti, diretti o no, che nel lockfile nuovo hanno una versione lontana un major da tutte
    quelle di prima, o hanno perso una versione senza tenerne una vicina: chi la usava ha cambiato major."""
    def near(a: str, b: str) -> bool:
        key = versions.parse(eco, a)
        return a == b or (key is not None and key == versions.parse(eco, b)) or bool(
            {versions.step(eco, a, b), versions.step(eco, b, a)} & {"patch", "minor"})

    out = []
    for name, old in before.items():
        new = after.get(name)
        if not new:
            continue
        risen = [v for v in new if v != approved.get(name) and not any(near(v, o) for o in old)]
        lost = [o for o in old if name not in approved and not any(near(o, v) for v in new)]
        if risen or lost:
            out.append(f"{name} {', '.join(old)} -> {', '.join(new)}")
    return out


def _remove(path: Path) -> None:
    def retry(function, name, _):
        try:
            os.chmod(name, stat.S_IWRITE)
            function(name)
        except OSError:
            pass  # si riprova con git; ciò che resta si segnala

    if path.exists():
        shutil.rmtree(path, **{"onexc" if sys.version_info >= (3, 12) else "onerror": retry})


# ---------------------------------------------------------------- comandi dei gestori
def _commands(base: Path, eco: Ecosystem, manifest: Manifest, updates: list[dict]
              ) -> list[tuple[list[str], str]]:
    """(comando, cartella) che portano manifest e lockfile alle versioni chieste."""
    declared: dict[str, list[Declared]] = {}
    for d in manifest.declared:
        if not d.indirect and d.group != "peerDependencies":
            declared.setdefault(d.name, []).append(d)
    make = {"npm": _npm_commands, "uv": _uv_commands, "cargo": _cargo_commands, "go": _go_commands}
    return make[_lock_kind(eco)](base, eco, declared, updates)


def _npm_commands(base: Path, eco: Ecosystem, declared: dict, updates: list[dict]):
    common = ["--package-lock-only", "--ignore-scripts", "--no-audit", "--no-fund"]
    groups: dict[tuple[str, str], list[str]] = {}
    indirect = []
    for u in updates:
        if u["name"] not in declared:
            indirect.append(u["name"])
        for d in declared.get(u["name"], ()):
            style = _NPM_STYLE.fullmatch(d.spec.strip())[1]
            folder = posixpath.relpath(posixpath.dirname(d.file) or ".", eco.directory)
            items = groups.setdefault((folder, style), [])
            if (item := f"{u['name']}@{u['to']}") not in items:
                items.append(item)
    out = []
    for (folder, style), items in sorted(groups.items()):
        # `^` è il predefinito di npm; nominarlo non si può con npm.cmd
        flags = {"": ["--save-exact"], "~": ["--save-prefix=~"], "^": []}[style]
        where = [] if folder == "." else [f"--workspace={folder}"]
        out += tools.batches(["npm", "install", *common, *flags, *where], items, cwd=base)
    if indirect:
        out += tools.batches(["npm", "update", *common], indirect, cwd=base)
    return [(argv, eco.directory) for argv in out]


def _uv_commands(base: Path, eco: Ecosystem, declared: dict, updates: list[dict]):
    safe = ["--no-build", "--no-python-downloads"]
    out, inside = [], []
    for u in updates:
        pin = f"--upgrade-package={u['name']}=={u['to']}"
        inside.append(pin)
        for d in declared.get(u["name"], ()):
            if versions.satisfies("python", u["to"], d.spec) is True:
                continue
            if d.marker or _has_extras(base, d):
                raise _halt(_unsupported(f"{clip(d.name)}: la dichiarazione ha extra o condizioni da "
                                         "conservare, aggiornala a mano", depcheck._where(d)))
            bound = f",<{int(u['to'].split('.')[0]) + 1}" if "<" in d.spec or "~=" in d.spec else ""
            spec = f"=={u['to']}" if versions.is_exact("python", d.spec) else f">={u['to']}{bound}"
            place = [] if d.scope == "runtime" else (
                [f"--optional={d.group}"] if d.scope == "optional" else
                [f"--group={d.group}"] if d.group else ["--dev"])
            out.append((["uv", "add", "--no-sync", *safe, *place, pin, f"{u['name']}{spec}"],
                        posixpath.dirname(d.file) or "."))
    return [*out, (["uv", "lock", *safe, *inside], eco.directory)]


def _has_extras(base: Path, d: Declared) -> bool:
    text = inputs.read_text(base, d.file, label=clip(d.file), missing_code="INPUT_NOT_FOUND")[1]
    return any(deps.normalize(name) == d.name
               for name in re.findall(r"([A-Za-z0-9][A-Za-z0-9._-]{0,200})\s{0,10}\[", text))


def _cargo_commands(base: Path, eco: Ecosystem, declared: dict, updates: list[dict]):
    for u in updates:
        for d in declared.get(u["name"], ()):
            if versions.satisfies("cargo", u["to"], d.spec) is not True:
                raise _halt(_unsupported(f"{clip(d.name)}: {u['to']} è fuori da {clip(d.spec)}; cambia "
                                         "Cargo.toml a mano, senza perdere features e target",
                                         depcheck._where(d)))
    return [(["cargo", "update", "-p", f"{u['name']}@{u['from']}", "--precise", u["to"]], eco.directory)
            for u in updates]


def _go_commands(base: Path, eco: Ecosystem, declared: dict, updates: list[dict]):
    return [(["go", "get", "-d", *(f"{u['name']}@{u['to']}" for u in updates)], eco.directory)]
